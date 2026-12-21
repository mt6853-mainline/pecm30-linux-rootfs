#!/usr/bin/env python3
"""Verify the real hostless speech graph and callbacks without opening ALSA, a modem or a network."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / 'linux/sound/soc/mediatek/mt8192'
BEFORE = ROOT / 'artifacts/pecm30-ims-speech-20261210/before-sources'


def array(source, name):
    start = source.index(name + '[] = {')
    return source[start:source.index('\n};', start) + 3]


def enum_values(source):
    start = source.index('enum {') + len('enum {')
    entries = source[start:source.index('};', start)].split(',')
    values = {}
    current = 0
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split('=')
        name = parts[0].strip()
        if len(parts) == 2:
            value = parts[1].strip()
            current = values[value] if value in values else int(value, 0)
        values[name] = current
        current += 1
    return values


def routes(source):
    return set((sink, control or None, origin) for sink, control, origin in
               re.findall(r'\{\s*"([^"]+)"\s*,\s*(?:"([^"]+)"|NULL)\s*,\s*"([^"]+)"\s*\}', source))


class SpeechTests(unittest.TestCase):
    def test_routes_are_original_md1_pcm2_and_have_real_controls(self):
        source = (AUDIO / 'mt8192-dai-pcm.c').read_text()
        speech = routes(array(source, 'mt6853_speech_routes'))
        vendor = routes((ROOT / 'reference/mt6853-ims-audio/mt6853-dai-hostless.c').read_text())
        self.assertEqual(len(speech), 16)
        self.assertLessEqual(speech, vendor)
        self.assertTrue(all('PCM_1' not in str(route) and 'PCM 1' not in str(route) for route in speech))
        adda = (AUDIO / 'mt8192-dai-adda.c').read_text()
        complete = source + adda
        widgets = set(re.findall(r'SND_SOC_DAPM_\w+\(\s*"([^"]+)"', complete))
        streams = set(re.findall(r'\.stream_name\s*=\s*"([^"]+)"', complete))
        controls = {name: set(re.findall(r'SOC_DAPM_SINGLE_AUTODISABLE\(\s*"([^"]+)"', body))
                    for name, body in re.findall(r'static const struct snd_kcontrol_new\s+(\w+)\[\]\s*=\s*\{(.*?)\n\};', complete, re.S)}
        mixers = dict(re.findall(r'SND_SOC_DAPM_MIXER\(\s*"([^"]+)"\s*,\s*[^,]+,\s*[^,]+,\s*[^,]+,\s*(\w+)\s*,', complete))
        for sink, control, origin in speech:
            self.assertIn(sink, widgets | streams)
            self.assertIn(origin, widgets | streams)
            if control:
                self.assertIn(control, controls[mixers[sink]])
        self.assertIn(('PCM 2 Capture', None, 'MD1_TO_AFE'), routes(source))
        self.assertIn(('AFE_TO_MD1', None, 'PCM 2 Playback'), routes(source))

    def test_old_dai_ids_and_media_pcm_order_are_preserved(self):
        original = enum_values((BEFORE / 'mt8192-afe-common.h').read_text())
        current = enum_values((AUDIO / 'mt8192-afe-common.h').read_text())
        self.assertEqual({name: current[name] for name in original if name != 'MT8192_DAI_NUM'},
                         {name: value for name, value in original.items() if name != 'MT8192_DAI_NUM'})
        self.assertEqual(current['MT8192_DAI_HOSTLESS_SPEECH'], original['MT8192_DAI_NUM'])
        self.assertEqual(current['MT8192_DAI_NUM'], original['MT8192_DAI_NUM'] + 1)
        before = (BEFORE / 'mt8192-mt6359-rt1015-rt5682.c').read_text()
        after = (AUDIO / 'mt8192-mt6359-rt1015-rt5682.c').read_text()
        old_card = array(before, 'mt6853_mt6359_dai_links')
        new_card = array(after, 'mt6853_mt6359_dai_links')
        names = lambda body: re.findall(r'\.name\s*=\s*"([^"]+)"', body)
        self.assertEqual([name for name in names(new_card) if name not in ('Hostless_Speech', 'PCM 2')], names(old_card))
        self.assertGreater(names(new_card).index('Hostless_Speech'), names(new_card).index('Capture_Mono_3'))
        self.assertLess(names(new_card).index('Hostless_Speech'), names(new_card).index('Primary Codec'))
        self.assertEqual(array(after, 'mt8192_mt6359_dai_links'), array(before, 'mt8192_mt6359_dai_links'))
        speech_link = re.search(r'\{\s*\.name = "Hostless_Speech",(.*?)\n\t\},', new_card, re.S).group(1)
        self.assertIn('.dynamic = 1', speech_link)
        self.assertIn('SND_SOC_DAILINK_REG(mt6853_hostless_speech)', speech_link)
        pcm_link = re.search(r'\{\s*\.name = "PCM 2",(.*?)\n\t\},', new_card, re.S).group(1)
        self.assertIn('.no_pcm = 1', pcm_link)
        self.assertIn('SND_SOC_DAILINK_REG(pcm2)', pcm_link)
        self.assertIn('mt8192_dai_speech_register,', (AUDIO / 'mt8192-afe-pcm.c').read_text())

    def test_real_startup_registration_and_pointer_callbacks(self):
        pcm = (AUDIO / 'mt8192-dai-pcm.c').read_text()
        header = (AUDIO / 'mt8192-afe-common.h').read_text()
        platform = (ROOT / 'linux/sound/soc/mediatek/common/mtk-afe-platform-driver.c').read_text()
        enum_start = header.index('enum {')
        macro_start = pcm.index('#define MTK_PCM_RATES')
        macro_end = pcm.index('static struct snd_soc_dai_driver mtk_dai_pcm_driver', macro_start)
        pointer_start = platform.index('snd_pcm_uframes_t mtk_afe_pcm_pointer(')
        pointer_end = platform.index('\nEXPORT_SYMBOL_GPL(mtk_afe_pcm_pointer)', pointer_start)
        with tempfile.TemporaryDirectory(prefix='speech-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'speech-actual.inc').write_text(
                header[enum_start:header.index('};', enum_start) + 2] + '\n' + pcm[macro_start:macro_end] +
                pcm[pcm.index('static const struct snd_pcm_hardware mt6853_speech_hardware'):])
            (directory / 'pointer-actual.inc').write_text(platform[pointer_start:pointer_end])
            binary = directory / 'speech-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-speech-runtime.c'),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
