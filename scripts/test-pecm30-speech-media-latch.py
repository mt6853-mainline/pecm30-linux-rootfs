#!/usr/bin/env python3
"""Exercise real persistent files, locks, crashes and sync failures without device or network access."""

import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class MediaLatchTests(unittest.TestCase):
    def test_actual_c_filesystem_crashes_and_fail_closed_reader(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='media-latch-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            binary = directory / 'latch-runtime'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-media-latch-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/', '/', '--bind', temporary, temporary,
                            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--unshare-net',
                            '--die-with-parent', '--', str(binary)], check=True, timeout=20,
                           env=dict(os.environ, TMPDIR=temporary))


if __name__ == '__main__':
    unittest.main()
