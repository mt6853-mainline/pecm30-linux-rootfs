#!/usr/bin/env python3
"""Replay the candidate speech retirement checks on simulated q0 and SHM."""

from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
WORK = ROOT / 'out/pecm30-ims-tty-20261213'
LOADER = WORK / 'loader'
TERMINAL = (LOADER / 'pecm30-ims-terminal.inc').read_text()
LHIF = runpy.run_path(str(SCRIPTS / 'test-pecm30-ims-lhif.py'))
function = LHIF['function']


def fixture(directory):
    driver = (LOADER / 'pecm30-md-loader.c').read_text()
    names = ('RINGBUF_HDR_MAGIC', 'RINGBUF_TAIL_MAGIC', 'MD_SW_MD1_TX_POWER_REQ', 'MD_SW_MD1_TX_POWER',
             'MD_GET_BATTERY_INFO', 'CCCI_MAGIC_NUM', 'CCISM_SHM_INIT_ACK', 'CCISM_SHM_INIT_DONE',
             'MD_SMEM_BLOCK_BASE', 'MD_SMEM_CCISM_MCU_OFF', 'MD_SMEM_CCISM_SIZE', 'CCIF_RCHNUM', 'CCIF_HS1',
             'AP_MD_C_BASE')
    definitions = '\n'.join(re.search(r'^#define ' + name + r'\s+[^\n]+', driver, re.M)[0] for name in names)
    (directory / 'actual-definitions.inc').write_text(definitions)
    for key, name in (('control', 'handle_control_queue'), ('retry', 'ccif_retry_timeout'), ('rearm', 'ccif_irqs_rearm')):
        (directory / f'actual-{key}.inc').write_text(function(driver, name))
    checks = ('ims_speech_quiet', 'ims_speech_fresh', 'ims_speech_state_get', 'ims_speech_retired')
    (directory / 'ims-speech.inc').write_text('\n'.join(function(TERMINAL, name) for name in checks))
    source = (SCRIPTS / 'tests/pecm30-speech-port-runtime.c').read_text()
    client = function(source, 'managed_client')
    fresh = client.replace('managed_client(', 'fresh_client(').replace('\tmanaged_copy_parameters(&file);\n', '')
    if 'managed_copy_parameters' in fresh:
        raise ValueError('not a fresh idle channel')
    source = source.replace(client, fresh + '\n' + client)
    source = source.replace('int main(', '#include "pecm30-ims-speech-stop.inc"\nint main(')
    source = re.sub('puts\\("PASS 42 .*?"\\);', 'check_speech_stop();', source)
    if source.count('check_speech_stop();') != 1:
        raise ValueError('missing replay entry')
    (directory / 'fixture.c').write_text(source)
    params = []
    for profile in ('Normal', 'Handsfree', '4_pole_Headset', '3_pole_Headset'):
        target = directory / profile
        subprocess.run([sys.executable, '-IB', SCRIPTS / 'pecm30-speech-params.py', '--profile', profile,
                        '--volume', '3', '--output', target], check=True, capture_output=True)
        params.append(target / 'speech-params.bin')
    return params


class Release(unittest.TestCase):
    def test_provider_unchanged_except_shutdown(self):
        previous = LHIF['PARK'].parent / 'loader'
        for pattern in ('*.h', 'pecm30-speech-*.inc', 'pecm30-md-loader.c', 'Makefile'):
            for source in previous.glob(pattern):
                self.assertEqual(source.read_bytes(), (LOADER / source.name).read_bytes())
        original = (previous / 'pecm30-ims-terminal.inc').read_text()
        self.assertEqual(TERMINAL.partition('static int ims_stop_worker')[2],
                         original.partition('static int ims_stop_worker')[2])
        self.assertIn('int result = ims_speech_retired();', function(TERMINAL, 'ims_stop_idle'))

    def run_fixture(self, compiler, flags, runner):
        with tempfile.TemporaryDirectory(dir=WORK) as scratch:
            directory = Path(scratch)
            params = fixture(directory)
            binary = directory / 'fixture'
            subprocess.run([compiler, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            *flags, '-I', directory, '-I', LOADER, '-I', SCRIPTS, '-I', SCRIPTS / 'tests',
                            directory / 'fixture.c',
                            *(SCRIPTS / f'pecm30-speech-{name}.c' for name in ('protocol', 'info', 'controls')),
                            '-o', binary], check=True)
            subprocess.run([*runner, binary, ROOT / 'artifacts/pecm30-ims-speech-protocol-20261211/md-alive-capture.bin',
                            *params], timeout=60, check=True)

    def test_sanitizers(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], [])

    def test_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'])


if __name__ == '__main__':
    unittest.main()
