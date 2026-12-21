#!/usr/bin/env python3
"""Run handset HAL rate selection and the speech driver vtable dispatch in ARM64 emulation."""

import importlib.util
from pathlib import Path
import struct
import unittest
import xml.etree.ElementTree as ET

from unicorn.arm64_const import UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REFERENCE = load('handset_rate', 'tests/pecm30-speech-info-reference.py')
BUILD = load('rate_builder', 'build-pecm30-speech-cold-payload.py')
FIXED = 'MTK_PHONE_CALL_FIXED_48K_SAMPLERATE'
DSP = 'MTK_AUDIODSP_SUPPORT'
HWSRC = 'MTK_PHONECALL_HWSRC_ENABLE'


class HandsetRateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hal = REFERENCE.InfoReference()
        cls.controller = cls.hal.allocate(1024)
        cls.handle = cls.hal.allocate(128)
        appops = 0x2caa58
        cls.hal.uc.mem_write(0x2caa54, b'\x01')
        cls.hal.put64(appops + 16, cls.hal.stub(lambda: cls.handle))
        cls.hal.put64(appops + 120, cls.hal.stub(cls.feature))
        for address in (0x199458, 0x1acfc4):
            cls.hal.install(address, lambda: appops)
        cls.hal.install(0x2b0440, cls.property_value)
        cls.hal.put64(cls.hal.driver, 0x2b8708 + 16)

    @classmethod
    def feature(cls):
        if cls.hal.argument(0) != cls.handle:
            raise AssertionError('wrong AppOps handle')
        name = cls.hal.cstring(cls.hal.argument(1))
        cls.queries.append(name)
        return int(cls.options.get(name) == 'yes')

    @classmethod
    def property_value(cls):
        name = cls.hal.cstring(cls.hal.argument(0))
        if name != 'vendor.audiohal.all_dev_ble':
            raise AssertionError('unmodelled device override')
        cls.queries.append(name)
        return 0

    def run_block(self, begin, end):
        emulator = self.hal.uc
        emulator.reg_write(UC_ARM64_REG_SP, REFERENCE.LOADER.STACK + 0x1f000)
        emulator.emu_start(begin, end, count=4096)
        self.assertEqual(emulator.reg_read(UC_ARM64_REG_PC), end)

    def open_rate(self, output, wideband, options):
        type(self).options = options
        type(self).queries = []
        emulator = self.hal.uc
        emulator.mem_write(self.controller + 96, struct.pack('<II', 0x80000010 if output == 4 else 0x80000004, output))
        emulator.mem_write(self.controller + 116, struct.pack('<I', wideband))
        emulator.mem_write(self.controller + 252, struct.pack('<I', 32000))
        emulator.mem_write(self.hal.driver + 464, b'\xff')
        emulator.reg_write(UC_ARM64_REG_X0 + 19, self.controller)
        emulator.reg_write(UC_ARM64_REG_X0 + 20, self.hal.driver)
        self.run_block(0x1a6328, 0x1a6558)
        special = self.hal.argument(22)
        selected = self.hal.argument(23)
        self.run_block(0x1a6738, 0x1a675c)
        modem_enum = emulator.mem_read(self.hal.driver + 464, 1)[0]
        self.assertEqual(self.hal.call(0x217ac8, [self.controller, special]), selected)
        return special, selected, modem_enum

    def test_both_handset_option_files_and_four_physical_outputs(self):
        self.assertEqual(BUILD.RATE_HAL, (REFERENCE.HAL, REFERENCE.HAL_SHA))
        for path, identity in BUILD.RATE_OPTIONS:
            root = ET.fromstring(BUILD.read(path, identity))
            options = {node.get('name'): node.get('value') for node in root.findall('Param')}
            for output in (1, 2, 4, 8):
                for wideband in (0, 1):
                    with self.subTest(source=path.name, output=output, wideband=wideband):
                        self.assertEqual(self.open_rate(output, wideband, options), (0, 48000, 3))
                        self.assertEqual(self.queries, [FIXED, 'vendor.audiohal.all_dev_ble', DSP, FIXED])
                        self.assertEqual(self.hal.call(0x19eb9c, []), 0)

    def test_special_output_and_option_counterexamples(self):
        self.assertEqual(self.open_rate(1, 1, {DSP: 'yes'}), (0, 32000, 2))
        self.assertEqual(self.open_rate(16, 0, {FIXED: 'yes'}), (1, 8000, 0))
        self.assertEqual(self.open_rate(16, 1, {FIXED: 'yes'}), (1, 16000, 1))
        self.assertEqual(self.open_rate(2, 1, {FIXED: 'yes', HWSRC: 'yes'}), (0, 48000, 2))
        self.assertEqual(self.hal.call(0x19eb9c, []), 1)
        self.assertEqual(self.open_rate(2, 1, {FIXED: 'yes', HWSRC: 'yes', DSP: 'yes'}), (0, 48000, 3))
        self.assertNotIn(HWSRC, self.queries)


if __name__ == '__main__':
    unittest.main()
