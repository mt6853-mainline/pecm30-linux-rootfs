#!/usr/bin/env python3
"""Run the real native backend state machine and journal against explicit component fixtures, without audio/modem devices."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('pecm30-speech-transport.c', 'pecm30-speech-prepare.c', 'pecm30-speech-protocol.c',
           'pecm30-speech-parameter-pool.c', 'pecm30-speech-info.c', 'pecm30-speech-pcm.c',
           'pecm30-speech-route.c', 'pecm30-speech-media-guard.c', 'pecm30-speech-media-latch.c', 'pecm30-speech-reservation.c',
           'pecm30-speech-session.c', 'pecm30-speech-bus.c', 'pecm30-speech-lifecycle.c')


class SpeechBackendTests(unittest.TestCase):
    def test_actual_state_machine_real_journal_and_gio_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0', 'alsa'], text=True))
        profiles = ROOT / 'out/pecm30-ims-speech-pack-20261211/profiles-v1'
        catalog = json.loads((profiles / 'package.json').read_text())
        for name in ('normal', 'handsfree', '4_pole_headset', '3_pole_headset'):
            parameters = profiles / (name + '-volume0.bin')
            self.assertEqual(hashlib.sha256(parameters.read_bytes()).hexdigest(), catalog['files'][parameters.name])
        with tempfile.TemporaryDirectory(prefix='speech-backend-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            binary = directory / 'backend-runtime'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-backend-runtime.c'),
                            *(str(ROOT / 'scripts' / name) for name in SOURCES), '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/', '/', '--bind', str(directory), str(directory),
                            '--tmpfs', '/tmp', '--tmpfs', '/var/lib', '--dev', '/dev', '--proc', '/proc',
                            '--unshare-net', '--die-with-parent', '--', str(binary)],
                           check=True, timeout=60, env=dict(os.environ, TMPDIR=str(directory),
                                                          PECM30_SPEECH_TEST_PROFILES=str(profiles)))


if __name__ == '__main__':
    unittest.main()
