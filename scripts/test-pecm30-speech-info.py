#!/usr/bin/env python3
"""Check speech info packing against the real handset HAL, including actual local USIP copy results."""

import ctypes
import errno
import importlib.util
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)
    return module


PACK = load('speech_info_parameters', 'scripts/pecm30-speech-params.py')
REFERENCE = load('speech_info_reference', 'scripts/tests/pecm30-speech-info-reference.py')
PROTOCOL = load('speech_info_protocol', 'scripts/test-pecm30-speech-protocol.py')
USIP = load('speech_info_usip', 'scripts/test-pecm30-speech-usip.py')


class Config(ctypes.Structure):
    _fields_ = [('sample_rate', ctypes.c_uint32), ('output_device', ctypes.c_uint32),
                ('smartpa_delay_us', ctypes.c_uint32), ('enhancement', ctypes.c_uint16),
                ('application', ctypes.c_uint8), ('mute_info', ctypes.c_uint8),
                ('dual_smartpa', ctypes.c_uint8), ('smartpa_echo_ref', ctypes.c_uint8),
                ('loopback_flags', ctypes.c_uint8), ('loopback_delay', ctypes.c_uint8)]


class Receipt(ctypes.Structure):
    _fields_ = [('version', ctypes.c_uint32), ('epoch', ctypes.c_uint32),
                ('generation', ctypes.c_uint32), ('flags', ctypes.c_uint32),
                ('data', ctypes.c_uint64), ('length', ctypes.c_uint32),
                ('write_index', ctypes.c_uint32), ('next_index', ctypes.c_uint32),
                ('header_version', ctypes.c_uint16), ('modem_version', ctypes.c_uint16),
                ('reserved', ctypes.c_uint32 * 2)]


class SpeechInfoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler = PACK.ParameterCompiler()
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-info-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        library_path = cls.directory / 'info.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-fPIC', '-shared',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/pecm30-speech-info.c'),
                        str(ROOT / 'scripts/pecm30-speech-protocol.c'),
                        str(ROOT / 'scripts/tests/pecm30-speech-usip-runtime.c'), '-o', str(library_path)], check=True)
        cls.library = ctypes.CDLL(str(library_path))
        cls.library.pecm30_speech_info_encode.argtypes = [ctypes.POINTER(Config), ctypes.c_uint32,
            ctypes.c_uint32, ctypes.POINTER(Receipt), ctypes.c_void_p, ctypes.c_size_t,
            ctypes.c_void_p, ctypes.c_size_t]
        cls.library.pecm30_speech_encode_ap_user.argtypes = [ctypes.POINTER(PROTOCOL.Message),
            ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        cls.library.usip_test_format.argtypes = [ctypes.POINTER(USIP.Memory), ctypes.POINTER(USIP.REFERENCE.Result)]
        cls.library.usip_test_params.argtypes = [ctypes.POINTER(USIP.Memory), ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(USIP.REFERENCE.Result)]
        cls.hal = REFERENCE.InfoReference()
        cls.codec = PROTOCOL.HandsetHal()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def receipt(**changes):
        fields = dict(version=1, epoch=7, generation=19, flags=23, length=49152,
                      write_index=49152, next_index=98304, header_version=0xaa55, modem_version=0x3000)
        fields.update(changes)
        return Receipt(**fields)

    def parameters(self, profile='Normal', volume=3):
        return self.compiler.compile(PACK.Request(profile, volume))[0]

    def invoke(self, config, receipt, blob, *, capacity=128, epoch=7, generation=19):
        output = ctypes.create_string_buffer(bytes([0xa5]) * 144)
        status = self.library.pecm30_speech_info_encode(ctypes.byref(config), epoch, generation,
            ctypes.byref(receipt), ctypes.create_string_buffer(blob), len(blob), output, capacity)
        if status:
            self.assertEqual(output.raw, bytes([0xa5]) * 144 + b'\0')
        else:
            self.assertEqual(output.raw[128:], bytes([0xa5]) * 16 + b'\0')
        return status, output.raw[:128]

    def encoded(self, config, receipt, blob):
        status, encoded = self.invoke(config, receipt, blob)
        self.assertEqual(status, 0)
        return encoded

    def test_all_physical_routes_volumes_and_rates_match_actual_config_speech_info(self):
        for profile, (_, output, _) in PACK.PROFILES.items():
            for volume in range(7):
                blob = self.parameters(profile, volume)
                for rate in (8000, 16000, 32000, 48000):
                    with self.subTest(profile=profile, volume=volume, rate=rate):
                        config = Config(sample_rate=rate, output_device=output)
                        receipt = self.receipt()
                        actual = self.encoded(config, receipt, blob)
                        self.assertEqual(actual, self.hal.configure(config, receipt, blob))
                        self.assertEqual(actual[1:2] + actual[3:4], bytes(2))
                        self.assertEqual(actual[4:6], bytes([2, 1]))
                        self.assertEqual(actual[6:10] + actual[85:], bytes(47))
                        self.assertEqual(struct.unpack_from('<II', actual, 20), (49152, 49152))

    def test_smartpa_echo_single_dual_and_delay_boundaries_match_native(self):
        for profile, (_, output, _) in PACK.PROFILES.items():
            blob = self.parameters(profile)
            for dual in (0, 1):
                for echo in (0, 1):
                    for delay in (0, 999, 1000, 63999, 64000, 64999):
                        config = Config(sample_rate=32000, output_device=output, dual_smartpa=dual,
                                        smartpa_echo_ref=echo, smartpa_delay_us=delay)
                        receipt = self.receipt()
                        actual = self.encoded(config, receipt, blob)
                        self.assertEqual(actual, self.hal.configure(config, receipt, blob))
                        external = struct.unpack_from('<H', actual, 10)[0]
                        self.assertEqual(actual[16], delay // 1000 if external in (3, 7) else 0)
                        self.assertEqual(actual[84], 2 if dual else 1)

    def test_loopback_mute_enhancement_and_changed_common_debug_are_not_frozen(self):
        generator = random.Random(685395)
        original = self.parameters()
        for loopback in range(4):
            blob = bytearray(original)
            blob[3090:3114] = generator.randbytes(24)
            blob[3116:3148] = generator.randbytes(32)
            blob = bytes(blob)
            config = Config(sample_rate=16000, output_device=1, application=2,
                            mute_info=0x81, enhancement=0xa55a, loopback_flags=loopback, loopback_delay=255)
            receipt = self.receipt()
            actual = self.encoded(config, receipt, blob)
            self.assertEqual(actual, self.hal.configure(config, receipt, blob))
            self.assertEqual(actual[12:14], bytes([loopback ^ 3, 255]))
            self.assertEqual(actual[17:20], bytes([0x81, 0x5a, 0xa5]))
            self.assertEqual(actual[28:52], blob[3090:3114])
            self.assertEqual(actual[52:84], blob[3116:3148])

    def test_stale_epochs_versions_missing_readiness_and_voice_started_are_rejected_without_output(self):
        config, blob = Config(sample_rate=32000, output_device=1), self.parameters()
        cases = [({'epoch': 6}, errno.ESTALE), ({'generation': 18}, errno.ESTALE),
                 ({'version': 0}, errno.EINVAL), ({'header_version': 0}, errno.EOPNOTSUPP),
                 ({'modem_version': 0x2000}, errno.EOPNOTSUPP),
                 ({'flags': 31}, errno.EBUSY), ({'flags': 55}, errno.EAGAIN),
                 ({'flags': 0}, errno.EAGAIN)]
        cases += [({'flags': 23 & ~(1 << bit)}, errno.EAGAIN) for bit in (0, 1, 2, 4)]
        for changes, error in cases:
            self.assertEqual(self.invoke(config, self.receipt(**changes), blob)[0], -error)
        for index in (0, 1):
            receipt = self.receipt()
            receipt.reserved[index] = 1
            self.assertEqual(self.invoke(config, receipt, blob)[0], -errno.EINVAL)
        for scope in ({'epoch': 0}, {'generation': 0}):
            self.assertEqual(self.invoke(config, self.receipt(), blob, **scope)[0], -errno.EINVAL)

    def test_cursor_length_and_info_snapshot_cannot_stand_in_for_a_copy_receipt(self):
        config, blob = Config(sample_rate=32000, output_device=1), self.parameters()
        for changes in ({'write_index': 131025, 'next_index': 180177},
                        {'write_index': 0xffffffff}, {'next_index': 0}, {'next_index': 98303}):
            self.assertEqual(self.invoke(config, self.receipt(**changes), blob)[0], -errno.ERANGE)
        for changes in ({'length': 0, 'next_index': 0}, {'length': 49151}):
            self.assertEqual(self.invoke(config, self.receipt(**changes), blob)[0], -errno.EMSGSIZE)
        for index in (0, 1, 49152, 98304, 131024):
            receipt = self.receipt(write_index=index, next_index=index + 49152)
            actual = self.encoded(config, receipt, blob)
            self.assertEqual(actual, self.hal.configure(config, receipt, blob))

    def test_bad_blob_extents_tags_counts_and_route_mismatches_do_not_write_output(self):
        config, blob = Config(sample_rate=32000, output_device=1), self.parameters()
        for capacity in (0, 1, 127):
            self.assertEqual(self.invoke(config, self.receipt(), blob, capacity=capacity)[0], -errno.EMSGSIZE)
        for length in (0, 128, 49151, 49153):
            candidate = blob[:length] if length <= len(blob) else blob + b'\0'
            self.assertEqual(self.invoke(config, self.receipt(), candidate)[0], -errno.EMSGSIZE)
        for offset in (3072, 3074, 3076, 3078, 3084, 3088, 3114, 3208):
            candidate = bytearray(blob)
            candidate[offset] ^= 1
            self.assertEqual(self.invoke(config, self.receipt(), bytes(candidate))[0], -errno.EBADMSG)

    def test_unsupported_routes_rates_applications_and_delays_fail_closed(self):
        blob = self.parameters()
        for fields, error in (({'sample_rate': 44100}, errno.EOPNOTSUPP),
                              ({'sample_rate': 0}, errno.EOPNOTSUPP),
                              ({'application': 1}, errno.EINVAL), ({'application': 255}, errno.EINVAL),
                              ({'dual_smartpa': 2}, errno.EINVAL), ({'smartpa_echo_ref': 2}, errno.EINVAL),
                              ({'loopback_flags': 4}, errno.EINVAL), ({'loopback_delay': 1}, errno.EINVAL),
                              ({'smartpa_echo_ref': 1, 'smartpa_delay_us': 65000}, errno.ERANGE),
                              ({'smartpa_echo_ref': 1, 'smartpa_delay_us': 0xffffffff}, errno.ERANGE)):
            base = dict(sample_rate=32000, output_device=1)
            base.update(fields)
            self.assertEqual(self.invoke(Config(**base), self.receipt(), blob)[0], -error)
        for device in (0, 3, 16, 0x4000, 0x4000000):
            candidate = bytearray(blob)
            struct.pack_into('<H', candidate, 3084, device & 0xffff)
            self.assertNotEqual(self.invoke(Config(sample_rate=32000, output_device=device),
                                           self.receipt(), bytes(candidate))[0], 0)

    def test_real_usip_copy_results_feed_info_and_preserve_nonpublished_semantics(self):
        config, blob = Config(sample_rate=32000, output_device=1), self.parameters()
        for cursor, expected in ((0, 0), (49152, 49152), (98304, 98304), (147456, 0)):
            backing = (ctypes.c_uint8 * USIP.USIP_SIZE).from_buffer_copy(bytes([0x5a]) * USIP.USIP_SIZE)
            memory = USIP.Memory(memory=ctypes.cast(backing, ctypes.POINTER(ctypes.c_uint8)))
            result = USIP.REFERENCE.Result()
            self.assertEqual(self.library.usip_test_format(ctypes.byref(memory), ctypes.byref(result)), 0)
            self.assertEqual(self.library.usip_test_params(ctypes.byref(memory), ctypes.create_string_buffer(blob),
                             len(blob), cursor, ctypes.byref(result)), 0)
            self.assertTrue(result.touched)
            self.assertFalse(result.published or result.uncertain)
            self.assertEqual(result.write_index, expected)
            receipt = self.receipt(write_index=result.write_index, next_index=result.next_index)
            actual = self.encoded(config, receipt, blob)
            self.assertEqual(actual, self.hal.configure(config, receipt, blob))
            self.assertEqual(struct.unpack_from('<I', actual, 24)[0], expected)
            self.assertEqual(bytes(backing)[16384 + expected:16384 + expected + len(blob)], blob)
            self.assertEqual(bytes(backing)[:3072], bytes([0x5a]) * 3072)
            self.assertEqual(bytes(backing)[3112:16384], bytes([0x5a]) * (16384 - 3112))

    def test_complete_on_and_update_packets_match_original_hal_codec(self):
        config, blob = Config(sample_rate=32000, output_device=1), self.parameters()
        info = self.encoded(config, self.receipt(), blob)
        for message_id in (0x2f20, 0x2f7b):
            message = PROTOCOL.Message(buffer_type=1, message_id=message_id, payload_type=25,
                payload_size=128, payload=ctypes.cast(ctypes.create_string_buffer(info), ctypes.POINTER(ctypes.c_uint8)))
            packet, length = ctypes.create_string_buffer(3456), ctypes.c_size_t()
            self.assertEqual(self.library.pecm30_speech_encode_ap_user(ctypes.byref(message), packet,
                             len(packet), ctypes.byref(length)), 0)
            self.assertEqual(length.value, 150)
            self.assertEqual(packet.raw[:length.value], self.codec.encode(message_id, payload_type=25, payload=info))

    def test_null_arguments_do_not_emit_a_partial_descriptor(self):
        config, receipt, blob = Config(sample_rate=32000, output_device=1), self.receipt(), self.parameters()
        buffer = ctypes.create_string_buffer(blob)
        output = ctypes.create_string_buffer(bytes([0x5a]) * 128)
        arguments = [ctypes.byref(config), 7, 19, ctypes.byref(receipt), buffer, len(blob), output, 128]
        for index in (0, 3, 4, 6):
            candidate = list(arguments)
            candidate[index] = None
            self.assertEqual(self.library.pecm30_speech_info_encode(*candidate), -errno.EINVAL)
            self.assertEqual(output.raw, bytes([0x5a]) * 128 + b'\0')

    def test_native_on_and_off_use_application_zero_payload_25_and_separate_ack_cleanup(self):
        reference = REFERENCE.InfoReference()
        config, blob, receipt = Config(sample_rate=32000, output_device=1), self.parameters(), self.receipt()
        info = reference.configure(config, receipt, blob)
        status, events = reference.on()
        self.assertEqual(status, 0)
        self.assertIn(('payload', 0x2f20, 25, info), events)
        self.assertNotIn(('reset-indices',), events)
        ack = reference.ack(0xaf20, 0x2f20)
        self.assertEqual((ack['pending'], ack['modem_status']), (0, 1))
        status, events = reference.off()
        self.assertEqual(status, 0)
        self.assertIn(('mailbox', 0x2f21, 0, 0), events)
        self.assertNotIn(('reset-indices',), events)
        ack = reference.ack(0xaf21, 0x2f21)
        self.assertEqual((ack['pending'], ack['modem_status']), (0, 0))
        self.assertEqual(ack['events'], [('reset-indices',), ('off-ack-cleanup',)])

    def test_native_ack_status_dispatch_is_not_a_safe_transaction_or_success_validator(self):
        reference = REFERENCE.InfoReference()
        reference.configure(Config(sample_rate=32000, output_device=1), self.receipt(), self.parameters())
        ack = reference.ack(0xaf20, 0x2f21, param16=0xffff, param32=0xffffffff)
        self.assertEqual(ack['pending'], 0x2f21)
        self.assertEqual(ack['modem_status'], 1)
        self.assertIn(('warning',), ack['events'])
        ack = reference.ack(0xaf21, 0, param16=0xffff, param32=0xffffffff)
        self.assertEqual(ack['modem_status'], 0)
        self.assertIn(('reset-indices',), ack['events'])

    def test_actual_c_encoder_abi_and_all_short_extents_under_address_and_undefined_sanitizers(self):
        binary = self.directory / 'info-runtime'
        blob = self.parameters()
        source, output = self.directory / 'runtime-parameters.bin', self.directory / 'runtime-info.bin'
        source.write_bytes(blob)
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/pecm30-speech-info.c'),
                        str(ROOT / 'scripts/tests/pecm30-speech-info-runtime.c'), '-o', str(binary)], check=True)
        subprocess.run([str(binary), str(source), str(output)], check=True)
        self.assertEqual(output.read_bytes(), self.hal.configure(
            Config(sample_rate=32000, output_device=1), self.receipt(), blob))


if __name__ == '__main__':
    unittest.main()
