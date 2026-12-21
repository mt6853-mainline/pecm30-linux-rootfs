#!/usr/bin/env python3
"""Verify vendor-default Gen95 parameter compilation against actual handset ARM64 packing and subset search."""

import dataclasses
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)
    return module


PACK = load('speech_parameter_compiler_test', 'scripts/pecm30-speech-params.py')
REFERENCE = load('speech_parameter_native_test', 'scripts/tests/pecm30-speech-parser-reference.py')


class SpeechParameterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler = PACK.ParameterCompiler()
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-params-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def source_copy(self, destination):
        destination.mkdir()
        for filename in self.compiler.hashes:
            shutil.copyfile(PACK.DEFAULT_XML / filename, destination / filename)
        return destination

    def test_all_four_physical_profiles_and_seven_volume_levels_match_full_native_48_kib_output(self):
        for profile, (input_device, output_device, features) in PACK.PROFILES.items():
            reference = REFERENCE.ParserReference()
            for volume in range(7):
                with self.subTest(profile=profile, volume=volume):
                    actual, identity = self.compiler.compile(PACK.Request(profile, volume))
                    expected = reference.compile(input_device, output_device, volume, features)
                    self.assertEqual(actual, expected)
                    self.assertEqual(identity['sha256'], hashlib.sha256(expected).hexdigest())
                    self.assertEqual(identity['size'], 49152)
                    self.assertEqual(identity['network_aliases'], ['GSM'] * 8)
                    self.assertEqual(identity['scope'], 'vendor-default-xml-only')
                    self.assertFalse(identity['runtime_overrides_collected'])
                    self.assertFalse(identity['modem_acceptance_proven'])
                    self.assertFalse(identity['deployed'] or identity['hardware_access'])
            self.assertTrue(reference.lookup_trace)

    def test_scene_nb_quality_and_parser_counter_boundaries_match_native(self):
        reference = REFERENCE.ParserReference()
        for scene, counter, nb_quality in (('Default', 255, False), ('Default', 1, True),
                                            ('App1', 0, False), ('App2', 2, True)):
            request = PACK.Request('Normal', 3, scene, parser_counter=counter, nb_quality=nb_quality)
            actual, identity = self.compiler.compile(request)
            expected = reference.compile(0x80000004, 1, 3, counter=counter, nb_quality=nb_quality, scene=scene)
            self.assertEqual(actual, expected)
            self.assertEqual(struct.unpack_from('<H', actual, 3082)[0], counter)

    def test_super_volume_flag_is_not_magi_conference_and_is_not_exposed_as_a_voice_route(self):
        reference = REFERENCE.ParserReference()
        self.assertEqual(reference.speech_profile(2, 0), 2)
        self.assertEqual(reference.speech_profile(2, 0x20), 16)
        self.assertEqual(self.compiler.options['SPH_PARAM_SV'], 'no')
        with self.assertRaises(ValueError):
            self.compiler.compile(PACK.Request('MagiConference', 3))
        blob, identity = self.compiler.compile(PACK.Request('Handsfree', 3))
        self.assertEqual(identity['feature_mask'], 0)
        self.assertEqual(sum(entry['family'] == 'SpeechDMNR' for entry in identity['selections']), 6)

    def test_xml_coefficients_are_used_and_source_hashes_trace_overrides(self):
        directory = self.source_copy(self.directory / 'changed-xml')
        path = directory / 'Speech_AudioParam.xml'
        tree = ET.parse(path)
        entry = tree.find('./ParamUnitPool/ParamUnit[@param_id="12"]/Param[@name="speech_mode_para"]')
        words = entry.attrib['value'].split(',')
        words[0] = '0xABCD'
        entry.set('value', ','.join(words))
        tree.write(path, encoding='utf-8', xml_declaration=True)
        compiler = PACK.ParameterCompiler(directory)
        actual, identity = compiler.compile(PACK.Request('Normal', 3))
        native = REFERENCE.ParserReference(directory).compile(0x80000004, 1, 3)
        original, previous = self.compiler.compile(PACK.Request('Normal', 3))
        self.assertEqual(actual, native)
        self.assertNotEqual(actual, original)
        self.assertNotEqual(identity['source']['Speech_AudioParam.xml'], previous['source']['Speech_AudioParam.xml'])
        self.assertEqual(sum(actual[index] != original[index] for index in range(len(actual))), 16)

    def test_malformed_fields_wrong_versions_or_unknown_requests_do_not_produce_blobs(self):
        original = PACK.Request('Normal', 3)
        for changes in ({'volume': -1}, {'volume': 7}, {'volume': True}, {'profile': 'Unknown'},
                        {'modem_version': 0x2000}, {'parser_counter': -1}, {'parser_counter': 256},
                        {'nb_quality': 1}, {'scene': 'Unlisted'}):
            with self.assertRaises(ValueError):
                self.compiler.compile(dataclasses.replace(original, **changes))
        for index, replacement in enumerate(('0x10000', '-1', '0x1,0x2', 'nan')):
            directory = self.source_copy(self.directory / ('invalid-xml-' + str(index)))
            path = directory / 'Speech_AudioParam.xml'
            tree = ET.parse(path)
            entry = tree.find('./ParamUnitPool/ParamUnit[@param_id="12"]/Param[@name="speech_mode_para"]')
            entry.set('value', replacement)
            tree.write(path, encoding='utf-8', xml_declaration=True)
            with self.assertRaises(ValueError):
                PACK.ParameterCompiler(directory).compile(original)
        directory = self.source_copy(self.directory / 'entity-xml')
        (directory / 'AudioParamOptions.xml').write_text('<!DOCTYPE AudioParamOptions [<!ENTITY data "3.0">]><AudioParamOptions/>')
        with self.assertRaises(ValueError):
            PACK.ParameterCompiler(directory)

    def test_parameter_sections_guards_zero_padding_and_real_nonzero_coefficients(self):
        blob, identity = self.compiler.compile(PACK.Request('Normal', 3))
        for offset, tag in ((3072, 11), (3216, 12), (6152, 13), (6302, 10)):
            self.assertEqual(struct.unpack_from('<4H', blob, offset), (1, tag, 0x1010, 0))
        for offset, marker in ((3208, 0x0b0b), (6144, 0x0c0c), (6294, 0x0d0d), (48800, 0x0a0a)):
            self.assertEqual(struct.unpack_from('<H', blob, offset)[0], marker)
        self.assertEqual(blob[:3072], bytes(3072))
        self.assertEqual(blob[14958:19456], bytes(4498))
        self.assertEqual(blob[32416:35840], bytes(3424))
        self.assertGreater(sum(value != 0 for value in blob), 1000)
        self.assertEqual(len(identity['source']), 11)

    def test_cli_is_local_only_and_existing_output_cannot_be_overwritten(self):
        output = self.directory / 'cli-profile'
        command = [sys.executable, str(ROOT / 'scripts/pecm30-speech-params.py'), '--profile', 'Normal',
                   '--volume', '3', '--output', str(output)]
        result = subprocess.run(command, check=True, capture_output=True, text=True)
        self.assertFalse(json.loads(result.stdout)['hardware_access'])
        blob = (output / 'speech-params.bin').read_bytes()
        identity = json.loads((output / 'speech-params.json').read_text())
        self.assertEqual(len(blob), 49152)
        self.assertEqual(hashlib.sha256(blob).hexdigest(), identity['sha256'])
        self.assertNotEqual(subprocess.run(command, check=False, capture_output=True).returncode, 0)
        self.assertEqual((output / 'speech-params.bin').read_bytes(), blob)

    def test_native_android_packed_relocations_use_real_data_addresses_and_reject_truncation(self):
        reference = REFERENCE.ParserReference()
        self.assertEqual(reference.get64(0xa2a8), 0xb5b0)
        self.assertEqual(reference.get64(0xa290), 0xb580)
        for data in (b'BAD', b'APS2', b'APS2\x01\x00\x02\x00'):
            with self.assertRaises(AssertionError):
                list(REFERENCE.ParserReference.packed_relocations(data))

    def test_complete_local_pool_has_exact_inventory_private_permissions_and_no_partial_source_acceptance(self):
        output = self.directory / 'complete-pool'
        result = PACK.build_pool(output)
        package = json.loads((output / 'package.json').read_text())
        self.assertEqual(result['profiles'], 28)
        self.assertEqual(len(package['files']), 56)
        self.assertEqual({(entry['profile'], entry['volume']) for entry in package['profiles']},
                         {(profile, volume) for profile in PACK.PROFILES for volume in range(7)})
        self.assertEqual((output.stat().st_mode & 0o777), 0o700)
        for name, digest in package['files'].items():
            path = output / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(package['hardware_access'] or package['deployed'] or package['modem_acceptance_proven'])
        with self.assertRaises(FileExistsError):
            PACK.build_pool(output)
        incomplete = self.source_copy(self.directory / 'incomplete-pool-source')
        (incomplete / 'SpeechDMNR_AudioParam.xml').unlink()
        failed_output = self.directory / 'rejected-pool'
        with self.assertRaises(FileNotFoundError):
            PACK.build_pool(failed_output, incomplete)
        self.assertFalse(failed_output.exists())

    def test_real_generated_blob_copies_through_the_actual_usip_core_without_touching_private_regions(self):
        usip = load('speech_parameter_usip_copy_test', 'scripts/test-pecm30-speech-usip.py')
        library_path = self.directory / 'generated-parameter-usip.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-usip-runtime.c'),
                        '-o', str(library_path)], check=True)
        library = ctypes.CDLL(str(library_path))
        library.usip_test_format.argtypes = [ctypes.POINTER(usip.Memory), ctypes.POINTER(usip.REFERENCE.Result)]
        library.usip_test_params.argtypes = [ctypes.POINTER(usip.Memory), ctypes.c_void_p, ctypes.c_uint32,
                                           ctypes.c_uint32, ctypes.POINTER(usip.REFERENCE.Result)]
        for profile in PACK.PROFILES:
            blob, identity = self.compiler.compile(PACK.Request(profile, 3))
            backing = (ctypes.c_uint8 * usip.USIP_SIZE).from_buffer_copy(bytes([0x5a]) * usip.USIP_SIZE)
            memory = usip.Memory(memory=ctypes.cast(backing, ctypes.POINTER(ctypes.c_uint8)))
            result = usip.REFERENCE.Result()
            self.assertEqual(library.usip_test_format(ctypes.byref(memory), ctypes.byref(result)), 0)
            self.assertEqual(library.usip_test_params(ctypes.byref(memory), ctypes.create_string_buffer(blob),
                             len(blob), 147456, ctypes.byref(result)), 0)
            self.assertEqual(bytes(backing)[16384:16384 + 49152], blob)
            self.assertEqual(bytes(backing)[:3072], bytes([0x5a]) * 3072)
            self.assertEqual(bytes(backing)[3112:16384], bytes([0x5a]) * (16384 - 3112))
            self.assertEqual((result.write_index, result.next_index), (0, 49152))
            self.assertFalse(result.published or result.uncertain)


if __name__ == '__main__':
    unittest.main()
