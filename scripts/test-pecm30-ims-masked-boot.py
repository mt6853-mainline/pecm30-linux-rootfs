#!/usr/bin/env python3
"""Verify pinned masked-boot derivation, full FDT equivalence and unchanged LK handoff layout."""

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
SPECIFICATION = importlib.util.spec_from_file_location('ims_masked_boot_test', ROOT / 'scripts/build-pecm30-ims-masked-boot.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)
INSTALL_SPECIFICATION = importlib.util.spec_from_file_location('ims_masked_install_test', ROOT / 'scripts/install-pecm30-ims-cold.py')
INSTALL = importlib.util.module_from_spec(INSTALL_SPECIFICATION)
INSTALL_SPECIFICATION.loader.exec_module(INSTALL)


class MaskedBootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='ims-masked-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.output = cls.directory / 'boot.img'
        cls.manifest = cls.directory / 'manifest.json'
        cls.metadata = BUILD.build(cls.output, cls.manifest)
        cls.source = json.loads(BUILD.SOURCE_MANIFEST.read_text())
        cls.original = (ROOT / cls.source['output']).read_bytes()
        cls.image = cls.output.read_bytes()
        cls.real_offset = int(cls.source['real_dtb_src'], 16) - int(cls.source['download_base'], 16)
        cls.old_dtb = cls.original[cls.real_offset:cls.real_offset + cls.source['real_dtb_size']]
        cls.dtb = cls.image[cls.real_offset:cls.real_offset + cls.metadata['real_dtb_size']]

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_full_layout_preserves_payload_trampoline_stage_addresses_and_non_cmdline_header(self):
        self.assertEqual(len(self.image), len(self.original))
        self.assertEqual(self.image[2048:self.real_offset], self.original[2048:self.real_offset])
        stage = int(self.source['stage_offset'], 16)
        self.assertEqual(self.image[stage + self.source['stage_size']:], self.original[stage + self.source['stage_size']:])
        before, after = bytearray(self.original[:2048]), bytearray(self.image[:2048])
        for start, end in ((0x40, 0x240), (0x260, 0x660)):
            before[start:end] = after[start:end]
        self.assertEqual(before, after)
        for name in ('kernel_size', 'kernel_sha256', 'ramdisk_size', 'ramdisk_sha256', 'trampoline_hex',
                     'stage_addr', 'stage_offset', 'stage_size', 'stage_source_sha256', 'input', 'input_sha256',
                     'real_dtb_src', 'real_dtb_dst', 'skip_release'):
            self.assertEqual(self.metadata[name], self.source[name], name)
        self.assertNotEqual(self.metadata['stage_sha256'], self.source['stage_sha256'])
        self.assertEqual(self.metadata['output_sha256'], BUILD.digest(self.image))

    def test_all_four_masks_match_installer_and_fdt_and_header_command_line(self):
        self.assertEqual(BUILD.UNITS, INSTALL.UNITS)
        arguments = BUILD.command_line(self.image[:2048])
        self.assertGreater(len(arguments), 512)
        self.assertTrue(self.image[0x260:0x660].split(b'\0', 1)[0])
        self.assertEqual(BUILD.fdt_contents(self.dtb)['properties'][BUILD.BOOTARGS], arguments.encode() + b'\0')
        self.assertEqual(arguments, BUILD.command_line(self.original[:2048]) +
                         ''.join(' systemd.mask=' + unit for unit in INSTALL.UNITS))
        for unit in INSTALL.UNITS:
            self.assertEqual(arguments.split().count('systemd.mask=' + unit), 1)
        BUILD.compare_fdt(self.old_dtb, self.dtb, arguments)
        self.assertFalse(self.metadata['diagnostic_derivation']['MD_cold_witness_proven'])
        self.assertFalse(self.metadata['diagnostic_derivation']['hardware_started'])

    def test_android_command_line_boundary_roundtrips_and_rejects_overflow(self):
        for length in (0, 511, 512, 513, 1535):
            header = bytearray(self.original[:2048])
            arguments = 'test=' + 'a' * (length - 5) if length else ''
            BUILD.replace_command_line(header, arguments)
            self.assertEqual(BUILD.command_line(header), arguments)
            self.assertEqual(len(header), 2048)
        for arguments in ('a' * 1536, 'bad\0argument'):
            with self.assertRaises(ValueError):
                BUILD.replace_command_line(bytearray(self.original[:2048]), arguments)

    def test_fdt_verifier_rejects_non_bootargs_property_change(self):
        path = self.directory / 'modified.dtb'
        path.write_bytes(self.dtb)
        subprocess.run(['fdtput', '-t', 's', str(path), '/', 'model', 'not-the-approved-board'], check=True)
        with self.assertRaisesRegex(ValueError, 'outside /chosen/bootargs'):
            BUILD.compare_fdt(self.old_dtb, path.read_bytes(), BUILD.command_line(self.image))

    def test_fdt_verifier_rejects_reservation_and_bootcpu_change(self):
        for offset in (28, 40):
            modified = bytearray(self.dtb)
            modified[offset] ^= 1
            with self.assertRaises(ValueError):
                BUILD.compare_fdt(self.old_dtb, bytes(modified), BUILD.command_line(self.image))

    def test_fdt_verifier_rejects_truncation_corrupt_size_version_and_tokens(self):
        for value in (self.dtb[:32], self.dtb[:-1], b'bad!' + self.dtb[4:]):
            with self.assertRaises(ValueError):
                BUILD.fdt_contents(value)
        for offset, value in ((20, 18), (8, len(self.dtb) + 4),
                              (struct.unpack_from('>I', self.dtb, 8)[0], 99)):
            modified = bytearray(self.dtb)
            struct.pack_into('>I', modified, offset, value)
            with self.assertRaises(ValueError):
                BUILD.fdt_contents(bytes(modified))

    def test_source_image_and_layout_metadata_mismatch_rejected_before_stage_build(self):
        with self.assertRaisesRegex(ValueError, 'source image mismatch'):
            BUILD.derive(self.original[:-1], self.source, None, self.directory)
        source = copy.deepcopy(self.source)
        source['kernel_size'] += 1
        with self.assertRaisesRegex(ValueError, 'payload layout mismatch'):
            BUILD.derive(self.original, source, None, self.directory)

    def test_no_existing_output_overwrite_or_paths_outside_out(self):
        for output, manifest in ((self.output, self.directory / 'new.json'),
                                 (self.directory / 'new.img', self.manifest),
                                 (ROOT / 'unapproved.img', self.directory / 'new.json'),
                                 (self.directory / 'same', self.directory / 'same')):
            with self.assertRaises(ValueError):
                BUILD.build(output, manifest)
        self.assertEqual(self.output.read_bytes(), self.image)

    def test_changed_manifest_is_rejected_before_image_or_stage_access(self):
        path = self.directory / 'changed-manifest.json'
        path.write_text('{}\n')
        with patch.object(BUILD, 'SOURCE_MANIFEST', path), self.assertRaisesRegex(ValueError, 'source manifest mismatch'):
            BUILD.build(self.directory / 'changed.img', self.directory / 'changed.json')
        self.assertFalse((self.directory / 'changed.img').exists())

    def test_true_lk_helper_and_stage_execute_all_existing_unicorn_assertions(self):
        result = subprocess.run(['python3', str(ROOT / 'scripts/test-pecm30-modem-lk-release-stage.py'),
                                 '--manifest', str(self.manifest)], check=True, capture_output=True, text=True)
        self.assertIn('PASS 4 tests', result.stdout)
        print(result.stdout, end='')


if __name__ == '__main__':
    unittest.main()
