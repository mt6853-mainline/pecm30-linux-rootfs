#!/usr/bin/env python3
"""Run the actual state-only registration callbacks with GLib tasks and verify the candidate-only delta."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-modemmanager-creg-network-20261210'
BASELINE = ROOT / 'out/pecm30-modemmanager-creg-state-20261210'
SPECIFICATION = importlib.util.spec_from_file_location('network_creg_extract', ROOT / 'scripts/test-pecm30-telephony.py')
EXTRACTION = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACTION)


class CregStateTests(unittest.TestCase):
    def test_only_CS_notification_hook_changes_and_EPS_radio_SMS_voice_are_unchanged(self):
        for path in CANDIDATE.glob('*.[ch]'):
            if path.name != 'mm-plugin-pecm30.c':
                self.assertEqual(path.read_bytes(), (BASELINE / path.name).read_bytes())
        candidate = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        baseline = (BASELINE / 'mm-plugin-pecm30.c').read_text()
        restored = candidate.replace('MMPortSerialAt *ports[3];', 'MMPortSerialAt *ports[2];')
        for name in ('registration_events_parent_ready', 'state_only_registration_context_free'):
            restored = restored.replace(EXTRACTION.function_source(candidate, name), EXTRACTION.function_source(baseline, name))
        self.assertEqual(restored, baseline)
        start = candidate.index('typedef struct {\n    MMPortSerialAt *ports[3];')
        end = candidate.index('static void\niface_3gpp_init (', start)
        actual = candidate[start:end]
        for forbidden in ('+CREG=0', '+CEREG=', '+CGREG=', '+CFUN', '+EFUN', 'open (', 'write ('):
            self.assertNotIn(forbidden, actual)

    def test_actual_callbacks_readback_all_port_states_and_stop_on_each_error(self):
        source = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        start = source.index('typedef struct {\n    MMPortSerialAt *ports[3];')
        end = source.index('static void\niface_3gpp_init (', start)
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='creg-state-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'creg-actual.inc').write_text(source[start:end])
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-creg-network-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
