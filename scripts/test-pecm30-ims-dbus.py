#!/usr/bin/env python3
"""Exercise the real IMS D-Bus skeleton and controllers on a private Unix bus, without hardware or Internet."""

import importlib.util
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('native_ims_dbus_build', ROOT / 'scripts/build-pecm30-ims-core.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)
SHUTDOWN_SPEC = importlib.util.spec_from_file_location('native_ims_shutdown', ROOT / 'scripts/pecm30-ims-shutdown.py')
SHUTDOWN = importlib.util.module_from_spec(SHUTDOWN_SPEC)
SHUTDOWN_SPEC.loader.exec_module(SHUTDOWN)


class ImsDbusTests(unittest.TestCase):
    def test_actual_generated_skeleton_authorization_and_controller_over_private_ipc(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='ims-api-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            for name, implementation in (
                ('ims-actual.inc', 'mm-ims-pecm30.c'),
                ('ims-bearer-actual.inc', 'mm-ims-bearer-pecm30.c'),
                ('ims-control-actual.inc', 'mm-ims-control-pecm30.c'),
                ('ims-dbus-actual.inc', 'mm-ims-dbus-pecm30.c'),
            ):
                source = (candidate / implementation).read_text()
                (directory / name).write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            (directory / 'ims-shutdown-actual.inc').write_text((candidate / 'mm-ims-shutdown-pecm30.inc').read_text())
            binary = directory / 'ims-api-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(candidate), '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/tests/pecm30-ims-dbus-runtime.c'),
                            str(candidate / 'pecm30-ims-dbus-generated.c'), '-o', str(binary), *flags], check=True)
            status_output = directory / 'busctl-status.json'
            environment = dict(os.environ, TMPDIR=str(directory), PECM30_TEST_DBUS_STATUS_OUTPUT=str(status_output))
            subprocess.run([str(binary)], env=environment, timeout=60, check=True)
            self.assertGreater(SHUTDOWN.status_generation(SHUTDOWN.decode(status_output.read_text()), clean=True), 0)


if __name__ == '__main__':
    unittest.main()
