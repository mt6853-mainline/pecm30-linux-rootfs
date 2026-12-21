#!/usr/bin/env python3
"""Exercise the real offline kernel rebase, strict verification and LK handoff emulator."""

import copy
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_boot', ROOT / 'scripts/build-pecm30-speech-boot.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)
KERNEL = ROOT / 'out/pecm30-speech-cold-20261212/kernel/Image'
KERNEL_SHA = 'beb69d6e04aa963d67cb9634d8cab6dfa3b04c028efbe0adb7e51d285bb6dfae'


class SpeechBootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-boot-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.source, cls.original, cls.builder, cls.utility = BUILD.inputs()
        cls.kernel = KERNEL.read_bytes()
        cls.result = BUILD.build(KERNEL, KERNEL_SHA, cls.directory / 'pair')
        cls.normal = (cls.directory / 'pair/normal.img').read_bytes()
        cls.masked = (cls.directory / 'pair/masked.img').read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def verify(self, image=None, metadata=None):
        BUILD.verify(self.normal if image is None else image,
                     self.result['normal'] if metadata is None else metadata,
                     self.source, self.original, self.kernel, self.builder, self.utility, self.directory)

    def test_real_pair_and_unchanged_ramdisk_and_fdt(self):
        self.assertIn(b'Hostless_Speech\0', self.kernel)
        self.assertNotEqual(BUILD.digest(self.kernel), self.source['kernel_sha256'])
        self.verify()
        self.verify(self.masked, self.result['masked'])
        self.assertEqual(self.result['normal']['real_dtb_sha256'], self.source['real_dtb_sha256'])
        self.assertEqual(self.result['normal']['ramdisk_sha256'], self.source['ramdisk_sha256'])
        for metadata in self.result.values():
            self.assertFalse(metadata['deployment'])
            self.assertFalse(metadata['hardware_validated'])
            self.assertFalse(metadata['LK_release_algorithm_changed'])
            self.assertFalse(metadata['rootfs_ramdisk_changed'])
            self.assertEqual(metadata['kernel_sha256'], KERNEL_SHA)
        self.assertIn('user@.service', self.result['masked']['masked_units'])
        self.assertNotIn('systemd.mask=user@.service', self.result['normal']['header_and_fdt_bootargs'])

    def test_reject_kernel_ramdisk_trampoline_stage_and_padding_tampering(self):
        ramdisk = self.builder.align_up(2048 + len(self.kernel), 2048)
        trampoline = self.builder.align_up(ramdisk + self.source['ramdisk_size'], 2048)
        stage = int(self.result['normal']['stage_offset'], 16)
        for offset in (2048 + 128, ramdisk + 128, trampoline, trampoline + 8,
                       stage + 16, stage + self.source['stage_size'], len(self.normal) - 1):
            with self.subTest(offset=offset):
                image = bytearray(self.normal)
                image[offset] ^= 1
                with self.assertRaises(ValueError):
                    self.verify(bytes(image))

    def test_reject_fdt_corruption_even_with_updated_metadata(self):
        offset = int(self.result['normal']['real_dtb_src'], 16) - self.builder.DOWNLOAD_BASE
        size = self.result['normal']['real_dtb_size']
        dtb = bytearray(self.normal[offset:offset + size])
        model = self.utility.fdt_contents(bytes(dtb))['properties'][('/', 'model')]
        dtb[dtb.index(model)] ^= 1
        image = bytearray(self.normal)
        image[offset:offset + size] = dtb
        metadata = copy.deepcopy(self.result['normal'])
        metadata['real_dtb_sha256'] = BUILD.digest(bytes(image[offset:offset + size]))
        with self.assertRaisesRegex(ValueError, 'outside /chosen/bootargs'):
            self.verify(bytes(image), metadata)

    def test_reject_header_changes_id_truncation_and_extra_padding(self):
        for offset in (8, 12, 0x10, 0x14, 0x18, 0x20, 0x24, 0x28, 0x30, 0x240, 0x660, 0x670, 0x674, 0x700):
            with self.subTest(offset=offset):
                image = bytearray(self.normal)
                image[offset] ^= 1
                with self.assertRaises(ValueError):
                    self.verify(bytes(image))
        for image in (self.normal[:-2048], self.normal + bytes(2048)):
            metadata = copy.deepcopy(self.result['normal'])
            metadata['output_bytes'] = len(image)
            with self.assertRaises(ValueError):
                self.verify(image, metadata)

    def test_reject_false_stage_and_policy_metadata(self):
        for key, value in (('stage_offset', hex(int(self.result['normal']['stage_offset'], 16) + 2048)),
                           ('stage_addr', '0x511fd000'), ('stage_size', self.source['stage_size'] + 1),
                           ('masked_units', list(BUILD.MASKS[:-1])),
                           ('header_and_fdt_bootargs', self.result['normal']['header_and_fdt_bootargs'] + ' init=/bin/sh')):
            with self.subTest(key=key):
                metadata = copy.deepcopy(self.result['normal'])
                metadata[key] = value
                with self.assertRaises(ValueError):
                    self.verify(metadata=metadata)

    def test_reject_non_arm64_changed_offset_flags_and_bss_collision(self):
        for offset, value, format_string in ((56, 0, '<I'), (8, 0x80000, '<Q'),
                                              (24, 99, '<Q'), (16, 0x8000000, '<Q'), (16, 0, '<Q')):
            kernel = bytearray(self.kernel)
            struct.pack_into(format_string, kernel, offset, value)
            with self.assertRaises(ValueError):
                BUILD.arm64_layout(bytes(kernel), self.kernel, int(self.source['ramdisk_addr'], 16))

    def test_explicit_kernel_pin_and_source_pin_rejected_before_output(self):
        output = self.directory / 'rejected'
        with self.assertRaises(ValueError):
            BUILD.build(KERNEL, '0' * 64, output)
        self.assertFalse(output.exists())
        path = self.directory / 'changed-source.json'
        path.write_text('{}\n')
        with patch.object(BUILD, 'SOURCE', path), self.assertRaises(ValueError):
            BUILD.build(KERNEL, KERNEL_SHA, output)
        self.assertFalse(output.exists())
        with self.assertRaises(ValueError):
            BUILD.pinned_module(BUILD.LK_BUILDER, '0' * 64, 'changed_dependency')

    def test_source_corruption_and_existing_or_outside_output_rejected(self):
        image = bytearray(self.original)
        image[0x30] ^= 1
        with self.assertRaises(ValueError):
            BUILD.source_payloads(self.source, image, self.builder)
        for output in (self.directory / 'pair', ROOT / 'not-out'):
            with self.assertRaises((ValueError, FileExistsError)):
                BUILD.build(KERNEL, KERNEL_SHA, output)
        self.assertEqual((self.directory / 'pair/normal.img').read_bytes(), self.normal)

    def test_real_lk_handoff_for_both_new_images(self):
        for name in ('normal', 'masked'):
            result = subprocess.run(['python3', str(ROOT / 'scripts/test-pecm30-modem-lk-release-stage.py'),
                                     '--manifest', str(self.directory / ('pair/' + name + '.json'))],
                                    check=True, capture_output=True, text=True)
            self.assertIn('PASS 4 tests', result.stdout)
            print(name + ': ' + result.stdout, end='')


if __name__ == '__main__':
    unittest.main()
