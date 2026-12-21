#!/usr/bin/env python3
"""Verify OFF-index reset against original ARM64 code and the new managed speech ABI without hardware access."""

import ctypes
import errno
import importlib.util
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SHM = load('speech_call_shm_tests', 'scripts/test-pecm30-speech-shm.py')
NATIVE = load('speech_call_hal_reference', 'scripts/tests/pecm30-speech-info-reference.py')


class SpeechCallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-call-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        library = cls.directory / 'reset.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-shm-runtime.c'),
                        '-o', str(library)], check=True)
        cls.library = ctypes.CDLL(str(library))
        cls.library.speech_test_format.argtypes = [ctypes.POINTER(SHM.Memory), ctypes.POINTER(SHM.Result)]
        cls.library.speech_test_reset.argtypes = [ctypes.POINTER(SHM.Memory), ctypes.POINTER(SHM.Result)]
        cls.hal = NATIVE.InfoReference()
        cls.object = cls.hal.allocate(128)
        cls.shared = cls.hal.allocate(53248)
        cls.hal.put64(cls.object + 48, cls.shared)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def memory(contents, **changes):
        backing = (ctypes.c_uint8 * 53248).from_buffer_copy(contents)
        return backing, SHM.Memory(memory=ctypes.cast(backing, ctypes.POINTER(ctypes.c_uint8)), **changes)

    def baseline(self, seed):
        backing, memory = self.memory(random.Random(seed).randbytes(53248))
        self.assertEqual(self.library.speech_test_format(ctypes.byref(memory), ctypes.byref(SHM.Result())), 0)
        data = bytearray(backing)
        for offset, value in ((32, 0x41), (48, 128), (52, 256), (64, 16), (68, 32), (80, 40), (84, 80)):
            struct.pack_into('<I', data, offset, value)
        return bytes(data)

    def native_reset(self, original):
        self.hal.uc.mem_write(self.shared, original)
        status = self.hal.call(0x178e30, [self.object])
        return ctypes.c_int32(status & 0xffffffff).value, bytes(self.hal.uc.mem_read(self.shared, 53248))

    def test_all_52_kib_match_actual_hal_reset_and_only_six_indices_change(self):
        for seed in (0, 95, 6853):
            original = self.baseline(seed)
            backing, memory = self.memory(original)
            result = SHM.Result()
            self.assertEqual(self.library.speech_test_reset(ctypes.byref(memory), ctypes.byref(result)), 0)
            status, expected = self.native_reset(original)
            self.assertEqual(status, 0)
            self.assertEqual(bytes(backing), expected)
            modified = bytearray(original)
            for offset in (48, 52, 64, 68, 80, 84):
                modified[offset:offset + 4] = bytes(4)
            self.assertEqual(bytes(backing), bytes(modified))
            self.assertTrue(result.touched)
            self.assertFalse(result.published or result.uncertain)
            self.assertEqual(struct.unpack_from('<I', bytes(backing), 32)[0], 0x41)

    def test_md_reader_busy_matches_original_hal_without_clearing_any_index_or_ap_flags(self):
        original = bytearray(self.baseline(1))
        struct.pack_into('<I', original, 36, 3)
        backing, memory = self.memory(original)
        result = SHM.Result()
        self.assertEqual(self.library.speech_test_reset(ctypes.byref(memory), ctypes.byref(result)), -errno.EBUSY)
        status, expected = self.native_reset(bytes(original))
        self.assertEqual(status, -errno.EBUSY)
        self.assertEqual(bytes(backing), expected)
        self.assertEqual(bytes(backing), bytes(original))
        self.assertTrue(result.touched)
        self.assertFalse(result.published or result.uncertain)

    def test_reader_starting_after_ap_flag_is_set_does_not_allow_an_index_reset(self):
        original = self.baseline(2)
        backing, memory = self.memory(original, reader_race=True)
        result = SHM.Result()
        self.assertEqual(self.library.speech_test_reset(ctypes.byref(memory), ctypes.byref(result)), -errno.EBUSY)
        expected = bytearray(original)
        struct.pack_into('<I', expected, 36, 2)
        self.assertEqual(bytes(backing), bytes(expected))
        self.assertFalse(result.uncertain or result.published)

    def test_bad_layout_uninitialized_and_ap_already_busy_refuse_before_any_write(self):
        for offset, value, error in ((0, 0, errno.EBADMSG), (124, 0, errno.EBADMSG),
                                     (53216, 0, errno.EBADMSG), (32, 0, errno.ENODATA),
                                     (32, 3, errno.EBUSY), (52, 12288, errno.EBADMSG)):
            original = bytearray(self.baseline(3))
            struct.pack_into('<I', original, offset, value)
            backing, memory = self.memory(original)
            result = SHM.Result()
            self.assertEqual(self.library.speech_test_reset(ctypes.byref(memory), ctypes.byref(result)), -error)
            self.assertEqual(bytes(backing), bytes(original))
            self.assertEqual(memory.writes, 0)
            self.assertFalse(result.touched or result.published or result.uncertain)

    def test_actual_reset_io_failure_matrix_bounds_and_handshakes_under_sanitizers(self):
        binary = self.directory / 'reset-runtime'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-DSPEECH_SHM_TEST_MAIN', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-fno-pie', '-no-pie', '-I', str(ROOT / 'scripts'),
                        str(ROOT / 'scripts/tests/pecm30-speech-shm-runtime.c'), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)

    def test_new_call_status_ioctl_has_fixed_64_byte_abi_on_host_and_arm64(self):
        source = self.directory / 'call-uapi.c'
        source.write_text('''
#include <stddef.h>
#include "pecm30-speech-call-uapi.h"
_Static_assert(sizeof(struct pecm30_speech_call_request) == 64, "call status ABI size");
_Static_assert(offsetof(struct pecm30_speech_call_request, call_id) == 32, "call id alignment");
_Static_assert(offsetof(struct pecm30_speech_call_request, transaction_id) == 40, "transaction id alignment");
_Static_assert(offsetof(struct pecm30_speech_call_request, reserved) == 56, "reserved fields offset");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_CALL_INFO) == 64, "INFO ioctl size");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_CALL_CLAIM) == 64, "CLAIM ioctl size");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_CALL_CANCEL) == 64, "CANCEL ioctl size");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_CALL_RESET) == 64, "RESET ioctl size");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_CALL_RELEASE) == 64, "RELEASE ioctl size");
_Static_assert(_IOC_NR(PECM30_SPEECH_CALL_RELEASE) == 0x5b, "RELEASE ioctl number");
''')
        for compiler in ('cc', 'aarch64-linux-gnu-gcc'):
            subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'scripts'),
                            '-c', str(source), '-o', str(self.directory / (compiler + '-call-uapi.o'))], check=True)


if __name__ == '__main__':
    unittest.main()
