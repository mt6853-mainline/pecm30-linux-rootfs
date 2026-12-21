#!/usr/bin/env python3
"""Test actual opt-in speech fops, q0 dispatch, publication and stock sequence policy without handset operations."""

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_port_build_test', ROOT / 'scripts/build-pecm30-speech-port.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class SpeechPortTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-port-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.candidate = cls.directory / 'candidate'
        cls.metadata = BUILD.build(cls.candidate)
        cls.source = (cls.candidate / 'pecm30-md-loader.c').read_text()
        cls.port = (cls.candidate / 'pecm30-speech-port.inc').read_text()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_exact_deployed_predecessor_and_only_nine_old_functions_change(self):
        original = (BUILD.BASE / 'pecm30-md-loader.c').read_text()
        names = set(re.findall(r'^static [^\n;{}]*\b([A-Za-z_]\w*)\s*\([^;{}]*\)\n\{', original, re.M))
        observed = {name for name in names if BUILD.function(original, name) != BUILD.function(self.source, name)}
        self.assertEqual(observed, BUILD.CHANGED)
        self.assertEqual(len(observed), 9)
        self.assertEqual(BUILD.digest(BUILD.BASE / 'pecm30-md-loader.c'), BUILD.BASE_SOURCE)
        self.assertEqual(BUILD.digest(BUILD.BASE / 'pecm30-md-loader.ko'), BUILD.BASE_MODULE)
        self.assertEqual(self.metadata['module_predecessor'], BUILD.BASE_MODULE)
        self.assertFalse(self.metadata['default_enabled'])
        self.assertFalse(self.metadata['automatic_ack'])
        self.assertFalse(self.metadata['deployed'])
        self.assertEqual(self.metadata['speech_memory']['parameter_transport'], 'usip')
        self.assertEqual(self.metadata['speech_memory']['parameter_blob_bytes'], 49152)
        self.assertFalse(self.metadata['speech_memory']['ccci_parameter_ioctl_supported'])
        self.assertFalse(self.metadata['speech_memory']['parameter_generation_complete'])
        self.assertFalse(self.metadata['speech_memory']['modem_acceptance_proven'])
        self.assertTrue(self.metadata['speech_call']['clean_release_supported'])
        self.assertTrue(self.metadata['speech_call']['release_terminal_for_resource_generation'])
        self.assertFalse(self.metadata['speech_call']['release_proves_pcm_or_route_quiet'])
        for name, expected in self.metadata['source'].items():
            self.assertEqual(BUILD.digest(self.candidate / name), expected)

    def test_producer_does_not_write_mmio_and_service_checks_md_epoch_before_sending(self):
        write = BUILD.function(self.port, 'speech_dev_write')
        for forbidden in ('readl(', 'writel(', 'memcpy_toio(', 'speech_send_packet(', 'q0_send', 'ioremap(', 'usleep'):
            self.assertNotIn(forbidden, write)
        for required in ('kfifo_in(', 'svc_pm_preparing', '__pm_stay_awake(', 'atomic_inc(&svc_events)'):
            self.assertIn(required, write)
        worker = BUILD.function(self.source, 'md_service_irq_thread')
        self.assertLess(worker.index('speech_fail(-ESTALE)'), worker.index('speech_tx_drain('))
        self.assertLess(worker.index('speech_fail(-EIO)'), worker.index('speech_tx_drain('))
        self.assertIn('ccif_retry_timeout(&speech_retry', worker)
        self.assertIn('speech_fail(delay)', worker)
        self.assertIn('delay = speech_call_timeout();', worker)
        self.assertIn('speech_call_busy()', BUILD.function(self.port, 'speech_busy_locked'))
        self.assertIn('ccif_publish_doorbell(svc_ccif, 0, 4)', BUILD.function(self.port, 'speech_send_packet'))
        self.assertNotIn('q_send_raw(', self.port)
        self.assertNotIn('arm_smccc', self.port)
        self.assertNotIn('0x2fa0', self.port)

    def test_pm_stop_and_disabled_profile_have_real_integration_boundaries(self):
        initializer = BUILD.function(self.source, 'md_loader_init')
        self.assertIn('static bool speech_port;', self.source)
        self.assertIn('module_param(speech_port, bool, 0444)', self.source)
        self.assertLess(initializer.index('target_serial(command_line)'), initializer.index('speech_prepare();'))
        self.assertLess(initializer.index('speech_prepare();'), initializer.index('set_flight_mode(1)'))
        self.assertLess(initializer.index('speech_register();'), initializer.index('kthread_create('))
        self.assertLess(initializer.index('pecm30_md_owner_ready('), initializer.index('speech_set_online();'))
        self.assertLess(initializer.index('speech_set_online();'), initializer.index('wake_up_process(svc_task);'))
        self.assertIn('speech_port && (!service_irq || ctl4_reply || at_it_probe)', initializer)
        for name in ('ccif_pm_idle_locked', 'ccif_irqs_rearm'):
            self.assertIn('speech_busy_locked()', BUILD.function(self.source, name))
        self.assertIn('wake_up_interruptible(&speech_wq)', BUILD.function(self.source, 'ccif_pm_complete'))
        quiesce = BUILD.function(self.source, 'ccif_irqs_quiesce')
        self.assertLess(quiesce.index('speech_fail(-ENODEV)'), quiesce.index('spin_lock_irqsave('))
        stop = BUILD.function(self.source, 'md_service_stop')
        self.assertLess(stop.index('speech_stop();'), stop.index('pecm30_md_owner_detach('))
        self.assertLess(stop.index('kthread_stop('), stop.index('speech_unregister();'))
        self.assertLess(stop.index('speech_unregister();'), stop.index('at_dev_exit();'))
        self.assertIn('.mode = 0600', self.port)
        self.assertIn('capable(CAP_SYS_RAWIO)', self.port)
        self.assertIn('speech_fail(-EOWNERDEAD)', self.port)

    def test_actual_port_fops_control_and_retry_with_real_startup_frame_under_sanitizers(self):
        with tempfile.TemporaryDirectory(prefix='speech-port-runtime-', dir=self.directory) as directory:
            directory = Path(directory)
            names = ('RINGBUF_HDR_MAGIC', 'RINGBUF_TAIL_MAGIC', 'MD_SW_MD1_TX_POWER_REQ', 'MD_SW_MD1_TX_POWER',
                     'MD_GET_BATTERY_INFO', 'CCCI_MAGIC_NUM', 'CCISM_SHM_INIT_ACK', 'CCISM_SHM_INIT_DONE',
                     'MD_SMEM_BLOCK_BASE', 'MD_SMEM_CCISM_MCU_OFF', 'MD_SMEM_CCISM_SIZE', 'CCIF_RCHNUM', 'CCIF_HS1')
            names += ('AP_MD_C_BASE',)
            definitions = '\n'.join(re.search(r'^#define ' + name + r'\s+[^\n]+', self.source, re.M)[0] for name in names)
            (directory / 'actual-definitions.inc').write_text(definitions)
            (directory / 'actual-control.inc').write_text(BUILD.function(self.source, 'handle_control_queue'))
            (directory / 'actual-retry.inc').write_text(BUILD.function(self.source, 'ccif_retry_timeout'))
            (directory / 'actual-rearm.inc').write_text(BUILD.function(self.source, 'ccif_irqs_rearm'))
            binary = directory / 'runtime'
            parameters = directory / 'parameters'
            subprocess.run([sys.executable, str(ROOT / 'scripts/pecm30-speech-params.py'), '--profile', 'Normal',
                            '--volume', '3', '--output', str(parameters)], check=True, capture_output=True)
            route_parameters = []
            for profile in ('Handsfree', '4_pole_Headset', '3_pole_Headset'):
                target = directory / profile
                subprocess.run([sys.executable, str(ROOT / 'scripts/pecm30-speech-params.py'), '--profile', profile,
                                '--volume', '3', '--output', str(target)], check=True, capture_output=True)
                route_parameters.append(str(target / 'speech-params.bin'))
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(self.candidate), '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/tests/pecm30-speech-port-runtime.c'),
                            str(ROOT / 'scripts/pecm30-speech-protocol.c'),
                            str(ROOT / 'scripts/pecm30-speech-info.c'),
                            str(ROOT / 'scripts/pecm30-speech-controls.c'), '-o', str(binary)], check=True)
            result = subprocess.run([str(binary), str(ROOT / 'artifacts/pecm30-ims-speech-protocol-20261211/md-alive-capture.bin'),
                                     str(parameters / 'speech-params.bin'), *route_parameters],
                                    check=False, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            print(result.stdout, end='')

    def test_assert_bit_and_15_bit_sequence_follow_real_stock_helper(self):
        stock = (ROOT / 'artifacts/pecm30-ims-speech-port-20261211/stock-ccci_hif_internal.h').read_text()
        helper = BUILD.function(stock, 'ccci_md_inc_tx_seq_num')
        prefix = '''
#include <assert.h>
#include <stdint.h>
#define ARRAY_SIZE(value) (sizeof(value) / sizeof((value)[0]))
#define OUT 1
#define CCCI_RPC_TX 33
#define CCCI_FS_TX 15
#define BOOT_WAITING_FOR_HS2 1
#define CCCI_NORMAL_LOG(...) ((void)0)
typedef uint32_t u32;
struct ccci_header { u32 data[2]; u32 channel:16, seq_num:15, assert_bit:1; u32 reserved; };
struct ccci_hif_traffic { uint16_t seq_nums[2][256]; };
static int ccci_fsm_get_md_state(unsigned char md_id) { return 2; }
'''
        suffix = '''
int main(void) {
    struct ccci_hif_traffic traffic = {0};
    struct ccci_header header = {.channel = 5};
    ccci_md_inc_tx_seq_num(0, &traffic, &header);
    assert(header.seq_num == 0 && header.assert_bit == 1);
    traffic.seq_nums[OUT][5] = 0x7fff;
    ccci_md_inc_tx_seq_num(0, &traffic, &header);
    assert(header.seq_num == 0x7fff && header.assert_bit == 1);
    ccci_md_inc_tx_seq_num(0, &traffic, &header);
    assert(header.seq_num == 0 && header.assert_bit == 1);
    header.channel = CCCI_FS_TX;
    ccci_md_inc_tx_seq_num(0, &traffic, &header);
    assert(header.assert_bit == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='stock-speech-sequence-', dir=self.directory) as directory:
            directory = Path(directory)
            source = directory / 'sequence.c'
            source.write_text(prefix + helper + suffix)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-type-limits',
                            str(source), '-o', str(directory / 'sequence')], check=True)
            subprocess.run([str(directory / 'sequence')], check=True)

    def test_existing_output_cannot_be_overwritten(self):
        before = json.loads((self.candidate / 'speech-port-manifest.json').read_text())
        with self.assertRaises(FileExistsError):
            BUILD.build(self.candidate)
        self.assertEqual(before, json.loads((self.candidate / 'speech-port-manifest.json').read_text()))

    def test_shm_adapter_remains_explicit_generation_bound_and_has_no_raw_mapping_or_auto_message(self):
        adapter = (self.candidate / 'pecm30-speech-shm.inc').read_text()
        self.assertIn('speech_shm_map();', self.port)
        self.assertIn('speech_shm_unmap();', self.port)
        self.assertIn('.unlocked_ioctl = speech_shm_ioctl', self.port)
        self.assertIn('.compat_ioctl = compat_ptr_ioctl', self.port)
        self.assertNotIn('.mmap =', self.port)
        for forbidden in ('q0_send', 'q_send_raw', 'speech_dev_write(', '0x2fa0', 'EIMSCFG', 'arm_smccc'):
            self.assertNotIn(forbidden, adapter)
        for required in ('request.epoch != speech_epoch', 'request.generation != (u32)resource_generation',
                         'speech_shm_header_version != 0xaa55', 'speech_shm_modem_version != 0x3000',
                         'speech_shm_voice_started', 'speech_tx_records || speech_shm_busy',
                         'speech_fail(-EOWNERDEAD)', 'outcome.uncertain', 'memcpy_toio', 'memcpy_fromio'):
            self.assertIn(required, adapter)
        self.assertIn('received & BIT(16)', adapter)
        self.assertIn('ccif_sram_is_hs1(svc_ccif)', adapter)
        self.assertIn('if (command == PECM30_SPEECH_SHM_PARAMS)\n\t\treturn -EOPNOTSUPP;', adapter)
        self.assertIn('ioremap(AP_MD_C_BASE + 0x5400000, PECM30_SPEECH_USIP_SIZE)', adapter)
        self.assertIn('request.length != PECM30_SPEECH_USIP_BLOB_SIZE', adapter)
        self.assertIn('speech_usip_cursor = outcome.next_index', adapter)

    def test_fixed_uapi_layout_builds_on_host_and_arm64(self):
        source = self.directory / 'uapi-layout.c'
        source.write_text('''
#include <stddef.h>
#include "pecm30-speech-shm-uapi.h"
_Static_assert(sizeof(struct pecm30_speech_shm_request) == 48, "ioctl ABI size");
_Static_assert(offsetof(struct pecm30_speech_shm_request, data) == 16, "aligned 64-bit user address");
_Static_assert(offsetof(struct pecm30_speech_shm_request, length) == 24, "length offset");
_Static_assert(offsetof(struct pecm30_speech_shm_request, header_version) == 36, "version offset");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_SHM_PARAMS) == 48, "ioctl encoded size");
_Static_assert(_IOC_TYPE(PECM30_SPEECH_SHM_PARAMS) == 'P', "ioctl type");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_USIP_PARAMS) == 48, "USIP ioctl encoded size");
''')
        for compiler in ('cc', 'aarch64-linux-gnu-gcc'):
            subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(self.candidate),
                            '-c', str(source), '-o', str(self.directory / (compiler + '-layout.o'))], check=True)


if __name__ == '__main__':
    unittest.main()
