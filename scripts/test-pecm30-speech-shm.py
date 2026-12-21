#!/usr/bin/env python3
"""Compare bounded speech SHM operations with the real handset HAL in Unicorn, without mapping device memory."""

import ctypes
import errno
import importlib.util
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_PC


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_shm_hal_reference', ROOT / 'scripts/test-pecm30-speech-protocol.py')
REFERENCE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(REFERENCE)
SHM_SIZE = 53248
SHM_ADDRESS = 0x700000
PARAM_ADDRESS = 0x720000
OBJECT_ADDRESS = REFERENCE.SCRATCH + 0x8000


class Memory(ctypes.Structure):
    _fields_ = [('memory', ctypes.POINTER(ctypes.c_uint8)), ('operations', ctypes.c_uint32),
                ('writes', ctypes.c_uint32), ('reads', ctypes.c_uint32), ('barriers', ctypes.c_uint32),
                ('fail_at', ctypes.c_uint32), ('fail_after_write', ctypes.c_bool), ('reader_race', ctypes.c_bool)]


class Result(ctypes.Structure):
    _fields_ = [('write_index', ctypes.c_uint32), ('next_index', ctypes.c_uint32),
                ('touched', ctypes.c_bool), ('published', ctypes.c_bool), ('uncertain', ctypes.c_bool)]


class Header(ctypes.Structure):
    _fields_ = [('ap_flags', ctypes.c_uint32), ('md_flags', ctypes.c_uint32),
                ('param_read', ctypes.c_uint32), ('param_write', ctypes.c_uint32)]


class SharedMemoryHal(REFERENCE.HandsetHal):
    def __init__(self):
        super().__init__()
        self.uc.mem_map(SHM_ADDRESS, 0x10000)
        self.uc.mem_map(PARAM_ADDRESS, 0x10000)
        for address in (0x2aea60, 0x2aea70, 0x2aeae0, 0x2b0c60, 0x16719c):
            self.uc.hook_add(UC_HOOK_CODE, self.ignore_io, begin=address, end=address)
        self.redirects = {0x2b19b0: 0x1b3d9c, 0x2b19e0: 0x1b3d7c,
                          0x2b19c0: 0x17a1f8, 0x2b19d0: 0x179500}
        for address in self.redirects:
            self.uc.hook_add(UC_HOOK_CODE, self.redirect, begin=address, end=address)

    def redirect(self, emulator, address, size, user_data):
        emulator.reg_write(UC_ARM64_REG_PC, self.redirects[address])

    def call(self, address, arguments):
        for index in range(8):
            self.uc.reg_write(UC_ARM64_REG_X0 + index, arguments[index] if index < len(arguments) else 0)
        self.uc.reg_write(UC_ARM64_REG_SP, 0x630000 - 16)
        self.uc.reg_write(UC_ARM64_REG_LR, REFERENCE.RETURN)
        self.uc.emu_start(address, REFERENCE.RETURN, count=2000000)
        if self.uc.reg_read(UC_ARM64_REG_PC) != REFERENCE.RETURN:
            raise AssertionError('speech SHM HAL did not return within the instruction limit')
        return self.uc.reg_read(UC_ARM64_REG_X0)

    def prepare(self, contents):
        self.uc.mem_write(OBJECT_ADDRESS, bytes(256))
        self.uc.mem_write(OBJECT_ADDRESS + 32, struct.pack('<Q', SHM_ADDRESS))
        self.uc.mem_write(OBJECT_ADDRESS + 40, struct.pack('<I', SHM_SIZE))
        self.uc.mem_write(OBJECT_ADDRESS + 48, struct.pack('<Q', SHM_ADDRESS))
        self.uc.mem_write(SHM_ADDRESS, contents)

    def format_memory(self, contents):
        self.prepare(contents)
        if self.call(0x1789b4, [OBJECT_ADDRESS]):
            raise AssertionError('native formatter failed')
        return bytes(self.uc.mem_read(SHM_ADDRESS, SHM_SIZE))

    def parameters(self, contents, data):
        self.prepare(contents)
        self.uc.mem_write(PARAM_ADDRESS, data)
        self.uc.mem_write(REFERENCE.SCRATCH + 0x5000, bytes(4))
        result = self.call(0x179118, [OBJECT_ADDRESS, PARAM_ADDRESS, len(data), REFERENCE.SCRATCH + 0x5000])
        index = struct.unpack('<I', bytes(self.uc.mem_read(REFERENCE.SCRATCH + 0x5000, 4)))[0]
        return result & 0xffffffff, index, bytes(self.uc.mem_read(SHM_ADDRESS, SHM_SIZE))


class SpeechShmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-shm-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        library = cls.directory / 'shm.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-shm-runtime.c'),
                        '-o', str(library)], check=True)
        cls.library = ctypes.CDLL(str(library))
        cls.library.speech_test_format.argtypes = [ctypes.POINTER(Memory), ctypes.POINTER(Result)]
        cls.library.speech_test_validate.argtypes = [ctypes.POINTER(Memory), ctypes.POINTER(Header)]
        cls.library.speech_test_params.argtypes = [ctypes.POINTER(Memory), ctypes.c_void_p, ctypes.c_uint32,
                                                  ctypes.c_uint32, ctypes.POINTER(Result)]
        cls.hal = SharedMemoryHal()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def memory(contents):
        backing = (ctypes.c_uint8 * SHM_SIZE).from_buffer_copy(contents)
        return backing, Memory(memory=ctypes.cast(backing, ctypes.POINTER(ctypes.c_uint8)))

    def formatted(self, fill=0x5a):
        backing, memory = self.memory(bytes([fill]) * SHM_SIZE)
        outcome = Result()
        self.assertEqual(self.library.speech_test_format(ctypes.byref(memory), ctypes.byref(outcome)), 0)
        self.assertTrue(outcome.published)
        self.assertFalse(outcome.uncertain)
        return bytes(backing)

    def test_entire_52_kib_format_matches_actual_hal_including_reserved_bytes(self):
        for fill in (0, 0x5a, 0xff):
            original = bytes([fill]) * SHM_SIZE
            expected = self.hal.format_memory(original)
            actual = self.formatted(fill)
            self.assertEqual(actual, expected)
            self.assertEqual(actual[120:122], bytes([fill, fill]))
            self.assertEqual(struct.unpack_from('<I', actual, 32)[0], 1)
            self.assertEqual(struct.unpack_from('<I', actual, 124)[0], 124)

    def test_parameter_ring_copy_wrap_and_maximum_match_actual_hal(self):
        generator = random.Random(6853)
        baseline = self.formatted()
        positions = [(0, 0, 1), (0, 0, 12272), (12200, 12200, 128), (1, 12000, 272), (8192, 4096, 1024)]
        for _ in range(40):
            read, write = generator.randrange(12288), generator.randrange(12288)
            available = 12288 - ((write - read) % 12288) - 16
            if available > 0:
                positions.append((read, write, generator.randrange(1, min(available, 2048) + 1)))
        for read, write, length in positions:
            contents = bytearray(baseline)
            struct.pack_into('<II', contents, 48, read, write)
            data = generator.randbytes(length)
            original_status, original_index, expected = self.hal.parameters(bytes(contents), data)
            self.assertEqual(original_status, 0)
            backing, memory = self.memory(contents)
            outcome = Result()
            self.assertEqual(self.library.speech_test_params(ctypes.byref(memory), ctypes.create_string_buffer(data),
                             len(data), write, ctypes.byref(outcome)), 0)
            self.assertEqual(bytes(backing), expected)
            self.assertEqual(outcome.write_index, original_index)
            self.assertEqual(outcome.next_index, (write + length) % 12288)
            self.assertTrue(outcome.published)
            self.assertFalse(outcome.uncertain)

    def test_busy_stale_invalid_or_uninitialized_memory_never_autoformats(self):
        baseline = self.formatted()
        for offset, value, expected_error in ((32, 0, errno.ENODATA), (32, 3, errno.EBUSY),
                                              (36, 2, errno.EBUSY), (48, 12288, errno.EBADMSG),
                                              (52, 12288, errno.EBADMSG), (124, 0, errno.EBADMSG)):
            contents = bytearray(baseline)
            struct.pack_into('<I', contents, offset, value)
            backing, memory = self.memory(contents)
            outcome = Result()
            self.assertEqual(self.library.speech_test_params(ctypes.byref(memory), ctypes.create_string_buffer(b'hello'),
                             5, 0, ctypes.byref(outcome)), -expected_error)
            self.assertEqual(bytes(backing), contents)
            self.assertFalse(outcome.touched)
            self.assertEqual(memory.writes, 0)
        backing, memory = self.memory(baseline)
        outcome = Result()
        self.assertEqual(self.library.speech_test_params(ctypes.byref(memory), ctypes.create_string_buffer(b'a'),
                         1, 1, ctypes.byref(outcome)), -errno.ESTALE)
        self.assertEqual(bytes(backing), baseline)

    def test_zero_and_oversized_parameters_or_guards_are_rejected_before_mutation(self):
        baseline = self.formatted()
        for length in (0, 12273, 0xffffffff):
            backing, memory = self.memory(baseline)
            outcome = Result()
            self.assertEqual(self.library.speech_test_params(ctypes.byref(memory), ctypes.create_string_buffer(b'a'),
                             length, 0, ctypes.byref(outcome)), -errno.EMSGSIZE)
            self.assertFalse(outcome.touched)
            self.assertEqual(bytes(backing), baseline)
        for offset in (0, 31, 53216, 53247):
            changed = bytearray(baseline)
            changed[offset] ^= 1
            backing, memory = self.memory(changed)
            header = Header.from_buffer_copy(b'\x96' * 16)
            self.assertEqual(self.library.speech_test_validate(ctypes.byref(memory), ctypes.byref(header)), -errno.EBADMSG)
            self.assertEqual(bytes(header), b'\x96' * 16)
            self.assertEqual(memory.writes, 0)
            self.assertEqual(bytes(backing), changed)

    def test_actual_c_failure_matrices_and_all_regions_under_sanitizers(self):
        binary = self.directory / 'runtime'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-DSPEECH_SHM_TEST_MAIN',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-shm-runtime.c'),
                        '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=60)
        print(result.stdout, end='')

    def test_stock_nclr_audio_extent_matches_real_runtime_feature_without_overlap(self):
        stock = (ROOT / 'artifacts/pecm30-ims-speech-init-20261211/stock-ccci_modem.c').read_text()
        self.assertRegex(stock, r'SMEM_USER_RAW_AUDIO,\s*112\*1024,\s*52\*1024,\s*SMF_NCLR_FIRST')
        source = (ROOT / 'out/pecm30-md-owner-atf-20261210/module/pecm30-md-loader.c').read_text()
        self.assertIn('data[0] = MD_MD_VIEW_BASE + 0xc9000;', source)
        self.assertIn('data[1] = 0xd000;', source)
        self.assertEqual(0x8e0ad000 + 112 * 1024, 0x8e0c9000)
        self.assertEqual(112 * 1024 + SHM_SIZE, 164 * 1024)


if __name__ == '__main__':
    unittest.main()
