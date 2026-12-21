#!/usr/bin/env python3
"""Run the actual source-clock protocol against the original ATF's misleading return contract."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-owner-atf-20261210/module'
SPECIFICATION = importlib.util.spec_from_file_location('atf_owner_extract', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
EXTRACT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACT)


class SourceTests(unittest.TestCase):
    def test_actual_protocol_negative_status_faults_and_persistent_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='md-atf-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            for source, destination in (('mt6853-md-power.h', 'md-power.inc'),
                                        ('mt6853-md-resources.h', 'md-resources.inc'),
                                        ('pecm30-md-resource-api.h', 'owner-api.inc'),
                                        ('pecm30-md-source-core.h', 'source-core.inc'),
                                        ('pecm30-md-owner-core.h', 'owner-core.inc')):
                text = re.sub(r'^#include .*\n', '', (MODULE / source).read_text(), flags=re.M)
                (directory / destination).write_text(text)
            fixture = (ROOT / 'scripts/tests/pecm30-md-resource-owner.c').read_text()
            fixture = fixture.replace('#include "owner-api.inc"', '#include "pecm30-md-source-stubs.h"\n#include "owner-api.inc"\n#include "source-core.inc"')
            fixture = fixture.replace('int main(void)', 'int prior_owner_main(void)')
            (directory / 'owner-base.inc').write_text(fixture)
            parent = (MODULE / 'pecm30-md-resource-owner.c').read_text()
            (directory / 'source-wake.inc').write_text(EXTRACT.actual_function(parent, 'source_wake_sync'))
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts/tests'),
                            str(ROOT / 'scripts/tests/pecm30-md-owner-atf.c'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_driver_uses_persistent_handshake_and_one_runtime_doorbell_writer(self):
        source = (MODULE / 'pecm30-md-loader.c').read_text()
        handshake = EXTRACT.actual_function(source, 'md_src_lock')
        self.assertIn('pecm30_md_owner_source(resource_generation', handshake)
        self.assertNotIn('arm_smccc', handshake)
        self.assertIn('module_param(md_src_lock_en, uint, 0444)', source)
        writer = EXTRACT.actual_function(source, 'ccif_publish_doorbell')
        self.assertLess(writer.index('md_src_lock(1)'), writer.index('writel('))
        self.assertGreater(writer.index('md_src_lock(0)'), writer.index('CCIF_TCHNUM'))
        remaining = source.replace(writer, '')
        writes = re.findall(r'writel\(([^\n]+), (?:md_)?ccif \+ CCIF_TCHNUM\);', remaining)
        self.assertEqual(writes, ['0', '0'])
        worker = EXTRACT.actual_function(source, 'md_service_irq_thread')
        self.assertIn('if (READ_ONCE(md_src_error))', worker)
        self.assertIn('goto failed;', worker)
        for name in ('ccif_pm_idle_locked', 'ccif_pm_suspend_noirq'):
            self.assertIn('md_src_error', EXTRACT.actual_function(source, name))

    def test_parent_source_access_is_guarded_and_no_direct_request_register_write_exists(self):
        source = (MODULE / 'pecm30-md-resource-owner.c').read_text()
        start = source.index('int pecm30_md_owner_source(')
        function = source[start:source.index('\n}', start) + 2]
        self.assertLess(function.index('in_interrupt()'), function.index('mutex_lock('))
        self.assertIn('irqs_disabled()', function)
        self.assertIn('pecm30_owner_source(&owner', function)
        self.assertLess(function.index('__pm_stay_awake('), function.index('pecm30_owner_source('))
        self.assertGreater(function.index('source_wake_sync();'), function.index('pecm30_owner_source('))
        start = source.index('bool pecm30_md_owner_source_busy(')
        busy = source[start:source.index('\n}', start) + 2]
        for forbidden in ('mutex_lock', 'regmap_read', 'arm_smccc', 'mdelay'):
            self.assertNotIn(forbidden, busy)
        core = (MODULE / 'pecm30-md-source-core.h').read_text()
        self.assertNotIn('regmap_write(', core)
        self.assertNotIn('writel(', core)
        self.assertNotIn('raw_on !=', core)
        self.assertNotIn('raw_off !=', core)
        self.assertIn('source->off_attempted', core)
        self.assertIn('source->status & PECM30_MD_SOURCE_REQUEST', core)

    def test_existing_dpmaif_dependency_chain_pins_the_real_md_driver(self):
        source = (MODULE / 'pecm30-dpmaif.c').read_text()
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'dpmaif_init')
        pin = EXTRACT.actual_function(source, 'dpmaif_pin_parent')
        self.assertIn('device->parent->driver->owner', pin)
        self.assertIn('try_module_get(device->parent->driver->owner)', pin)
        self.assertLess(pin.index('device_lock('), pin.index('device->parent->driver'))
        self.assertIn('owner->state) == MODULE_STATE_LIVE', pin)
        self.assertLess(pin.index('try_module_get('), pin.index('device_unlock('))
        self.assertLess(initializer.index('dpmaif_pin_parent('), initializer.index('platform_device_register_full('))
        self.assertIn('.suppress_bind_attrs = true', source)
        self.assertIn('.driver.suppress_bind_attrs = true', (MODULE / 'pecm30-md-loader.c').read_text())
        stopped = EXTRACT.actual_function(source, 'dpmaif_stop_locked')
        self.assertLess(stopped.index('dpmaif_hw_stop('), stopped.index('module_put(THIS_MODULE)'))
        failure = stopped[stopped.index('if (result)'):stopped.index('WRITE_ONCE(running, false)')]
        self.assertIn('return result;', failure)
        self.assertNotIn('module_put', failure)

    def compile_actual(self, filename, snippets):
        with tempfile.TemporaryDirectory(prefix='md-atf-integration-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            for name, text in snippets.items():
                (directory / name).write_text(text)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests' / filename), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_actual_doorbell_get_failure_never_writes_and_put_failure_is_not_retried(self):
        source = (MODULE / 'pecm30-md-loader.c').read_text()
        definitions = [re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)[0]
                       for name in ('CCIF_BUSY', 'CCIF_TCHNUM')]
        functions = [EXTRACT.actual_function(source, name) for name in
                     ('md_src_lock', 'ccif_publish_doorbell', 'ccif_deferred_kick')]
        self.compile_actual('pecm30-md-doorbell.c', {'doorbell.inc': '\n'.join(definitions + functions)})

    def test_actual_dpmaif_parent_pin_stays_under_the_device_lock(self):
        source = (MODULE / 'pecm30-dpmaif.c').read_text()
        self.compile_actual('pecm30-dpmaif-parent.c',
                            {'parent-pin.inc': EXTRACT.actual_function(source, 'dpmaif_pin_parent')})

    def test_actual_candidate_irq_pm_and_terminal_source_fault(self):
        original_run = subprocess.run

        def compile_candidate(arguments, **options):
            if arguments[0] == 'cc':
                directory = Path(arguments[arguments.index('-I') + 1])
                fixture = (ROOT / 'scripts/tests/pecm30-md-ccif-irq.c').read_text()
                fixture = fixture.replace('static unsigned int md_src_held;',
                                           'static unsigned int md_src_held;\nstatic int md_src_error;\n'
                                           'static int resource_generation = 7;\nstatic bool parent_source_busy;\n'
                                           'static bool pecm30_md_owner_source_busy(int generation) '
                                           '{ assert(generation == 7); return parent_source_busy; }\n'
                                           'static int pecm30_md_owner_detach(int generation) '
                                           '{ assert(generation == 7); return 0; }')
                fixture = fixture.replace('static void reset(void)\n{',
                                           'static void reset(void)\n{\n\tmd_src_error = 0;\n\tparent_source_busy = false;')
                stub = ('static int ccif_publish_doorbell(void *ccif, unsigned int channel, unsigned int mode)\n'
                        '{ assert(mode == 0); if (md_src_error) return md_src_error; '
                        'writel(BIT(channel), ccif + 4); writel(channel, ccif + 12); return 0; }\n')
                fixture = fixture.replace('#include "actual-irq.inc"', stub + '#include "actual-irq.inc"')
                fixture = fixture.replace('int main(void)', 'int prior_irq_main(void)')
                fixture += ('\nint main(void) { assert(!prior_irq_main()); reset(); start(); '
                            'expect_fault = true; md_src_error = -EIO; '
                            'assert(md_service_irq_thread(NULL) == -EIO); assert(svc_irq_fault == -EIO); '
                            'assert(svc_stop_reason == 4 && !svc_irq_active); '
                            'md_src_error = 0; pm_setup(); assert(!ccif_pm_prepare(&pm_device)); '
                            'ccif_pm_complete(&pm_device); pm_setup(); md_src_error = -EIO; '
                            'assert(ccif_pm_prepare(&pm_device) == -EBUSY && !svc_pm_preparing); '
                            'md_src_error = 0; pm_setup(); parent_source_busy = true; '
                            'assert(ccif_pm_prepare(&pm_device) == -EBUSY && !svc_pm_preparing); '
                            'puts("candidate source fault: worker stops and PM refuses; 3 actual-C cases passed"); '
                            'return 0; }\n')
                candidate = directory / 'candidate-irq.c'
                candidate.write_text(fixture)
                arguments = [str(candidate) if str(argument).endswith('/pecm30-md-ccif-irq.c') else argument
                             for argument in arguments]
            return original_run(arguments, **options)

        with patch.object(EXTRACT, 'MODULE', MODULE / 'pecm30-md-loader.c'), \
                patch.object(EXTRACT.subprocess, 'run', side_effect=compile_candidate):
            EXTRACT.EventServiceTests('test_actual_irq_worker_and_lifecycle').test_actual_irq_worker_and_lifecycle()


if __name__ == '__main__':
    unittest.main()
