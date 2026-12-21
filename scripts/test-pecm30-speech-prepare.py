#!/usr/bin/env python3
"""Validate pinned file provenance and explicit speech preparation locally, without handset access."""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_runtime_catalog', ROOT / 'scripts/build-pecm30-speech-parameter-catalog.py')
CATALOG = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CATALOG)
SOURCE = ROOT / 'out/pecm30-ims-speech-pack-20261211/profiles-v1'
SOURCE_SHA = '4ef8beabc0a30527a7b82c61c99d6162ab42d3bff604048656da64fee6055ad3'


class SpeechPrepareTests(unittest.TestCase):
    def test_catalog_requires_external_source_pin_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(prefix='speech-catalog-', dir=ROOT / 'out') as temporary:
            output = Path(temporary) / 'pool'
            with self.assertRaises(ValueError):
                CATALOG.build(SOURCE, '0' * 64, output)
            self.assertFalse(output.exists())
            manifest = CATALOG.build(SOURCE, SOURCE_SHA, output)
            self.assertFalse(manifest['runtime_calibrated'] or manifest['modem_acceptance_proven'] or manifest['deployed'])
            self.assertEqual(len(manifest['files']), 29)
            with self.assertRaises(FileExistsError):
                CATALOG.build(SOURCE, SOURCE_SHA, output)

    def test_prepare_library_generation_preserves_uninstalled_backend_boundary(self):
        specification = importlib.util.spec_from_file_location('speech_prepare_build_test', ROOT / 'scripts/build-pecm30-speech-prepare.py')
        builder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(builder)
        with tempfile.TemporaryDirectory(prefix='speech-prepare-build-', dir=ROOT / 'out') as temporary:
            manifest = builder.build(Path(temporary) / 'candidate')
            self.assertTrue(manifest['explicit_preparation_implemented'])
            self.assertTrue(manifest['external_catalog_pin_required'])
            self.assertTrue(manifest['alive_ack_after_explicit_run'])
            self.assertTrue(manifest['transport_terminal_release_supported'])
            for key in ('automatic_preparation', 'native_mm_backend_registered', 'alsa_ucm_backend_implemented',
                        'voice_on_off_backend_implemented', 'normal_release_supported', 'modem_acceptance_proven',
                        'hardware_validated', 'deployed', 'runtime_calibrated'):
                self.assertFalse(manifest[key], key)

    def test_actual_root_owned_files_and_transport_handshake_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-prepare-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            manifest = CATALOG.build(SOURCE, SOURCE_SHA, directory / 'pool')
            environment = dict(os.environ, TMPDIR=str(directory), PECM30_SPEECH_POOL=str(directory / 'pool'),
                               PECM30_SPEECH_CATALOG_SHA=manifest['catalog_sha256'],
                               PECM30_SPEECH_TEST_BLOB=str(SOURCE / 'handsfree-volume0.bin'))
            for runtime in ('pecm30-speech-parameter-pool-runtime.c', 'pecm30-speech-prepare-runtime.c'):
                with self.subTest(runtime=runtime):
                    binary = directory / runtime.removesuffix('.c')
                    sources = [ROOT / 'scripts/tests' / runtime, ROOT / 'scripts/pecm30-speech-parameter-pool.c']
                    if runtime == 'pecm30-speech-prepare-runtime.c':
                        sources.extend(ROOT / 'scripts' / name for name in ('pecm30-speech-protocol.c', 'pecm30-speech-info.c'))
                    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                                    '-I', str(ROOT / 'scripts'), '-I', str(ROOT / 'scripts/tests'),
                                    *(str(source) for source in sources), '-o', str(binary), *flags], check=True)
                    subprocess.run(['unshare', '-Ur', str(binary)], env=environment, check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
