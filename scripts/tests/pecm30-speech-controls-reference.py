"""Run the pinned handset's scalar controls, mute bitmap and live route functions with explicit I/O fixtures."""

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('speech_controls_info_reference',
                                            ROOT / 'scripts/tests/pecm30-speech-info-reference.py')
BASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BASE)
SCALARS = {0x2f00: 0x16ee6c, 0x2f01: 0x16f39c, 0x2f05: 0x16f104,
           0x2f02: 0x16fde4, 0x2f03: 0x16f634, 0x2f08: 0x170078,
           0x2f09: 0x16fb5c, 0x2f0a: 0x16f8c8}
MUTE_BYTES = {0x2f02: 22, 0x2f03: 20, 0x2f08: 23, 0x2f0a: 21}


class ControlsReference(BASE.InfoReference):
    def import_call(self, name):
        if name == '__cxa_guard_acquire':
            return 0
        return super().import_call(name)

    def scalar(self, identifier, value, active=True):
        self.uc.mem_write(self.driver + 608, bytes([0 if active else 255]))
        if identifier in MUTE_BYTES:
            self.uc.mem_write(self.driver + MUTE_BYTES[identifier], bytes([1 - value]))
        self.events.clear()
        self.call(SCALARS[identifier], [self.driver, value & 0xffffffff])
        return [event for event in self.events if event[0] == 'mailbox']

    def mute_info(self, value):
        self.call(0x17030c, [self.driver, value])
        return {identifier: self.uc.mem_read(self.driver + offset, 1)[0]
                for identifier, offset in MUTE_BYTES.items()}

    def update(self, identifier, config, receipt, parameters, input_device):
        self.configure(config, receipt, parameters)
        self.events.clear()
        if identifier == 0x2f2b:
            self.call(0x16c398, [self.driver, input_device, config.output_device])
        elif identifier == 0x2f7b:
            self.call(0x1710f0, [self.driver, 3])
        else:
            raise AssertionError('unsupported native info-update request')
        return [event for event in self.events if event[0] == 'payload']

    def sync_kind(self, identifier):
        return self.call(0x1b4d0c, [identifier])
