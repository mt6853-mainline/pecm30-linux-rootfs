#!/usr/bin/env python3
"""Host-side Unicorn proof for the PECM30 LK-stage modem release image."""

from __future__ import annotations

import hashlib
import argparse
import json
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
    UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP,
)

PROJECT = Path(__file__).resolve().parents[1]
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument("--manifest", type=Path,
                    default=PROJECT / "out/pecm30-modem-lk-stage-20261204/manifest.json")
ARGUMENTS = PARSER.parse_args()
MANIFEST = json.loads(ARGUMENTS.manifest.read_text())
IMAGE = (PROJECT / MANIFEST["output"]).read_bytes()
LK = (PROJECT / MANIFEST["lk_image"]).read_bytes()

LK_BASE = 0x4C3FFE00
LK_BSS_START = 0x4C5341B8
LK_BSS_END = 0x4C66EC9C
DOWNLOAD_BASE = 0x4E000000
HELPER = 0x4C4ABC10
TRAMPOLINE = 0x4C4ABCBC
STATUS = int(MANIFEST["status_addr"], 16)
STATUS_MAGIC = int(MANIFEST["status_magic"], 16)
STAGE = int(MANIFEST["stage_addr"], 16)
REAL_DTB_SRC = int(MANIFEST["real_dtb_src"], 16)
REAL_DTB_SIZE = int(MANIFEST["real_dtb_size"])
KERNEL_ADDR = int(MANIFEST["kernel_addr"], 16)
RAMDISK_ADDR = int(MANIFEST["ramdisk_addr"], 16)
DTB_DST = int(MANIFEST["real_dtb_dst"], 16)
SRCCLKENA = 0x10001F0C


class Run:
    def __init__(self, load_md_image: int = 0, smc_result: int = 0) -> None:
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.mem_map(0x40000000, 0x12000000)
        self.uc.mem_map(0x10000000, 0x10000)
        self.uc.mem_map(0x10200000, 0x20000)
        self.uc.mem_write(LK_BASE, LK)
        self.uc.mem_write(DOWNLOAD_BASE, IMAGE)
        self.uc.mem_write(LK_BSS_START, b"\0" * (LK_BSS_END - LK_BSS_START))
        self.uc.mem_write(0x4C4D6EC0, struct.pack("<I", load_md_image))
        self.uc.mem_write(0x10001F0C, struct.pack("<I", 0x01000000))
        self.uc.mem_write(0x10000000, struct.pack("<I", 0x00000300))
        self.uc.mem_write(0x10006000, struct.pack("<I", 0x00000000))
        self.uc.mem_write(0x10006008, struct.pack("<I", 0x00000000))
        self.uc.mem_write(0x1000616C, struct.pack("<I", 0x00000001))
        self.smc_result = smc_result
        self.memmove_calls: list[tuple[int, int, int]] = []
        self.smc_calls: list[tuple[int, int, int, int, bytes]] = []
        self.handoff: tuple[int, int, int, int] | None = None
        self.srclkena_writes: list[int] = []
        self.ccif_gate_writes: list[int] = []
        self.ccif_reset_writes: list[tuple[int, int]] = []
        self.topclkgen_writes: list[int] = []
        self.sleep_writes: list[tuple[int, int]] = []
        self.failures: list[str] = []
        self._install_hooks()

    def _return(self) -> None:
        lr = self.uc.reg_read(UC_ARM_REG_LR)
        cpsr = self.uc.reg_read(UC_ARM_REG_CPSR)
        if lr & 1:
            cpsr |= 0x20
        else:
            cpsr &= ~0x20
        self.uc.reg_write(UC_ARM_REG_CPSR, cpsr)
        self.uc.reg_write(UC_ARM_REG_PC, lr)

    def _hook_return(self, address: int) -> None:
        def callback(uc: Uc, addr: int, size: int, user_data: object) -> None:
            self._return()
        self.uc.hook_add(UC_HOOK_CODE, callback, begin=address, end=address)

    def _install_hooks(self) -> None:
        for address in (0x4C443964, 0x4C42F218, 0x4C45CE18, 0x4C465B70,
                        0x4C427CDC, 0x4C4287C0, 0x4C428448, 0x4C44400C):
            self._hook_return(address)

        def memmove_callback(uc: Uc, addr: int, size: int, user_data: object) -> None:
            dst = uc.reg_read(UC_ARM_REG_R0)
            src = uc.reg_read(UC_ARM_REG_R1)
            length = uc.reg_read(UC_ARM_REG_R2)
            if length < 0 or length > 0x4000000:
                raise AssertionError(f"unexpected memmove length {length:#x}")
            data = bytes(uc.mem_read(src, length))
            uc.mem_write(dst, data)
            self.memmove_calls.append((dst, src, length))
            self._return()
        self.uc.hook_add(UC_HOOK_CODE, memmove_callback, begin=0x4C444FB4, end=0x4C444FB4)

        def smc_callback(uc: Uc, addr: int, size: int, user_data: object) -> None:
            args = tuple(uc.reg_read(reg) for reg in
                         (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            sp = uc.reg_read(UC_ARM_REG_SP)
            stack = bytes(uc.mem_read(sp, 16))
            self.smc_calls.append((*args, stack))
            uc.reg_write(UC_ARM_REG_R0, self.smc_result)
            self._return()
        self.uc.hook_add(UC_HOOK_CODE, smc_callback, begin=0x4C43E0DC, end=0x4C43E0DC)

        def handoff_callback(uc: Uc, addr: int, size: int, user_data: object) -> None:
            self.handoff = tuple(uc.reg_read(reg) for reg in
                                 (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            uc.emu_stop()
        self.uc.hook_add(UC_HOOK_CODE, handoff_callback, begin=0x4C43E0FC, end=0x4C43E0FC)

        def fail_callback(uc: Uc, addr: int, size: int, user_data: object) -> None:
            self.failures.append("fastboot_fail")
            uc.emu_stop()
        self.uc.hook_add(UC_HOOK_CODE, fail_callback, begin=0x4C42F04C, end=0x4C42F04C)

        def write_callback(uc: Uc, access: int, address: int, size: int,
                           value: int, user_data: object) -> None:
            if address == SRCCLKENA:
                self.srclkena_writes.append(value)
            elif address == 0x10001088:
                self.ccif_gate_writes.append(value)
            elif address in (0x10001150, 0x10001154):
                self.ccif_reset_writes.append((address, value))
            elif address == 0x10000000:
                self.topclkgen_writes.append(value)
            elif address in (0x10006000, 0x10006008):
                self.sleep_writes.append((address, value))
        self.uc.hook_add(UC_HOOK_MEM_WRITE, write_callback)

    def run(self) -> None:
        uc = self.uc
        uc.reg_write(UC_ARM_REG_CPSR, 0x33)
        uc.reg_write(UC_ARM_REG_SP, 0x4C5F0000)
        uc.reg_write(UC_ARM_REG_R0, DOWNLOAD_BASE)
        uc.reg_write(UC_ARM_REG_R1, DOWNLOAD_BASE)
        uc.reg_write(UC_ARM_REG_LR, 0)
        uc.emu_start(HELPER | 1, 0, timeout=60_000_000, count=20_000_000)

    def status(self) -> dict:
        raw = bytes(self.uc.mem_read(STATUS, 32))
        magic, version, flags, smc, load_md = struct.unpack_from("<IIIII", raw)
        return {"magic": magic, "version": version, "flags": flags,
                "smc": smc, "load_md": load_md}

    def digest_at(self, address: int, length: int) -> str:
        return hashlib.sha256(bytes(self.uc.mem_read(address, length))).hexdigest()


def assert_equal(actual: object, expected: object, label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")


def test_manifest_and_layout() -> None:
    expected = ("2486c341e4a4d65ba9b9923cd04aa905a9e5cad0d517ab8165b9e06b7212e9da"
                if MANIFEST.get("safe_rootfs") else
                "c42084033b38994c3ecb11958296d5a44d43a8238becf1657a5f4cc8022014b3")
    assert_equal(MANIFEST["input_sha256"], expected, "input")
    assert_equal(MANIFEST["lk_sha256"], "cf09eb28df7bf25d64959157c8d43ba0e5496c8bb9410fc0d049d30a8022ae15", "lk")
    assert_equal(struct.unpack_from("<I", IMAGE, 0x20)[0], TRAMPOLINE, "tags")
    assert_equal(struct.unpack_from("<I", IMAGE, 0x670)[0], 12, "dtb size")
    assert_equal(hashlib.sha256(IMAGE).hexdigest(), MANIFEST["output_sha256"], "output")
    stage_off = int(MANIFEST["stage_offset"], 16)
    stage_size = int(MANIFEST["stage_size"])
    assert_equal(hashlib.sha256(IMAGE[stage_off:stage_off + stage_size]).hexdigest(),
                 MANIFEST["stage_sha256"], "stage")
    kernel_size = struct.unpack_from("<I", IMAGE, 0x08)[0]
    ramdisk_size = struct.unpack_from("<I", IMAGE, 0x10)[0]
    ramdisk_off = (0x800 + kernel_size + 0x7FF) & ~0x7FF
    dtb_off = (ramdisk_off + ramdisk_size + 0x7FF) & ~0x7FF
    assert_equal(IMAGE[dtb_off:dtb_off + 12],
                 bytes.fromhex(MANIFEST["trampoline_hex"]), "trampoline")


def test_success() -> None:
    run = Run()
    run.run()
    assert_equal(run.failures, [], "failures")
    assert_equal(run.handoff, (KERNEL_ADDR, DTB_DST, 0, 1), "handoff")
    assert_equal(len(run.memmove_calls), 4, "memmove count")
    kernel_size = MANIFEST['kernel_size']
    ramdisk_offset = (0x800 + kernel_size + 0x7FF) & ~0x7FF
    trampoline_offset = (ramdisk_offset + MANIFEST['ramdisk_size'] + 0x7FF) & ~0x7FF
    assert_equal(run.memmove_calls[0], (KERNEL_ADDR, DOWNLOAD_BASE + 0x800, kernel_size), "kernel copy")
    assert_equal(run.memmove_calls[1], (RAMDISK_ADDR, DOWNLOAD_BASE + ramdisk_offset, MANIFEST['ramdisk_size']), "ramdisk copy")
    assert_equal(run.memmove_calls[2], (TRAMPOLINE, DOWNLOAD_BASE + trampoline_offset, 12), "trampoline copy")
    assert_equal(run.memmove_calls[3], (DTB_DST, REAL_DTB_SRC, REAL_DTB_SIZE), "real dtb copy")
    assert_equal(run.srclkena_writes, [0x01000021], "srclkena")
    assert_equal(run.ccif_gate_writes, [0x04800000], "ccif gates")
    assert_equal(run.ccif_reset_writes, [(0x10001150, 0x180), (0x10001154, 0x180)],
                 "ccif reset pulse")
    assert_equal(run.topclkgen_writes, [0], "topclkgen md1_clk_mod")
    assert_equal(run.sleep_writes, [(0x10006000, 0x0B160001),
                                    (0x10006008, 0x00200000),
                                    (0x10006000, 0x0B160001)], "spm sleep cfg")
    assert_equal(bytes(run.uc.mem_read(0x10209100, 512)), b"\0" * 512, "ccif sram clear")
    assert_equal(len(run.smc_calls), 1, "smc count")
    smc = run.smc_calls[0]
    assert_equal(smc[:4], (0x8200040B, 6, 1, 0), "smc args")
    assert_equal(smc[4], b"\0" * 16, "smc stack")
    status = run.status()
    assert_equal(status["magic"], STATUS_MAGIC, "status magic")
    assert_equal(status["version"], 1, "status version")
    assert_equal(status["flags"], 0x3FF, "status flags")
    assert_equal(status["smc"], 0, "status smc")
    assert_equal(status["load_md"], 0, "status load_md")
    assert_equal(run.digest_at(KERNEL_ADDR, MANIFEST["kernel_size"]), MANIFEST["kernel_sha256"], "kernel")
    assert_equal(run.digest_at(RAMDISK_ADDR, MANIFEST["ramdisk_size"]), MANIFEST["ramdisk_sha256"], "ramdisk")
    assert_equal(run.digest_at(DTB_DST, REAL_DTB_SIZE), MANIFEST["real_dtb_sha256"], "dtb")


def test_load_md_nonzero() -> None:
    run = Run(load_md_image=1)
    run.run()
    assert_equal(run.handoff, (KERNEL_ADDR, DTB_DST, 0, 1), "handoff")
    assert_equal(len(run.smc_calls), 0, "smc count")
    assert_equal(run.srclkena_writes, [], "srclkena")
    status = run.status()
    assert_equal(status["flags"], 0x3, "status flags")
    assert_equal(status["load_md"], 1, "status load_md")
    assert_equal(run.digest_at(DTB_DST, REAL_DTB_SIZE), MANIFEST["real_dtb_sha256"], "dtb")


def test_smc_error() -> None:
    run = Run(smc_result=0xFFFFFFF2)
    run.run()
    assert_equal(run.handoff, (KERNEL_ADDR, DTB_DST, 0, 1), "handoff")
    assert_equal(len(run.smc_calls), 1, "smc count")
    status = run.status()
    assert_equal(status["flags"], 0x3FF, "status flags")
    assert_equal(status["smc"], 0xFFFFFFF2, "status smc")


def main() -> None:
    tests = [test_manifest_and_layout, test_success, test_load_md_nonzero, test_smc_error]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"PASS {len(tests)} tests")


if __name__ == "__main__":
    main()
