#!/usr/bin/env python3
"""Exercise explicit Hostless PCM control with genuine ALSA null streams, never real audio devices."""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_pcm_builder', ROOT / 'scripts/build-pecm30-speech-pcm.py')
BUILDER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILDER)


class SpeechPcmTests(unittest.TestCase):
    def test_candidate_is_explicit_uninstalled_and_does_not_replace_media_ucm(self):
        configuration = ROOT / 'rootfs/archlinuxarm/usr/share/alsa/ucm2/MediaTek/mt6853-mt6359'
        before = {path.name: path.read_bytes() for path in configuration.iterdir() if path.is_file()}
        with tempfile.TemporaryDirectory(prefix='speech-pcm-build-', dir=ROOT / 'out') as temporary:
            output = Path(temporary) / 'candidate'
            manifest = BUILDER.build(output)
            self.assertTrue(manifest['explicit_hostless_duplex_pcm_implemented'])
            self.assertTrue(manifest['real_alsa_state_readback'])
            self.assertTrue(manifest['private_alsa_configuration'])
            for field in ('alsa_ucm_route_backend_implemented', 'media_ownership_barrier_implemented',
                          'native_mm_backend_registered', 'normal_modem_channel_release_supported',
                          'automatic_pcm_open', 'automatic_pcm_start', 'automatic_xrun_recovery',
                          'cpu_audio_samples_written', 'modem_acceptance_proven', 'hardware_access_during_build',
                          'hardware_validated', 'deployed', 'default_enabled'):
                self.assertFalse(manifest[field], field)
            self.assertEqual(manifest, json.loads((output / 'pcm-manifest.json').read_text()))
            for name, digest in manifest['source'].items():
                self.assertEqual(BUILDER.digest(output / name), digest)
            with self.assertRaises(FileExistsError):
                BUILDER.build(output)
            with self.assertRaises(ValueError):
                BUILDER.build(ROOT / 'not-an-output-directory')
        self.assertEqual(before, {path.name: path.read_bytes() for path in configuration.iterdir() if path.is_file()})

    def test_actual_null_duplex_with_fixture_identity_and_period_wakeup_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0', 'alsa'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-pcm-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            binary = directory / 'pcm-runtime'
            subprocess.run([
                'cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-pcm-runtime.c'),
                '-o', str(binary), *flags,
            ], check=True)
            subprocess.run([str(binary)], check=True, timeout=30,
                           env=dict(os.environ, TMPDIR=str(directory), ALSA_CONFIG_PATH=str(directory / 'no-global-alsa.conf')))

    def test_hostless_start_policy_matches_real_kernel_and_cannot_supply_route_proof(self):
        kernel = (ROOT / 'linux/include/sound/pcm.h').read_text()
        helper = kernel[kernel.index('static inline int snd_pcm_playback_data('):]
        self.assertIn('runtime->stop_threshold >= runtime->boundary', helper[:helper.index('\n}')])
        header = (ROOT / 'scripts/pecm30-speech-pcm.h').read_text()
        self.assertNotIn('Pecm30SpeechProof', header)
        source = (ROOT / 'scripts/pecm30-speech-pcm.c').read_text()
        for forbidden in ('snd_pcm_write', 'snd_pcm_read', 'snd_pcm_recover', 'snd_pcm_resume', 'snd_pcm_drain',
                          'snd_use_case_', 'snd_ctl_elem_write', 'route_enabled = TRUE'):
            self.assertNotIn(forbidden, source)


if __name__ == '__main__':
    unittest.main()
