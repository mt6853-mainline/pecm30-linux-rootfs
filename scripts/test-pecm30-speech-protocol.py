#!/usr/bin/env python3
"""Compare the speech codec with actual handset HAL AArch64 code under Unicorn, without hardware access."""

import ctypes
import errno
import hashlib
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_TPIDR_EL0


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT / 'artifacts/pecm30-ims-speech-20261210/vendor/audio.primary.mt6853.so'
HAL_SHA = 'f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95'
SCRATCH = 0x600000
RETURN = 0x650000
MD_ALIVE = ROOT / 'artifacts/pecm30-ims-speech-protocol-20261211/md-alive-capture.bin'


class Message(ctypes.Structure):
    _fields_ = [('buffer_type', ctypes.c_int), ('message_id', ctypes.c_uint16),
                ('param16', ctypes.c_uint16), ('param32', ctypes.c_uint32),
                ('payload_type', ctypes.c_uint16), ('payload_size', ctypes.c_uint16),
                ('payload', ctypes.POINTER(ctypes.c_uint8)), ('payload_index', ctypes.c_uint16),
                ('payload_total_index', ctypes.c_uint16),
                ('sequence', ctypes.c_uint16)]


class ModemVersion(ctypes.Structure):
    _fields_ = [('header_version', ctypes.c_uint16), ('modem_version', ctypes.c_uint16), ('opaque', ctypes.c_uint8 * 28)]


class HandsetHal:
    def __init__(self):
        if hashlib.sha256(HAL.read_bytes()).hexdigest() != HAL_SHA:
            raise ValueError('handset audio HAL hash changed')
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        with HAL.open('rb') as stream:
            executable = ELFFile(stream)
            segments = [segment for segment in executable.iter_segments() if segment['p_type'] == 'PT_LOAD']
            limit = max(segment['p_vaddr'] + segment['p_memsz'] for segment in segments)
            self.uc.mem_map(0, (limit + 4095) & ~4095)
            for segment in segments:
                self.uc.mem_write(segment['p_vaddr'], segment.data())
        self.uc.mem_map(SCRATCH, 0x10000)
        self.uc.mem_map(0x620000, 0x10000)
        self.uc.mem_map(0x640000, 0x1000)
        self.uc.mem_map(RETURN, 0x1000)
        self.uc.reg_write(UC_ARM64_REG_TPIDR_EL0, 0x640000)
        self.uc.hook_add(UC_HOOK_CODE, self.memcpy, begin=0x2afab0, end=0x2afab0)
        for address in (0x2aeaa0, 0x2b1500):
            self.uc.hook_add(UC_HOOK_CODE, self.ignore_io, begin=address, end=address)
        self.uc.hook_add(UC_HOOK_CODE, self.capture_mailbox, begin=RETURN + 0x100, end=RETURN + 0x100)
        self.mailboxes = []

    def ignore_io(self, emulator, address, size, user_data):
        emulator.reg_write(UC_ARM64_REG_X0, 0)
        emulator.reg_write(UC_ARM64_REG_PC, emulator.reg_read(UC_ARM64_REG_LR))

    def capture_mailbox(self, emulator, address, size, user_data):
        self.mailboxes.append(tuple(emulator.reg_read(UC_ARM64_REG_X0 + index) for index in (2, 3, 4)))
        self.ignore_io(emulator, address, size, user_data)

    def memcpy(self, emulator, address, size, user_data):
        destination, origin, length = [emulator.reg_read(UC_ARM64_REG_X0 + index) for index in range(3)]
        emulator.mem_write(destination, bytes(emulator.mem_read(origin, length)))
        emulator.reg_write(UC_ARM64_REG_PC, emulator.reg_read(UC_ARM64_REG_LR))

    def call(self, address, arguments):
        for index in range(8):
            self.uc.reg_write(UC_ARM64_REG_X0 + index, arguments[index] if index < len(arguments) else 0)
        self.uc.reg_write(UC_ARM64_REG_SP, 0x630000 - 16)
        self.uc.reg_write(UC_ARM64_REG_LR, RETURN)
        self.uc.emu_start(address, RETURN, count=200000)
        if self.uc.reg_read(UC_ARM64_REG_PC) != RETURN:
            raise AssertionError('HAL did not return within the instruction limit')
        return self.uc.reg_read(UC_ARM64_REG_X0)

    def encode(self, message_id, *, param16=0, param32=0, payload_type=0, payload=None):
        self.uc.mem_write(SCRATCH, bytes(0x10000))
        if payload is None:
            result = self.call(0x16680c, [0, SCRATCH, message_id, param16, param32])
        else:
            self.uc.mem_write(SCRATCH + 0x6000, payload or b'\0')
            result = self.call(0x166838, [0, SCRATCH, message_id, payload_type, SCRATCH + 0x6000, len(payload)])
        if result or self.call(0x1774ac, [0, SCRATCH, SCRATCH + 0x1000]):
            raise AssertionError('handset HAL rejected a valid codec test vector')
        length = struct.unpack('<H', bytes(self.uc.mem_read(SCRATCH + 0x1000 + 3458, 2)))[0]
        return bytes(self.uc.mem_read(SCRATCH + 0x1000, length))

    def decode(self, packet):
        self.uc.mem_write(SCRATCH, bytes(0x10000))
        self.uc.mem_write(SCRATCH, packet)
        self.uc.mem_write(SCRATCH + 3456, struct.pack('<BBH', 0 if packet[:4] == b'\xff' * 4 else 2, 0, len(packet)))
        if self.call(0x177630, [0, SCRATCH, SCRATCH + 0x2000]):
            raise AssertionError('handset HAL rejected a valid receive vector')
        return bytes(self.uc.mem_read(SCRATCH + 0x2000, 32))

    def process_alive(self, packet):
        message = self.decode(packet)
        self.uc.mem_write(SCRATCH + 0x4000, message)
        self.uc.mem_write(SCRATCH + 0x8000, bytes(4096))
        self.uc.mem_write(SCRATCH + 0x9000, bytes(4096))
        self.uc.mem_write(SCRATCH + 0x8000, struct.pack('<Q', SCRATCH + 0x9000))
        self.uc.mem_write(SCRATCH + 0x9000 + 872, struct.pack('<Q', RETURN + 0x100))
        self.mailboxes.clear()
        self.call(0x168be4, [SCRATCH + 0x8000, SCRATCH + 0x4000])
        return bytes(self.uc.mem_read(SCRATCH + 0x8000 + 824, 32)), list(self.mailboxes)


class SpeechProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-protocol-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.library_path = cls.directory / 'codec.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-fPIC', '-shared',
                        str(ROOT / 'scripts/pecm30-speech-protocol.c'), '-o', str(cls.library_path)], check=True)
        cls.codec = ctypes.CDLL(str(cls.library_path))
        cls.codec.pecm30_speech_encode_ap_user.argtypes = [ctypes.POINTER(Message), ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        cls.codec.pecm30_speech_decode_md.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(Message)]
        cls.codec.pecm30_speech_parse_md_alive.argtypes = [ctypes.POINTER(Message), ctypes.POINTER(ModemVersion)]
        cls.codec.pecm30_speech_ack_ids_match.argtypes = [ctypes.c_uint16, ctypes.c_uint16]
        cls.codec.pecm30_speech_ack_ids_match.restype = ctypes.c_bool
        cls.hal = HandsetHal()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def encode(self, message_id, *, param16=0, param32=0, payload_type=0, payload=None):
        output = ctypes.create_string_buffer(3456)
        output_size = ctypes.c_size_t()
        data = ctypes.create_string_buffer(payload or b'\0') if payload is not None else None
        message = Message(buffer_type=int(payload is not None), message_id=message_id, param16=param16,
                          param32=param32, payload_type=payload_type, payload_size=len(payload or b''),
                          payload=ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)) if data is not None else None)
        self.assertEqual(self.codec.pecm30_speech_encode_ap_user(ctypes.byref(message), output, len(output), ctypes.byref(output_size)), 0)
        return output.raw[:output_size.value]

    def decode(self, packet):
        data = ctypes.create_string_buffer(packet)
        message = Message()
        self.assertEqual(self.codec.pecm30_speech_decode_md(data, len(packet), ctypes.byref(message)), 0)
        return message, data

    def test_mailbox_matches_actual_hal_for_all_application_ids_and_parameter_extremes(self):
        for message_id in range(0x2f00, 0x3000):
            for param16, param32 in ((0, 0), (65535, 0xffffffff), (0x1234, 0x89abcdef)):
                arguments = dict(param16=param16, param32=param32)
                self.assertEqual(self.encode(message_id, **arguments), self.hal.encode(message_id, **arguments))

    def test_payload_matches_actual_hal_on_empty_on_info_and_maximum_packet(self):
        generator = random.Random(6853)
        for length in (0, 1, 2, 127, 128, 129, 3433, 3434):
            for payload_type in (0, 25, 65535):
                payload = generator.randbytes(length)
                arguments = dict(payload=payload, payload_type=payload_type)
                encoded = self.encode(0x2f20, **arguments)
                self.assertEqual(encoded, self.hal.encode(0x2f20, **arguments))
                self.assertEqual(struct.unpack_from('<I', encoded, 4)[0], length + 6)
                self.assertEqual(len(encoded), length + 22)

    def test_receive_mailbox_matches_actual_hal_and_preserves_sequence(self):
        for message_id in (0xaf20, 0xaf21, 0xafe4):
            packet = struct.pack('<IHHHHI', 0xffffffff, 0x1234, message_id, 4, 0x8123, 0x89abcdef)
            message, backing = self.decode(packet)
            original = self.hal.decode(packet)
            self.assertEqual(message.buffer_type, original[0])
            self.assertEqual(message.message_id, struct.unpack_from('<H', original, 2)[0])
            self.assertEqual(message.param16, struct.unpack_from('<H', original, 4)[0])
            self.assertEqual(message.param32, struct.unpack_from('<I', original, 8)[0])
            self.assertEqual(message.sequence, 0x8123)
            self.assertFalse(message.payload)
            self.assertTrue(backing)

    def test_receive_payload_matches_actual_hal_including_two_extra_words(self):
        generator = random.Random(53)
        for length in (0, 1, 128, 3430):
            payload = generator.randbytes(length)
            packet = struct.pack('<IIHHHHHHHH', 0, length + 26, 4, 0x8000, length + 10,
                                 0xaf20, 0x1234, 25, length, 0x1357) + struct.pack('<H', 0x2468) + payload
            message, backing = self.decode(packet)
            original = self.hal.decode(packet)
            self.assertEqual(message.buffer_type, original[0])
            self.assertEqual(message.message_id, struct.unpack_from('<H', original, 2)[0])
            self.assertEqual((message.payload_type, message.payload_size), struct.unpack_from('<HH', original, 12))
            self.assertEqual((message.payload_index, message.payload_total_index), struct.unpack_from('<HH', original, 24))
            self.assertEqual(ctypes.string_at(message.payload, length), payload)
            self.assertEqual(bytes(self.hal.uc.mem_read(struct.unpack_from('<Q', original, 16)[0], length)), payload)
            self.assertTrue(backing)

    def test_nonzero_md_data0_is_not_a_payload_rejection(self):
        for data0 in (1, 0x04035cb4, 0xfffffffe):
            packet = struct.pack('<IIHHHHHHHHH', data0, 27, 4, 0x8000, 11, 0xafa0, 0x1234, 26, 1, 1, 1) + b'a'
            message, backing = self.decode(packet)
            original = self.hal.decode(packet)
            self.assertEqual(message.message_id, 0xafa0)
            self.assertEqual(message.message_id, struct.unpack_from('<H', original, 2)[0])
            self.assertEqual(ctypes.string_at(message.payload, 1), b'a')
            self.assertTrue(backing)

    def test_actual_boot_capture_is_md_alive_and_original_handler_sends_2fa0_not_echo(self):
        packet = MD_ALIVE.read_bytes()
        self.assertEqual(hashlib.sha256(packet).hexdigest(), 'a6162523cb67e3b796dab7b91cc18edd6c0c90dc5cb7d17f3799266a072726c4')
        message, backing = self.decode(packet)
        version = ModemVersion()
        self.assertEqual(self.codec.pecm30_speech_parse_md_alive(ctypes.byref(message), ctypes.byref(version)), 0)
        self.assertEqual((version.header_version, version.modem_version), (0xaa55, 0x3000))
        original_version, mailboxes = self.hal.process_alive(packet)
        self.assertEqual(bytes(version), original_version)
        self.assertEqual(mailboxes, [(0x2fa0, 0, 0)])
        self.assertEqual(self.encode(0x2fa0), self.hal.encode(0x2fa0))
        self.assertEqual(len(self.encode(0x2fa0)), 16)
        self.assertTrue(backing)

    def test_alive_parser_rejects_wrong_id_type_length_or_fragment_without_output(self):
        packet = MD_ALIVE.read_bytes()
        for field, value in (('message_id', 0xaf20), ('buffer_type', 0), ('payload_type', 25), ('payload_size', 31)):
            message, backing = self.decode(packet)
            setattr(message, field, value)
            version = ModemVersion.from_buffer_copy(b'\xa1' * 32)
            self.assertEqual(self.codec.pecm30_speech_parse_md_alive(ctypes.byref(message), ctypes.byref(version)), -errno.EBADMSG)
            self.assertEqual(bytes(version), b'\xa1' * 32)
            self.assertTrue(backing)
        message, backing = self.decode(packet)
        message.payload_index = 0
        version = ModemVersion()
        self.assertEqual(self.codec.pecm30_speech_parse_md_alive(ctypes.byref(message), ctypes.byref(version)), -errno.EBADMSG)
        self.assertTrue(backing)

    def test_ack_id_pairing_matches_actual_hal_but_does_not_claim_command_success(self):
        for request in (0x2f00, 0x2f20, 0x2f21, 0x2fff, 0x1f20, 0xaf20):
            for response in (0xaf00, 0xaf20, 0xaf21, 0xafff, 0x2f20):
                self.hal.uc.mem_write(SCRATCH, struct.pack('<HH', 0, request))
                self.hal.uc.mem_write(SCRATCH + 32, struct.pack('<HH', 0, response))
                original = self.hal.call(0x1b5228, [SCRATCH, SCRATCH + 32])
                self.assertEqual(self.codec.pecm30_speech_ack_ids_match(request, response), bool(original))
        for message_id in (0x2f20, 0x2f21):
            self.assertEqual(self.hal.call(0x1b4d0c, [message_id]), 1)
            self.assertEqual(self.hal.call(0x1b4d0c, [message_id | 0x8000]), 129)

    def test_wrong_channel_direction_lengths_sync_and_truncation_are_rejected_without_output(self):
        valid = struct.pack('<IIHHHHHHHHH', 0, 27, 4, 0x8000, 11, 0xaf20, 0x1234, 25, 1, 7, 8) + b'a'
        cases = [valid[:length] for length in range(len(valid))] + [valid + b'\0', valid + bytes(3456)]
        for offset, value in ((4, 26), (8, 5), (15, 0x2f), (16, 0xa2), (20, 2)):
            broken = bytearray(valid)
            broken[offset] = value
            cases.append(bytes(broken))
        for packet in cases:
            original = b'\x91' * ctypes.sizeof(Message)
            message = Message.from_buffer_copy(original)
            self.assertEqual(self.codec.pecm30_speech_decode_md(ctypes.create_string_buffer(packet), len(packet), ctypes.byref(message)), -errno.EBADMSG)
            self.assertEqual(bytes(message), original)

    def test_real_codec_under_address_undefined_sanitizers(self):
        binary = self.directory / 'runtime'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all', '-fno-pie', '-no-pie', '-I', str(ROOT / 'scripts'),
                        str(ROOT / 'scripts/pecm30-speech-protocol.c'),
                        str(ROOT / 'scripts/tests/pecm30-speech-protocol-runtime.c'), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=60)
        print(result.stdout, end='')

    def test_arm64_werror_object_build(self):
        subprocess.run(['aarch64-linux-gnu-gcc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-c',
                        str(ROOT / 'scripts/pecm30-speech-protocol.c'), '-o', str(self.directory / 'codec-aarch64.o')], check=True)


if __name__ == '__main__':
    unittest.main()
