#!/usr/bin/env python3
"""Compare Gen95 USIP memory and parameter placement with the handset HAL without device access."""

import ctypes
import errno
import hashlib
import importlib.util
from pathlib import Path
import random
import re
import struct
import subprocess
import tempfile
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_PC, UC_ARM64_REG_LR


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_usip_reference', ROOT / 'scripts/test-pecm30-speech-shm.py')
REFERENCE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(REFERENCE)
USIP_SIZE = 196608
PARAM_OFFSET = 16384
PARAM_SIZE = 180192
BLOB_SIZE = 49152
USIP_ADDRESS = 0x800000
PARAM_ADDRESS = 0x840000
REGION_ADDRESS = REFERENCE.REFERENCE.SCRATCH + 0x9000


class Memory(ctypes.Structure):
    _fields_ = [('memory', ctypes.POINTER(ctypes.c_uint8)), ('operations', ctypes.c_uint32),
                ('writes', ctypes.c_uint32), ('reads', ctypes.c_uint32), ('barriers', ctypes.c_uint32),
                ('fail_at', ctypes.c_uint32), ('fail_after_write', ctypes.c_bool)]


class UsipHal(REFERENCE.SharedMemoryHal):
    def __init__(self):
        super().__init__()
        self.properties = {}
        self.routes = []
        self.uc.mem_map(USIP_ADDRESS, USIP_SIZE)
        self.uc.mem_map(PARAM_ADDRESS, 0x10000)
        self.redirects.update({0x2b1aa0: 0x17cf00, 0x2b1ab0: 0x17d2c4})
        for address in (0x2b1aa0, 0x2b1ab0):
            self.uc.hook_add(UC_HOOK_CODE, self.redirect, begin=address, end=address)
        capture = REFERENCE.REFERENCE.RETURN + 0x200
        self.uc.hook_add(UC_HOOK_CODE, self.capture_route, begin=capture, end=capture)

    def ignore_io(self, emulator, address, size, user_data):
        result = 0
        if address in (0x2b0c60, 0x2b1500):
            pointer = emulator.reg_read(UC_ARM64_REG_X0)
            name = bytes(emulator.mem_read(pointer, 128)).split(b'\0', 1)[0].decode('ascii')
            if address == 0x2b1500:
                self.properties[name] = emulator.reg_read(UC_ARM64_REG_X0 + 1) & 0xffffffff
            else:
                result = self.properties.get(name, 0)
        emulator.reg_write(UC_ARM64_REG_X0, result)
        emulator.reg_write(UC_ARM64_REG_PC, emulator.reg_read(UC_ARM64_REG_LR))

    def capture_route(self, emulator, address, size, user_data):
        self.routes.append(tuple(emulator.reg_read(UC_ARM64_REG_X0 + index) for index in range(4)))
        emulator.reg_write(UC_ARM64_REG_X0, 0)
        emulator.reg_write(UC_ARM64_REG_PC, emulator.reg_read(UC_ARM64_REG_LR))

    def prepare_usip(self, contents, cursor=0):
        self.properties.clear()
        self.uc.mem_write(REFERENCE.OBJECT_ADDRESS, bytes(256))
        self.uc.mem_write(REFERENCE.OBJECT_ADDRESS + 32, struct.pack('<Q', USIP_ADDRESS))
        self.uc.mem_write(REFERENCE.OBJECT_ADDRESS + 40, struct.pack('<I', USIP_SIZE))
        self.uc.mem_write(REFERENCE.OBJECT_ADDRESS + 48, struct.pack('<Q', USIP_ADDRESS))
        self.uc.mem_write(REFERENCE.OBJECT_ADDRESS + 72, struct.pack('<Q', REGION_ADDRESS))
        self.uc.mem_write(REGION_ADDRESS, struct.pack('<IIII', PARAM_OFFSET, PARAM_SIZE, 0, cursor))
        self.uc.mem_write(USIP_ADDRESS, contents)

    def format_usip(self, contents):
        self.prepare_usip(contents)
        if self.call(0x17c630, [REFERENCE.OBJECT_ADDRESS]):
            raise AssertionError('native USIP formatter failed')
        return bytes(self.uc.mem_read(USIP_ADDRESS, USIP_SIZE))

    def parameters_usip(self, contents, data, cursor):
        self.prepare_usip(contents, cursor)
        self.uc.mem_write(PARAM_ADDRESS, data)
        output = REFERENCE.REFERENCE.SCRATCH + 0x5000
        self.uc.mem_write(output, bytes(4))
        status = self.call(0x17cb38, [REFERENCE.OBJECT_ADDRESS, PARAM_ADDRESS, len(data), output])
        index = struct.unpack('<I', bytes(self.uc.mem_read(output, 4)))[0]
        next_index = struct.unpack('<I', bytes(self.uc.mem_read(REGION_ADDRESS + 12, 4)))[0]
        if self.properties['vendor.audiohal.speech.shm_widx'] != next_index:
            raise AssertionError('native USIP cursor and mixer receipt disagree')
        return status & 0xffffffff, index, next_index, bytes(self.uc.mem_read(USIP_ADDRESS, USIP_SIZE))


class SpeechUsipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-usip-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        library = cls.directory / 'usip.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-usip-runtime.c'),
                        '-o', str(library)], check=True)
        cls.library = ctypes.CDLL(str(library))
        cls.library.usip_test_format.argtypes = [ctypes.POINTER(Memory), ctypes.POINTER(REFERENCE.Result)]
        cls.library.usip_test_validate.argtypes = [ctypes.POINTER(Memory)]
        cls.library.usip_test_params.argtypes = [ctypes.POINTER(Memory), ctypes.c_void_p, ctypes.c_uint32,
                                                ctypes.c_uint32, ctypes.POINTER(REFERENCE.Result)]
        cls.hal = UsipHal()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def memory(contents):
        backing = (ctypes.c_uint8 * USIP_SIZE).from_buffer_copy(contents)
        return backing, Memory(memory=ctypes.cast(backing, ctypes.POINTER(ctypes.c_uint8)))

    def formatted(self, fill=0x5a):
        backing, memory = self.memory(bytes([fill]) * USIP_SIZE)
        result = REFERENCE.Result()
        self.assertEqual(self.library.usip_test_format(ctypes.byref(memory), ctypes.byref(result)), 0)
        self.assertTrue(result.touched)
        self.assertFalse(result.published or result.uncertain)
        return bytes(backing)

    def test_complete_192_kib_format_matches_actual_hal_and_preserves_private_and_parameter_data(self):
        for fill in (0, 0x5a, 0xff):
            original = bytes([fill]) * USIP_SIZE
            actual = self.formatted(fill)
            self.assertEqual(actual, self.hal.format_usip(original))
            self.assertEqual(actual[:3072], original[:3072])
            self.assertEqual(actual[3112:-32], original[3112:-32])
            self.assertEqual(struct.unpack_from('<II', actual, 3104), (3112, PARAM_OFFSET))

    def test_full_48_kib_parameter_placement_and_pre_wrap_match_actual_hal(self):
        generator = random.Random(6295)
        baseline = self.formatted()
        cursors = [0, BLOB_SIZE, BLOB_SIZE * 2, BLOB_SIZE * 3, 131024, 131041, PARAM_SIZE - 1]
        cursors += [generator.randrange(131025) for _ in range(30)]
        for cursor in cursors:
            data = generator.randbytes(BLOB_SIZE)
            status, old_index, next_index, expected = self.hal.parameters_usip(baseline, data, cursor)
            self.assertEqual(status, 0)
            backing, memory = self.memory(baseline)
            result = REFERENCE.Result()
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), ctypes.create_string_buffer(data),
                             len(data), cursor, ctypes.byref(result)), 0)
            self.assertEqual(bytes(backing), expected)
            self.assertEqual((result.write_index, result.next_index), (old_index, next_index))
            self.assertTrue(result.touched)
            self.assertFalse(result.published or result.uncertain)

    def test_old_12_kib_ring_cannot_be_substituted_and_unsafe_lengths_or_indices_never_write(self):
        baseline = self.formatted()
        data = ctypes.create_string_buffer(bytes(BLOB_SIZE))
        for length in (0, 1, 12272, 49151, 49153, 0xffffffff):
            backing, memory = self.memory(baseline)
            result = REFERENCE.Result()
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), data, length, 0,
                             ctypes.byref(result)), -errno.EMSGSIZE)
            self.assertEqual(bytes(backing), baseline)
            self.assertFalse(result.touched)
        for cursor in range(131025, 131041):
            backing, memory = self.memory(baseline)
            result = REFERENCE.Result()
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), data, BLOB_SIZE, cursor,
                             ctypes.byref(result)), -errno.EAGAIN)
            self.assertEqual(bytes(backing), baseline)
            self.assertEqual(memory.writes, 0)
        for cursor in (PARAM_SIZE, 0xffffffff):
            backing, memory = self.memory(baseline)
            result = REFERENCE.Result()
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), data, BLOB_SIZE, cursor,
                             ctypes.byref(result)), -errno.ERANGE)
            self.assertEqual(bytes(backing), baseline)

    def test_bad_guards_or_layout_do_not_auto_initialize(self):
        baseline = self.formatted()
        for offset in (3072, 3103, 3104, 3108, USIP_SIZE - 32, USIP_SIZE - 1):
            contents = bytearray(baseline)
            contents[offset] ^= 1
            backing, memory = self.memory(contents)
            result = REFERENCE.Result()
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), ctypes.create_string_buffer(bytes(BLOB_SIZE)),
                             BLOB_SIZE, 0, ctypes.byref(result)), -errno.EBADMSG)
            self.assertEqual(bytes(backing), contents)
            self.assertFalse(result.touched)

    def test_actual_gen95_wrapper_routes_to_usip_object_not_ccci_object(self):
        wrapper = REFERENCE.OBJECT_ADDRESS
        usip = wrapper + 256
        table = wrapper + 512
        output = wrapper + 768
        self.hal.uc.mem_write(wrapper, bytes(1024))
        self.hal.uc.mem_write(wrapper + 32, struct.pack('<Q', wrapper + 1024))
        self.hal.uc.mem_write(wrapper + 40, struct.pack('<Q', usip))
        self.hal.uc.mem_write(usip, struct.pack('<Q', table))
        self.hal.uc.mem_write(table + 24, struct.pack('<Q', REFERENCE.REFERENCE.RETURN + 0x200))
        self.hal.routes.clear()
        self.assertEqual(self.hal.call(0x17be68, [wrapper, PARAM_ADDRESS, BLOB_SIZE, output]), 0)
        self.assertEqual(self.hal.routes, [(usip, PARAM_ADDRESS, BLOB_SIZE, output)])

    def test_actual_c_failure_matrices_sanitizers_and_arm64_build(self):
        binary = self.directory / 'runtime'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-DSPEECH_USIP_TEST_MAIN',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-usip-runtime.c'),
                        '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], check=False, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        print(result.stdout, end='')
        subprocess.run(['aarch64-linux-gnu-gcc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-I', str(ROOT / 'scripts'), '-c', str(ROOT / 'scripts/tests/pecm30-speech-usip-runtime.c'),
                        '-o', str(self.directory / 'usip-arm64.o')], check=True)

    def test_stock_reservation_runtime_feature_and_real_parser_size_are_consistent(self):
        vendor = ROOT / 'artifacts/pecm30-ims-speech-params-20261211/vendor-lib/libspeechparser_vendor.so'
        self.assertEqual(hashlib.sha256(vendor.read_bytes()).hexdigest(),
                         '6484e99e3c68e4b7f65273b50b767a9537760ce4c5c246118c260c2ff08660c6')
        stock = (ROOT / 'artifacts/pecm30-ims-speech-params-20261211/stock-mtk-usip.c').read_text()
        self.assertIn('{{0, 0, 0x30000}, {1, 0x30000, 0x8000}, {2, 0x38000, 0x28000}', stock)
        source = (ROOT / 'out/pecm30-md-owner-atf-20261210/module/pecm30-md-loader.c').read_text()
        feature = re.search(r'case 31:\n\s+data\[0\] = ([^;]+);\n\s+data\[1\] = ([^;]+);\n\s+return 8;', source)
        self.assertIsNotNone(feature)
        self.assertEqual(feature.groups(), ('MD_CACHE_VIEW_BASE + 0x5400000', '0x60000'))
        options = (ROOT / 'artifacts/pecm30-ims-speech-params-20261211/vendor-audio/AudioParamOptions.xml').read_text()
        self.assertIn('name="SPH_PARAM_VERSION" value="3.0"', options)
        self.assertEqual(0x88000000 + 0x5400000, 0x8d400000)
        self.assertEqual(PARAM_OFFSET + PARAM_SIZE, USIP_SIZE - 32)
        self.assertGreater(BLOB_SIZE, 12288)


if __name__ == '__main__':
    unittest.main()
