#!/usr/bin/env python3
"""Compare gain/mute and staged routing messages with original handset ARM64 functions without hardware access."""

import ctypes
import errno
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


INFO = load('speech_controls_info_tests', 'scripts/test-pecm30-speech-info.py')
NATIVE = load('speech_controls_reference', 'scripts/tests/pecm30-speech-controls-reference.py')


class Stage(ctypes.Structure):
    _fields_ = [('version', ctypes.c_uint32), ('epoch', ctypes.c_uint32),
                ('generation', ctypes.c_uint32), ('flags', ctypes.c_uint32),
                ('call_id', ctypes.c_uint64), ('transaction_id', ctypes.c_uint64),
                ('data', ctypes.c_uint64), ('length', ctypes.c_uint32),
                ('write_index', ctypes.c_uint32), ('next_index', ctypes.c_uint32),
                ('output_device', ctypes.c_uint32), ('header_version', ctypes.c_uint16),
                ('modem_version', ctypes.c_uint16), ('reserved', ctypes.c_uint32)]


class SpeechControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-controls-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        library = cls.directory / 'controls.so'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/pecm30-speech-controls.c'),
                        str(ROOT / 'scripts/pecm30-speech-info.c'), str(ROOT / 'scripts/pecm30-speech-protocol.c'),
                        str(ROOT / 'scripts/tests/pecm30-speech-controls-runtime.c'), '-o', str(library)], check=True)
        cls.library = ctypes.CDLL(str(library))
        cls.library.pecm30_speech_control_message.argtypes = [ctypes.c_uint16, ctypes.c_int32, ctypes.POINTER(INFO.PROTOCOL.Message)]
        cls.library.pecm30_speech_mute_info_update.argtypes = [ctypes.c_uint8, ctypes.c_uint16, ctypes.c_int32, ctypes.POINTER(ctypes.c_uint8)]
        cls.library.speech_control_test_kind.argtypes = [ctypes.c_uint16]
        cls.library.pecm30_speech_info_encode_staged.argtypes = [ctypes.POINTER(INFO.Config), ctypes.c_uint32,
            ctypes.c_uint32, ctypes.c_uint64, ctypes.c_uint64, ctypes.POINTER(Stage),
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
        cls.library.pecm30_speech_encode_ap_user.argtypes = [ctypes.POINTER(INFO.PROTOCOL.Message), ctypes.c_void_p,
                                                        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        cls.hal = NATIVE.ControlsReference()
        cls.codec = INFO.PROTOCOL.HandsetHal()
        cls.compiler = INFO.PACK.ParameterCompiler()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def stage(output=1, **changes):
        values = dict(version=1, epoch=7, generation=19, flags=31, call_id=2, transaction_id=5,
                      length=49152, write_index=49152, next_index=98304, output_device=output,
                      header_version=0xaa55, modem_version=0x3000)
        values.update(changes)
        return Stage(**values)

    def packet(self, message):
        output, size = ctypes.create_string_buffer(3456), ctypes.c_size_t()
        self.assertEqual(self.library.pecm30_speech_encode_ap_user(ctypes.byref(message), output, len(output), ctypes.byref(size)), 0)
        return output.raw[:size.value]

    def test_gain_signed_bits_and_mute_mailboxes_match_actual_vendor_methods_and_codec(self):
        for identifier in NATIVE.SCALARS:
            values = (-32768, -1, 0, 1, 32767) if identifier in (0x2f00, 0x2f01, 0x2f05) else (0, 1)
            for value in values:
                message = INFO.PROTOCOL.Message()
                self.assertEqual(self.library.pecm30_speech_control_message(identifier, value, ctypes.byref(message)), 0)
                captured = self.hal.scalar(identifier, value)
                self.assertEqual(len(captured), 1)
                _, actual_id, actual_param16, actual_param32 = captured[0]
                self.assertEqual((message.message_id, message.param16, message.param32),
                                 (actual_id, actual_param16 & 65535, actual_param32 & 0xffffffff))
                self.assertEqual(self.packet(message), self.codec.encode(actual_id, param16=actual_param16 & 65535,
                                                                       param32=actual_param32 & 0xffffffff))
                self.assertEqual(self.hal.scalar(identifier, value, active=False), [])

    def test_sync_rules_match_native_and_do_not_invent_gain_or_codec_mute_acknowledgments(self):
        for identifier in NATIVE.SCALARS:
            kind = self.library.speech_control_test_kind(identifier)
            self.assertEqual(kind, self.hal.sync_kind(identifier))
            self.assertEqual(self.hal.sync_kind(identifier | 0x8000), 129 if kind else 255)
        for identifier in (0x2f2b, 0x2f7b):
            self.assertEqual(self.library.speech_control_test_kind(identifier), 2)
            self.assertEqual(self.hal.sync_kind(identifier), 1)
            self.assertEqual(self.hal.sync_kind(identifier | 0x8000), 129)

    def test_all_mute_bitmaps_match_actual_set_mute_info_field_selection(self):
        for previous in range(256):
            before = self.hal.mute_info(previous)
            for identifier in NATIVE.MUTE_BYTES:
                for enabled in (0, 1):
                    updated = ctypes.c_uint8()
                    self.assertEqual(self.library.pecm30_speech_mute_info_update(previous, identifier, enabled,
                                     ctypes.byref(updated)), 0)
                    after = self.hal.mute_info(updated.value)
                    self.assertEqual(after[identifier], enabled)
                    self.assertEqual({key: value for key, value in before.items() if key != identifier},
                                     {key: value for key, value in after.items() if key != identifier})

    def test_staged_info_and_actual_mode_and_parameter_update_payloads_match_all_four_routes(self):
        for profile, (input_device, output_device, _) in INFO.PACK.PROFILES.items():
            blob = self.compiler.compile(INFO.PACK.Request(profile, 3))[0]
            config = INFO.Config(sample_rate=32000, output_device=output_device, mute_info=0x2b)
            stage = self.stage(output_device)
            info = ctypes.create_string_buffer(128)
            self.assertEqual(self.library.pecm30_speech_info_encode_staged(ctypes.byref(config), 7, 19, 2, 5,
                             ctypes.byref(stage), ctypes.create_string_buffer(blob), len(blob), info, len(info)), 0)
            self.assertEqual(info.raw, self.hal.configure(config, stage, blob))
            for identifier in (0x2f2b, 0x2f7b):
                captured = self.hal.update(identifier, config, stage, blob, input_device)
                self.assertEqual(captured, [('payload', identifier, 25, info.raw)])
                message = INFO.PROTOCOL.Message(buffer_type=1, message_id=identifier, payload_type=25, payload_size=128,
                    payload=ctypes.cast(info, ctypes.POINTER(ctypes.c_uint8)))
                self.assertEqual(self.packet(message), self.codec.encode(identifier, payload_type=25, payload=info.raw))

    def test_staged_encoder_rejects_wrong_call_generation_readiness_and_receipts_without_output(self):
        blob = self.compiler.compile(INFO.PACK.Request('Normal', 3))[0]
        config = INFO.Config(sample_rate=32000, output_device=1)
        for changes in ({'version': 0}, {'call_id': 1}, {'transaction_id': 4}, {'epoch': 6}, {'generation': 18},
                        {'reserved': 1}, {'flags': 23}, {'output_device': 2}, {'next_index': 0}, {'length': 0}):
            output = ctypes.create_string_buffer(bytes([0xa5]) * 128)
            stage = self.stage(**changes)
            self.assertNotEqual(self.library.pecm30_speech_info_encode_staged(ctypes.byref(config), 7, 19, 2, 5,
                                ctypes.byref(stage), ctypes.create_string_buffer(blob), len(blob), output, 128), 0)
            self.assertEqual(output.raw, bytes([0xa5]) * 128 + b'\0')

    def test_scalar_invalid_ids_ranges_nulls_and_codec_mute_bitmap_are_not_silently_accepted(self):
        for identifier, value in ((0x2f00, -32769), (0x2f00, 32768), (0x2f02, -1), (0x2f03, 2),
                                  (0x2f09, 2), (0x2fff, 0), (0x2f2b, 0), (0x2f7b, 0)):
            message = INFO.PROTOCOL.Message()
            ctypes.memset(ctypes.byref(message), 0xa5, ctypes.sizeof(message))
            before = bytes(message)
            self.assertNotEqual(self.library.pecm30_speech_control_message(identifier, value, ctypes.byref(message)), 0)
            self.assertEqual(bytes(message), before)
        self.assertEqual(self.library.pecm30_speech_control_message(0x2f00, 0, None), -errno.EINVAL)
        updated = ctypes.c_uint8(0xa5)
        self.assertEqual(self.library.pecm30_speech_mute_info_update(0, 0x2f09, 1, ctypes.byref(updated)), -errno.EOPNOTSUPP)
        self.assertEqual(updated.value, 0xa5)

    def test_actual_scalar_core_all_signed_gains_and_invalid_writes_under_sanitizers(self):
        binary = self.directory / 'control-runtime'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-DSPEECH_CONTROLS_TEST_MAIN',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/pecm30-speech-controls.c'),
                        str(ROOT / 'scripts/tests/pecm30-speech-controls-runtime.c'), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)

    def test_staged_uapi_fixed_layout_on_host_and_arm64(self):
        source = self.directory / 'stage-uapi.c'
        source.write_text('''
#include <stddef.h>
#include "pecm30-speech-call-uapi.h"
_Static_assert(sizeof(struct pecm30_speech_stage_request) == 64, "stage ABI size");
_Static_assert(offsetof(struct pecm30_speech_stage_request, data) == 32, "stage pointer alignment");
_Static_assert(offsetof(struct pecm30_speech_stage_request, length) == 40, "stage extent alignment");
_Static_assert(offsetof(struct pecm30_speech_stage_request, reserved) == 60, "stage reserved offset");
_Static_assert(_IOC_SIZE(PECM30_SPEECH_USIP_STAGE) == 64, "stage ioctl size");
''')
        for compiler in ('cc', 'aarch64-linux-gnu-gcc'):
            subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'scripts'),
                            '-c', str(source), '-o', str(self.directory / (compiler + '-stage.o'))], check=True)


if __name__ == '__main__':
    unittest.main()
