#!/usr/bin/env python3
"""Exercise the actual GIO speech transport using local sequenced-packet descriptors and an explicit ioctl/node fixture."""

from pathlib import Path
import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_transport_builder', ROOT / 'scripts/build-pecm30-speech-transport.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class SpeechTransportTests(unittest.TestCase):
    def test_library_source_manifest_and_non_deployment_boundaries(self):
        with tempfile.TemporaryDirectory(prefix='speech-transport-build-', dir=ROOT / 'out') as temporary:
            candidate = Path(temporary) / 'candidate'
            manifest = BUILD.build(candidate)
            self.assertTrue(manifest['explicit_kernel_io_implemented'])
            self.assertTrue(manifest['normal_release_supported'])
            self.assertTrue(manifest['release_terminal_for_resource_generation'])
            self.assertFalse(manifest['release_proves_audio_hardware_quiet'])
            for key in ('automatic_alive_ack', 'automatic_voice_enable', 'native_mm_backend_registered',
                        'alsa_ucm_backend_implemented', 'modem_acceptance_proven',
                        'hardware_access_during_build', 'hardware_validated', 'deployed', 'default_enabled'):
                self.assertFalse(manifest[key], key)
            for name, expected in manifest['source'].items():
                self.assertEqual(hashlib.sha256((candidate / name).read_bytes()).hexdigest(), expected)
            before = {path.name: path.read_bytes() for path in candidate.iterdir()}
            with self.assertRaises(FileExistsError):
                BUILD.build(candidate)
            self.assertEqual(before, {path.name: path.read_bytes() for path in candidate.iterdir()})
            with self.assertRaises(ValueError):
                BUILD.build(ROOT / 'not-a-speech-build-directory')
            self.assertFalse((ROOT / 'not-a-speech-build-directory').exists())

    def test_real_poll_context_cancellation_records_and_ioctl_adapters_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        parameters = ROOT / 'out/pecm30-ims-speech-pack-20261211/profiles-v1/handsfree-volume0.bin'
        manifest = json.loads((parameters.parent / 'package.json').read_text())
        self.assertEqual(hashlib.sha256(parameters.read_bytes()).hexdigest(), manifest['files'][parameters.name])
        with tempfile.TemporaryDirectory(prefix='speech-transport-', dir=ROOT / 'out') as temporary:
            binary = Path(temporary) / 'transport'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-transport-runtime.c'),
                            str(ROOT / 'scripts/pecm30-speech-protocol.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], env=dict(os.environ, PECM30_SPEECH_TEST_BLOB=str(parameters)), check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
