#!/usr/bin/env python3
"""Run the handset's real LK RTC fastboot branch, stubbing other boot selectors."""

from pathlib import Path
import hashlib
import struct
import unittest

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP


ROOT = Path(__file__).resolve().parents[1]
LK = ROOT / "artifacts/lk-fastboot-boot.img"
LK_HASH = "cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15"
ENTRY = 0x4c404a94
RETURN = 0x4c500000
BOOT_MODE = 0x4c5375b0
REAL_FUNCTIONS = {0x4c420528, 0x4c4204e8}
OTHER_SELECTORS = (
    0x4c438ea4, 0x4c43b850, 0x4c428f7c, 0x4c420578, 0x4c420628,
    0x4c42064c, 0x4c42066c, 0x4c466438, 0x4c405c2c, 0x4c42054c,
    0x4c433c40, 0x4c44400c, 0x4c4666a0, 0x4c42059c, 0x4c425088,
    0x4c433e30, 0x4c4206c4, 0x4c42b70c, 0x4c420690, 0x4c4206f8,
    0x4c4661ac, 0x4c40608c, 0x4c465cbc, 0x4c401b0c, 0x4c401a90,
    0x4c401a70, 0x4c401a50, 0x4c401af0, 0x4c42536c, 0x4c47b988,
    0x4c46644c, 0x4c465d60, 0x4c47ec64, 0x4c41ff3c, 0x4c41fe90,
)


def execute(pdn1):
    image = LK.read_bytes()
    if hashlib.sha256(image).hexdigest() != LK_HASH:
        raise ValueError("audited LK hash mismatch")
    emulator = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    emulator.mem_map(0x4c000000, 0x1000000)
    emulator.mem_write(0x4c3ffe00, image)
    emulator.mem_write(BOOT_MODE, struct.pack("<I", 0))
    bootarg_pointer = struct.unpack_from("<I", image, 0x4c533cf0 - 0x4c3ffe00)[0]
    emulator.mem_write(bootarg_pointer, struct.pack("<I", 0x4c600000))
    state = {"pdn1": pdn1, "writes": [], "returned": False}

    def return_to_caller():
        target = emulator.reg_read(UC_ARM_REG_LR)
        cpsr = emulator.reg_read(UC_ARM_REG_CPSR)
        emulator.reg_write(UC_ARM_REG_CPSR, (cpsr | 0x20) if target & 1 else (cpsr & ~0x20))
        emulator.reg_write(UC_ARM_REG_PC, target)

    def stub(unused_emulator, address, size, unused_data):
        emulator.reg_write(UC_ARM_REG_R0, 0)
        return_to_caller()

    def read_rtc(unused_emulator, address, size, unused_data):
        register = emulator.reg_read(UC_ARM_REG_R0)
        if register != 0x5b4:
            raise ValueError(f"unexpected RTC read {register:#x}")
        emulator.mem_write(emulator.reg_read(UC_ARM_REG_R1), struct.pack("<I", state["pdn1"]))
        emulator.reg_write(UC_ARM_REG_R0, 0)
        return_to_caller()

    def write_rtc(unused_emulator, address, size, unused_data):
        register = emulator.reg_read(UC_ARM_REG_R0)
        value = emulator.reg_read(UC_ARM_REG_R1)
        if register != 0x5b4:
            raise ValueError(f"unexpected RTC write {register:#x}")
        state["writes"].append((register, value))
        state["pdn1"] = value
        emulator.reg_write(UC_ARM_REG_R0, 0)
        return_to_caller()

    def complete(unused_emulator, address, size, unused_data):
        state["returned"] = True
        emulator.emu_stop()

    for address in OTHER_SELECTORS:
        emulator.hook_add(UC_HOOK_CODE, stub, begin=address, end=address)
    emulator.hook_add(UC_HOOK_CODE, read_rtc, begin=0x4c41ea10, end=0x4c41ea10)
    emulator.hook_add(UC_HOOK_CODE, write_rtc, begin=0x4c41ea24, end=0x4c41ea24)
    emulator.hook_add(UC_HOOK_CODE, complete, begin=RETURN, end=RETURN)
    emulator.reg_write(UC_ARM_REG_CPSR, 0x33)
    emulator.reg_write(UC_ARM_REG_SP, 0x4c5f8000)
    emulator.reg_write(UC_ARM_REG_LR, RETURN | 1)
    emulator.emu_start(ENTRY | 1, RETURN + 4, count=100000)
    if not state["returned"]:
        raise ValueError("LK selector did not return within instruction budget")
    state["boot_mode"] = struct.unpack("<I", emulator.mem_read(BOOT_MODE, 4))[0]
    return state


class RtcFastbootTests(unittest.TestCase):
    def test_fastboot_flag_selects_99_and_is_consumed(self):
        state = execute(0x2000)
        self.assertEqual(state["boot_mode"], 99)
        self.assertEqual(state["pdn1"], 0)
        self.assertEqual(state["writes"], [(0x5b4, 0)])

    def test_fastboot_clear_preserves_other_bits(self):
        for other in (1, 0x5a5, 0x8000):
            state = execute(other | 0x2000)
            self.assertEqual(state["boot_mode"], 99)
            self.assertEqual(state["pdn1"], other)
            self.assertEqual(state["writes"], [(0x5b4, other)])

    def test_zero_does_not_select_fastboot(self):
        state = execute(0)
        self.assertNotEqual(state["boot_mode"], 99)
        self.assertEqual(state["writes"], [])


if __name__ == "__main__":
    unittest.main()
