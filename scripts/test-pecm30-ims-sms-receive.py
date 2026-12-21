#!/usr/bin/env python3
"""Offline tests of actual native IMS SMS receive code; no radio, IP traffic or SMS submission."""

import importlib.util
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ims_receive_build', ROOT / 'scripts/build-pecm30-ims-sms-receive.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class ImsReceiveTests(unittest.TestCase):
    def test_only_receiver_changes_without_dropping_recovery_or_lease(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            manifest = BUILD.build(candidate)
            self.assertEqual([name for name in manifest['baseline_source']
                              if manifest['baseline_source'][name] != manifest['candidate_source'][name]],
                             ['mm-sms-receive-pecm30.c'])
            self.assertFalse(manifest['hardware_access'])
            self.assertFalse(manifest['live_deployment'])
            self.assertFalse(manifest['ims_registration_implemented'])
            source = (candidate / 'mm-sms-receive-pecm30.c').read_text()
            for forbidden in ('EIMS=', 'EIMSCFG=', 'CMGS=', 'CGACT=', 'EAPNACT=', '/dev/', 'system (',
                              'EIMSCNMA', 'g_timeout_add'):
                self.assertNotIn(forbidden, source)
            self.assertIn('process_recovery_step', (candidate / 'mm-radio-pecm30.c').read_text())
            self.assertIn('pecm30-ereg-lease.c', (candidate / 'build-pecm30-modemmanager-plugin.sh').read_text())

    def test_actual_receiver_with_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'mm-glib', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (candidate / 'mm-sms-receive-pecm30.c').read_text()
            (directory / 'receive-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            binary = directory / 'receiver-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-DPECM30_TEST_IMS_SMS', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-fno-pie', '-no-pie', '-I', str(directory), '-I', str(candidate),
                            str(ROOT / 'scripts/tests/pecm30-sms-receive-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
