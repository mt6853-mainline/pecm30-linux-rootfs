#!/usr/bin/env python3
"""Compile the actual candidate callbacks and prove bounded recovery across native modem recreation."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('process_recovery_budget_build', ROOT / 'scripts/build-pecm30-recovery-budget.py')
EXTRACT = load('process_recovery_budget_extract', ROOT / 'scripts/test-pecm30-telephony.py')


class BudgetTests(unittest.TestCase):
    def test_only_radio_implementation_changes_and_no_new_commands_or_owner_bypasses(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            manifest = BUILD.build(candidate)
            changed = [name for name, value in manifest['baseline_source'].items() if manifest['candidate_source'][name] != value]
            self.assertEqual(changed, ['mm-radio-pecm30.c'])
            source = (candidate / 'mm-radio-pecm30.c').read_text()
            original = (BUILD.SOURCE / 'mm-radio-pecm30.c').read_text()
            for name in ('register_in_network', 'recovery_snapshot', 'recovery_ready', 'recovery_context_free',
                          'native_network_command', 'pecm30_radio_setup', 'pecm30_radio_dispose'):
                self.assertEqual(EXTRACT.function_source(source, name), EXTRACT.function_source(original, name))
            self.assertEqual(source.count('"+EOPS=0"'), original.count('"+EOPS=0"'))
            self.assertFalse(manifest['live_deployment'])
            self.assertFalse(manifest['hardware_access'])

    def test_actual_callbacks_preserve_three_attempts_and_backoff_across_objects(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'mm-glib', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (candidate / 'mm-radio-pecm30.c').read_text()
            declaration = source[source.index('typedef struct {'):source.index('static void\nradio_free')]
            actual = '\n'.join((declaration, EXTRACT.function_source(source, 'radio_for_task'),
                                EXTRACT.function_source(source, 'mode_change_finish'),
                                source[source.index('static void\nhome_registration_ready'):source.index('static void\nsignal_ready')]))
            (directory / 'radio-actual.inc').write_text(actual)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(candidate), '-I', str(ROOT / 'scripts/tests'),
                            str(ROOT / 'scripts/tests/pecm30-recovery-lifetime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
