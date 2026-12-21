#!/usr/bin/env python3
"""Run the actual GMainContext speech coordinator with asynchronous kernel/audio proof fixtures, without device access."""

from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SpeechLifecycleTests(unittest.TestCase):
    def test_actual_lifecycle_async_proofs_cancellation_deadlines_and_owner_context_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-lifecycle-', dir=ROOT / 'out') as temporary:
            binary = Path(temporary) / 'lifecycle'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-lifecycle-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
