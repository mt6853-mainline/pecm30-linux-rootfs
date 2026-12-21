#!/usr/bin/env python3
"""Compile the separate read-only ownership provider and replay the real state machine."""

import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
WORK = ROOT / 'out/pecm30-ims-speech-owner-20261213'
BASE = runpy.run_path(str(SCRIPTS / 'test-pecm30-ims-speech-stop.py'))
UNIT = 'pecm30-ims-speech-owner.inc'
TRACK = runpy.run_path(str(SCRIPTS / 'pecm30-ims-speech-continuity.py'))['SpeechContinuity']


def build_loader(directory):
    for pattern in ('Makefile', '*.inc', '*.h', 'pecm30-md-loader.c'):
        for path in BASE['LOADER'].glob(pattern):
            shutil.copyfile(path, directory / path.name)
    terminal = directory / 'pecm30-ims-terminal.inc'
    if hashlib.sha256(terminal.read_bytes()).hexdigest() != 'a5f39f067cb4b0ca84a841535f1466e56c80ebebe42cd534b1e1439e3a7372b0':
        raise ValueError('unexpected terminal provider')
    shutil.copyfile(SCRIPTS / UNIT, directory / UNIT)
    with terminal.open('a') as stream:
        stream.write(f'\n#include "{UNIT}"\n')
    subprocess.run(['bwrap', '--unshare-net', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc',
                    '--bind', directory, directory, '--setenv', 'TMPDIR', directory, 'make', '-s', '-C',
                    ROOT / 'linux/out/second', 'ARCH=arm64', 'CROSS_COMPILE=aarch64-linux-gnu-',
                    f'M={directory}', f'MO={directory}',
                    f'KBUILD_EXTRA_SYMBOLS={ROOT}/out/pecm30-md-owner-atf-20261210/module/Module.symvers',
                    'modules'], check=True)
    print('ARM64 candidate:', directory.relative_to(ROOT), hashlib.sha256((directory / 'pecm30-md-loader.ko').read_bytes()).hexdigest())


def replay(directory):
    parameters = BASE['fixture'](directory)
    fixture = directory / 'fixture.c'
    source = fixture.read_text().replace('int main(', f'#include "tests/{UNIT}"\nint main(')
    source = source.replace('check_speech_stop();', 'check_speech_owner(); check_speech_stop();')
    assert source.count('check_speech_owner();') == 1
    fixture.write_text(source)
    evidence = []
    for tool, flags, prefix in [('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], []),
                                ('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'])]:
        binary = directory / 'fixture'
        subprocess.run([tool, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', *flags,
                        '-I', directory, '-I', BASE['LOADER'], '-I', SCRIPTS, '-I', SCRIPTS / 'tests', fixture,
                        *(SCRIPTS / f'pecm30-speech-{name}.c' for name in ('protocol', 'info', 'controls')),
                        '-o', binary], check=True)
        data = subprocess.check_output([*prefix, binary, ROOT / 'artifacts/pecm30-ims-speech-protocol-20261211/md-alive-capture.bin',
                                        *parameters], timeout=60)
        evidence.append(data)
    if evidence[0] != evidence[1] or evidence[0].count(b'receipt: held-v1 ') != 22:
        raise ValueError('incomplete or diverging ARM64 and host receipts')
    print(evidence[0].decode(), end='')
    return [line.removeprefix('receipt: ') for line in evidence[0].decode().splitlines() if line.startswith('receipt: ')]


class Continuity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(dir=WORK) as scratch:
            cls.rows = replay(Path(scratch))

    def test_all_pairwise_sampling_intervals(self):
        for index, first in enumerate(self.rows):
            for later in self.rows[index:]:
                guard = TRACK(7, self.rows[0])
                guard.observe(first)
                guard.observe(later)

    def test_reject_replay_and_latch(self):
        for index, later in enumerate(self.rows):
            for first in self.rows[:index]:
                if first == later:
                    continue
                guard = TRACK(7, self.rows[0])
                guard.observe(later)
                with self.assertRaises(ValueError):
                    guard.observe(first)
                with self.assertRaises(ValueError):
                    guard.observe(later)

    def test_reject_foreign_or_impossible(self):
        for invalid in ('unconfirmed', 'retired', 'claimed-idle', self.rows[0] + '\n', self.rows[0].replace(' 7 ', ' 07 '),
                        'held-v1 1 7 0 0 0 33 0 0', 'held-v1 1 7 0 0 0 0 0 0', 'held-v1 1 7 1 1 3 1 0 0',
                        'held-v1 2 7 0 0 0 1 0 0', 'held-v1 1 8 0 0 0 1 0 0', 'held-v1 1 7 0 0 9 19 0 0',
                        'held-v1 1 7 1 1 5 3 12065 44832', 'held-v1 1 7 2 2 2 1 12064 44833',
                        'held-v1 1 7 1 18446744073709551616 3 1 0 44832'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                TRACK(7, self.rows[0]).observe(invalid)

    def test_no_start_midway(self):
        for row in self.rows[2:]:
            with self.assertRaises(ValueError):
                TRACK(7, row)

    def test_forbid_mock_acknowledgement(self):
        for queued, altered in [(5, 'held-v1 1 7 1 2 3 1 0 44832'), (7, 'held-v1 1 7 1 3 3 5 0 44832'),
                                (7, 'held-v1 1 7 1 3 8 1 12035 44832'), (8, 'held-v1 1 7 1 3 3 1 0 44803')]:
            guard = TRACK(7, self.rows[0])
            guard.observe(self.rows[queued])
            with self.assertRaises(ValueError):
                guard.observe(altered)


if __name__ == '__main__':
    os.umask(0o077)
    WORK.mkdir(exist_ok=True)
    os.environ['TMPDIR'] = str(WORK)
    build_loader(Path(tempfile.mkdtemp(prefix='loader.', dir=WORK)))
    unittest.main(verbosity=2)
