#!/usr/bin/env python3
"""Run the actual IMS RPC decoder and DPMAIF functions in one synthetic C fixture."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-lhif-20261213'
DP = ROOT / 'out/pecm30-ims-ra-20261213/src/dpmaif'
PREFIX = ROOT / 'out/pecm30-ims-prefix-20261213/src/dpmaif'
PARK = ROOT / 'out/pecm30-ims-park-20261213/src/dpmaif'
RENEW = ROOT / 'out/pecm30-ims-renew-20261213/src/dpmaif'
NDOPT = ROOT / 'out/pecm30-ims-ndopt-20261213/src/dpmaif'
INFINITE = ROOT / 'out/pecm30-ims-infinite-20261213/src/dpmaif'
FRESH = ROOT / 'out/pecm30-ims-freshra-20261214/src/dpmaif'
MD = WORK / 'src/loader/pecm30-md-loader.c'
PREVIOUS = ROOT / 'out/pecm30-speech-cold-20261212/md-module-v1/pecm30-md-loader.c'


def function(source, name):
    match = re.search(rf'^static [^;{{}}]*\b{re.escape(name)}\([^;{{}}]*\)\n\{{', source, re.M)
    if not match:
        raise ValueError(name)
    return source[match.start():source.index('\n}', match.end()) + 2]


class LhifTests(unittest.TestCase):
    def test_loader_delta(self):
        self.assertEqual(MD.read_bytes(), PREVIOUS.read_bytes().replace(
            b'*interface > 20 || *queue != 2', b'*interface > 20 || (*queue != 2 && (*interface != 0 || *queue != 3))'))

    def run_fixture(self, compiler, flags, runner=(), dp=DP, save=None, speech=False):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            directory = Path(directory)
            for name, source in [('format', dp.parent / 'pecm30-dpmaif-format.h'),
                                 ('ims-rx', dp / 'pecm30-dpmaif-ims-rx.h'),
                                 ('hw', dp / 'pecm30-dpmaif-hw.h'), ('guard', dp / 'pecm30-dpmaif-guard.h')]:
                (directory / (name + '.inc')).write_text(re.sub(r'^#include [<"].*[>"]\n', '', source.read_text(), flags=re.M))
            driver = (dp / 'pecm30-dpmaif.c').read_text()
            helpers = [function(driver, name) for name in ('dpmaif_ims_private', 'dpmaif_remap_queue',
                'dpmaif_stop_locked', 'dpmaif_refill_bat', 'dpmaif_receive_payload', 'dpmaif_receive',
                'dpmaif_transmit', 'dpmaif_get_ims_binding', 'dpmaif_hold_locked')]
            if dp in (PREFIX, PARK, RENEW):
                self.assertEqual((dp / 'pecm30-ims-ra-prefix.h').read_bytes(),
                                 (ROOT / 'scripts/pecm30-ims-ra-prefix.h').read_bytes())
            if dp in (PREFIX, PARK, RENEW, NDOPT, INFINITE, FRESH):
                helpers[1:1] = [function(driver, name) for name in ('dpmaif_ra_owned', 'dpmaif_ra_receive', 'dpmaif_ra_access')]
                flags = [*flags, '-DPECM30_TEST_IMS_PREFIX']
            if dp == FRESH:
                flags = [*flags, '-DPECM30_TEST_IMS_FRESH']
            if dp in (INFINITE, FRESH):
                flags = [*flags, '-DPECM30_TEST_IMS_INFINITE']
            if dp in (NDOPT, INFINITE, FRESH):
                flags = [*flags, '-DPECM30_TEST_IMS_NDOPT']
            if dp in (RENEW, NDOPT, INFINITE, FRESH):
                flags = [*flags, '-DPECM30_TEST_IMS_RENEW']
            if dp in (PARK, RENEW, NDOPT, INFINITE, FRESH):
                helpers.extend(function(driver, name) for name in ('dpmaif_md_off', 'dpmaif_park_locked'))
                loader_root = PARK.parent
                if speech:
                    loader_root = ROOT / 'out/pecm30-ims-tty-20261213'
                    flags = [*flags, '-DPECM30_TEST_IMS_SPEECH']
                loader = (loader_root / 'loader/pecm30-ims-terminal.inc').read_text()
                (directory / 'terminal.inc').write_text('\n'.join(function(loader, name) for name in (
                    'ims_stop_idle', 'ims_stop_worker', 'ims_stop_power_proof', 'ims_stop_commit')))
                flags = [*flags, '-DPECM30_TEST_IMS_PARK']
            helpers += [function(MD.read_text(), name) for name in ('rpc_param_buf', 'rpc_lhif_remap')]
            (directory / 'driver.inc').write_text('\n'.join(helpers))
            binary = directory / 'fixture'
            subprocess.run([compiler, '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                '-DPECM30_TEST_IMS_LHIF', *flags, '-I', directory, '-I', dp,
                ROOT / 'scripts/tests/pecm30-dpmaif.c', '-o', binary], check=True)
            subprocess.run([*runner, binary], check=True, timeout=30)
            if save is not None:
                with save.open('xb') as output:
                    output.write(binary.read_bytes())

    def test_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'])

    def test_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'])

    def test_prefix_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], dp=PREFIX)

    def test_prefix_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=PREFIX)

    def test_park_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], dp=PARK)

    def test_park_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=PARK)

    def test_renew_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], dp=RENEW)

    def test_renew_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=RENEW)

    def test_ndopt_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], dp=NDOPT)

    def test_ndopt_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=NDOPT)

    def test_infinite_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'], dp=INFINITE)

    def test_infinite_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=INFINITE)

    def test_fresh_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'],
                         dp=FRESH, speech=True)

    def test_fresh_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=FRESH, speech=True)

    def test_speech_park_native(self):
        self.run_fixture('cc', ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie'],
                         dp=INFINITE, speech=True)

    def test_speech_park_arm64(self):
        self.run_fixture('aarch64-linux-gnu-gcc', ['-static'], ['qemu-aarch64-static'], dp=INFINITE, speech=True)


if __name__ == '__main__':
    unittest.main()
