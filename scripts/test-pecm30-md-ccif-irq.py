#!/usr/bin/env python3
"""Run the actual opt-in CCIF owner, worker and teardown against scripted IRQ/MMIO races."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-loader/module/pecm30-md-loader.c'
SPEC = importlib.util.spec_from_file_location('stock_tests', ROOT / 'scripts/test-pecm30-stock-ccism-profile.py')
STOCK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STOCK)


def actual_function(source, name):
    match = re.search(r'^static [^\n;{}]*\b' + re.escape(name) + r'\s*\([^;{}]*\)\n\{', source, re.M)
    if match is None:
        raise ValueError('missing actual definition ' + name)
    return STOCK.function_source(source[match.start():], name)


class EventServiceTests(unittest.TestCase):
    def test_actual_irq_worker_and_lifecycle(self):
        source = MODULE.read_text()
        names = ('CCIF_NORMAL_SPI', 'CCIF_EXCEPTION_SPI', 'CCIF_RX_RETRY_MS', 'CCIF_TX_RETRY_MS',
                 'CCIF_RCHNUM', 'CCIF_ACK', 'CCIF_BUSY', 'CCIF_TCHNUM', 'CCIF_HS1',
                 'MD_SMEM_CCISM_SIZE', 'AT_QUEUE', 'IMS_QUEUE', 'AT_PKT_MAX', 'AT_TTY_TX_CAPACITY', 'AT_TTY_TX_BUDGET')
        definitions = [re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)[0] for name in names]
        structures = source[source.index('struct ccif_irq_owner {'):source.index('static unsigned int svc_irq_numbers[2];')]
        functions = ('resend_runtime_query', 'ccif_defer_channel', 'ccif_deferred_kick', 'at_send',
                     'at_tty_tx_set_open', 'at_tty_tx_drain', 'at_tty_write', 'at_tty_write_room',
                     'svc_ring_used', 'ccif_service_irq', 'ccif_irqs_quiesce', 'ccif_irqs_release',
                     'ccif_irqs_request', 'ccif_irqs_rearm',
                     'ccif_pm_rings_idle', 'ccif_pm_idle_locked', 'ccif_pm_prepare',
                     'ccif_pm_disarm', 'ccif_pm_suspend', 'ccif_pm_suspend_noirq',
                     'ccif_pm_resume_noirq', 'ccif_pm_resume', 'ccif_pm_complete', 'ccif_pm_hibernate',
                     'ccif_retry_timeout', 'at_tty_tx_retry',
                     'ccif_irq_ready_channels', 'ccif_irq_drain', 'md_service_irq_thread', 'md_service_stop')
        actual = '\n'.join(definitions + [structures] +
                           [actual_function(source, name) for name in functions])
        with tempfile.TemporaryDirectory(prefix='ccif-irq-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'actual-irq.inc').write_text(actual)
            binary = directory / 'test-irq'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-md-ccif-irq.c'),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_loader_owns_irqs_and_default_remains_opt_in(self):
        source = MODULE.read_text()
        self.assertIn('static bool service_irq;', source)
        self.assertIn('module_param(service_irq, bool, 0444);', source)
        initializer = STOCK.function_source(source, 'md_loader_init')
        self.assertLess(initializer.index('ccif_irqs_request();'), initializer.index('set_flight_mode(1);'))
        self.assertLess(initializer.index('kthread_create('), initializer.index('wake_up_process(svc_task);'))
        self.assertIn('WRITE_ONCE(svc_irq_active, service_irq);', initializer)
        worker = STOCK.function_source(source, 'md_service_thread')
        self.assertIn('if (service_irq)\n\t\treturn md_service_irq_thread(arg);', worker)
        event = STOCK.function_source(source, 'md_service_irq_thread')
        self.assertNotIn('msleep', event)
        self.assertNotIn('service_poll_ms', event)
        self.assertNotIn('current->comm', event)
        self.assertEqual(event.count('resend_runtime_query(svc_ccif)'), 1)
        self.assertNotIn('prepare_runtime_data();', worker)
        self.assertNotIn('prepare_runtime_data();\n\t\t\t\t\t\t\t\t\tsend_runtime_query', initializer)

    def test_real_pm_callbacks_and_freezer_are_connected(self):
        source = MODULE.read_text()
        binding = source[source.index('static const struct dev_pm_ops ccif_pm_ops = {'):]
        binding = binding[:binding.index('\n};')]
        callbacks = {'prepare': 'prepare', 'complete': 'complete', 'suspend': 'suspend',
                     'resume': 'resume', 'suspend_noirq': 'suspend_noirq',
                     'resume_noirq': 'resume_noirq', 'freeze': 'hibernate', 'poweroff': 'hibernate'}
        for slot, function in callbacks.items():
            self.assertIn('.' + slot + ' = ccif_pm_' + function, binding)
        self.assertIn('.driver.pm = &ccif_pm_ops,', source)
        self.assertIn('device_init_wakeup(&device->dev, true)', actual_function(source, 'at_platform_probe'))
        self.assertIn('device_init_wakeup(&device->dev, false)', actual_function(source, 'at_platform_remove'))
        worker = actual_function(source, 'md_service_irq_thread')
        for required in ('set_freezable();', 'kthread_freezable_should_stop(NULL)',
                         'wait_event_freezable_timeout', 'wait_event_freezable('):
            self.assertIn(required, worker)
        noirq = actual_function(source, 'ccif_pm_suspend_noirq')
        self.assertNotIn('readl', noirq)
        self.assertIn('IRQCHIP_STATE_PENDING', noirq)
        self.assertNotIn('readl', actual_function(source, 'ccif_pm_resume_noirq'))
        stop = actual_function(source, 'md_service_stop')
        self.assertLess(stop.index('kthread_stop('), stop.index('ccif_irqs_release();'))

    def test_async_tty_producer_is_separate_from_sleeping_consumer(self):
        source = MODULE.read_text()
        producer = actual_function(source, 'at_tty_write')
        branch = producer[producer.index('if (count > AT_PKT_MAX)'):]
        for forbidden in ('mutex_', 'at_send(', 'at_send_packet(', 'kzalloc', 'usleep', 'readl(', 'writel('):
            self.assertNotIn(forbidden, branch)
        self.assertIn('kfifo_in(', branch)
        self.assertIn('kfifo_avail(', branch)
        self.assertIn('atomic_inc(&svc_events)', branch)
        self.assertIn('__pm_stay_awake', branch)
        consumer = actual_function(source, 'at_tty_tx_drain')
        self.assertIn('mutex_lock(&at_tx_lock)', consumer)
        self.assertIn('at_send_packet(', consumer)
        self.assertLess(consumer.index('at_send_packet('), consumer.index('kfifo_skip('))
        self.assertIn('at_tty_tx_drain(&tx_progress)', actual_function(source, 'md_service_irq_thread'))
        self.assertIn('kfifo_is_empty(&at_tty_tx_fifo)', actual_function(source, 'ccif_pm_idle_locked'))
        stop = actual_function(source, 'md_service_stop')
        self.assertLess(stop.index('kthread_stop('), stop.index('at_tty_tx_set_open(false)'))
        self.assertIn('at_tty_tx_set_open(true)', actual_function(source, 'at_tty_activate'))
        self.assertIn('at_tty_tx_set_open(false)', actual_function(source, 'at_tty_shutdown'))


if __name__ == '__main__':
    unittest.main()
