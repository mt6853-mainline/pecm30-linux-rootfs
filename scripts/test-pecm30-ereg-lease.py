#!/usr/bin/env python3
"""Compile and run actual native lease and async hook code in an isolated root user namespace."""

import hashlib
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-md-recovery-20261210/ereg-lease-v12-source'
BASELINE = ROOT / 'artifacts/pecm30-md-recovery-20261210/checkpoint-ereg-v11'


class LeaseTests(unittest.TestCase):
    def run_actual(self, filename):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='ereg-lease-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source = (SOURCE / 'mm-plugin-pecm30.c').read_text()
            start = source.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
            end = source.index('static void\niface_3gpp_init (', start)
            (directory / 'ereg-actual.inc').write_text(source[start:end])
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-Wno-unused-function',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(SOURCE),
                            str(ROOT / 'scripts/tests' / filename), '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'env', 'TMPDIR=' + str(directory), str(binary)], check=True)

    def test_actual_filesystem_ownership_crash_windows_and_failures(self):
        self.run_actual('pecm30-ereg-lease-runtime.c')

    def test_actual_async_policy_recovery_and_restore(self):
        self.run_actual('pecm30-ereg-lease-policy-runtime.c')

    def test_only_native_policy_and_lease_implementation_change(self):
        original = (BASELINE / 'mm-plugin-pecm30.c').read_text()
        current = (SOURCE / 'mm-plugin-pecm30.c').read_text()
        marker = 'typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;'
        start, previous = current.index(marker), original.index(marker)
        end = current.index('static void\niface_3gpp_init (', start)
        previous_end = original.index('static void\niface_3gpp_init (', previous)
        self.assertEqual((current[:start] + current[end:]).replace('#include "pecm30-ereg-lease.h"\n', ''),
                         original[:previous] + original[previous_end:])
        for path in BASELINE.glob('*.[ch]'):
            if path.name != 'mm-plugin-pecm30.c':
                self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),
                                 hashlib.sha256((SOURCE / path.name).read_bytes()).digest())
        for forbidden in ('"+CREG=', '"+CEREG=', '"+CGREG=', '"+ECREG='):
            self.assertNotIn(forbidden, current[start:end])
        self.assertNotRegex(current[start:end], r'(?<![a-z_])(?:open|write) \(')


if __name__ == '__main__':
    unittest.main()
