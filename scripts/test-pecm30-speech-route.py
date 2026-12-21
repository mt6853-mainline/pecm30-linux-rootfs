#!/usr/bin/env python3
"""Exercise native route code in an isolated no-sound-device namespace, with explicit kernel-control fixtures."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_route_builder', ROOT / 'scripts/build-pecm30-speech-route.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


def matrix_controls():
    controls = []
    for filename, pattern, prefix in (
        ('mt8192-dai-adda.c', r'mtk_adda_dl_ch([1-4])_mix', 'ADDA_DL_CH'),
        ('mt8192-dai-pcm.c', r'mtk_pcm_2_playback_ch([1-5])_mix', 'PCM_2_PB_CH'),
    ):
        source = (ROOT / 'linux/sound/soc/mediatek/mt8192' / filename).read_text()
        blocks = re.findall(r'static const struct snd_kcontrol_new ' + pattern + r'\[\] = \{(.*?)\n\};', source, re.S)
        if len(blocks) != (4 if 'adda' in filename else 5):
            raise ValueError('kernel matrix control groups changed: ' + filename)
        for channel, body in blocks:
            for name in re.findall(r'SOC_DAPM_SINGLE_AUTODISABLE\("([^"]+)"', body):
                controls.append(prefix + channel + ' ' + name)
    if len(set(controls)) != len(controls) or len(controls) < 80:
        raise ValueError('kernel matrix inventory is incomplete or ambiguous')
    return controls


class SpeechRouteTests(unittest.TestCase):
    def test_candidate_is_local_explicit_and_never_modifies_hifi(self):
        directory = ROOT / 'rootfs/archlinuxarm/usr/share/alsa/ucm2/MediaTek/mt6853-mt6359'
        before = {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()}
        with tempfile.TemporaryDirectory(prefix='speech-route-build-', dir=ROOT / 'out') as temporary:
            output = Path(temporary) / 'candidate'
            manifest = BUILD.build(output)
            for name in ('native_alsa_voice_route_implemented', 'same_fd_control_locks', 'mute_before_route_mutation',
                         'explicit_unmute_requires_authorizer', 'restore_requires_authorizer', 'real_control_readback_implemented'):
                self.assertTrue(manifest[name], name)
            for name in ('media_ucm_modified', 'alsa_ucm_manager_used', 'media_ownership_barrier_implemented',
                         'native_mm_backend_registered', 'automatic_control_open', 'automatic_unmute',
                         'automatic_full_restore_on_free', 'modem_acceptance_proven', 'hardware_access_during_build',
                         'hardware_validated', 'deployed', 'default_enabled'):
                self.assertFalse(manifest[name], name)
            for name, expected in manifest['source'].items():
                self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), expected)
            self.assertEqual(manifest, json.loads((output / 'route-manifest.json').read_text()))
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
            with self.assertRaises(ValueError):
                BUILD.build(ROOT / 'not-a-route-build-directory')
        self.assertEqual(before, {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()})

    def test_actual_route_source_with_full_kernel_inventory_under_asan_ubsan(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0', 'alsa'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-route-runtime-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            (directory / 'actual-route-matrix.inc').write_text(''.join(json.dumps(name) + ',\n' for name in matrix_controls()))
            binary = directory / 'route-runtime'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), '-I', str(directory),
                            str(ROOT / 'scripts/tests/pecm30-speech-route-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run(['bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc', '--unshare-net',
                            '--die-with-parent', '--', str(binary)], check=True, timeout=30,
                           env=dict(os.environ, TMPDIR=str(directory), ALSA_CONFIG_PATH=str(directory / 'no-global-alsa.conf')))

    def test_matrix_and_codec_policy_match_current_kernel_and_existing_mic_mapping(self):
        source = (ROOT / 'scripts/pecm30-speech-route.c').read_text()
        controls = matrix_controls()
        required = source.split('static const gchar *required_matrix[] = {', 1)[1].split('};', 1)[0]
        for name in re.findall(r'"([^"]+)"', required):
            self.assertIn(name, controls)
        codec = (ROOT / 'linux/sound/soc/codecs/mt6359.c').read_text()
        self.assertIn('DECLARE_TLV_DB_SCALE(playback_tlv, -1000, 100, 0)', codec)
        self.assertIn('{"PGA_L_Mux", "AIN1", "AIN1"}', codec)
        self.assertIn('{"PGA_R_Mux", "AIN0", "AIN0"}', codec)
        self.assertIn('{"RCV Mux", "Voice Playback", "DACR"}', codec)
        self.assertIn('{"LOL Mux", "Playback", "DAC_3RD"}', codec)
        helper = (ROOT / 'rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack').read_text()
        self.assertIn('ctl "PGA_L_Mux" "AIN1"', helper)
        self.assertIn('ctl "ADC_L_Mux" "Left Preamplifier"', helper)
        header = (ROOT / 'scripts/pecm30-speech-route.h').read_text()
        self.assertNotIn('Pecm30SpeechProof', header)
        for forbidden in ('system (', 'popen (', 'snd_pcm_', 'snd_use_case_', 'EIMSCFG', 'modprobe', 'sudo'):
            self.assertNotIn(forbidden, source)


if __name__ == '__main__':
    unittest.main()
