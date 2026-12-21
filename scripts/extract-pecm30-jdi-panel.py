#!/usr/bin/env python3
"""Recover the successful JDI init path from the captured PECM30 stock Image.

Requires python-capstone. This intentionally accepts only the stock image whose
symbols and instruction ranges were checked with IDA during the display audit.
It follows branches with successful DSI writes instead of scanning error paths.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from capstone.arm64_const import ARM64_OP_IMM, ARM64_OP_REG


IMAGE_SHA256 = "276400d33dcd9036dcd35ba4f99ca2a0d60378eb13f0a0e9f0813c5b6a787ae4"
INIT_START = 0x9009E0
INIT_END = 0x903B60
WRITE_FUNCTIONS = {0x8439A0: "generic", 0x843B30: "dcs"}
MSLEEP = 0xF5EF0


def extract(image):
    if hashlib.sha256(image).hexdigest() != IMAGE_SHA256:
        raise ValueError("Image hash differs from the audited stock kernel")

    decoder = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    decoder.detail = True
    instructions = {
        insn.address: insn
        for insn in decoder.disasm(image[INIT_START:INIT_END], INIT_START)
    }
    registers = {}

    def reg_key(name):
        return "x" + name[1:] if name.startswith("w") else name

    def read_reg(reg):
        name = decoder.reg_name(reg)
        return registers.get(reg_key(name), 0)

    def write_reg(reg, value):
        name = decoder.reg_name(reg)
        if name in ("wzr", "xzr"):
            return
        mask = (1 << (32 if name.startswith("w") else 64)) - 1
        registers[reg_key(name)] = value & mask

    def value(operand):
        if operand.type == ARM64_OP_IMM:
            return operand.imm
        if operand.type == ARM64_OP_REG:
            return read_reg(operand.reg)
        raise ValueError("Unexpected operand in audited init function")

    events = []
    pc = INIT_START
    for _ in range(len(instructions) * 2):
        insn = instructions[pc]
        op = insn.operands
        next_pc = pc + insn.size
        if insn.mnemonic == "ret":
            break
        if insn.mnemonic in ("adrp", "mov"):
            write_reg(op[0].reg, value(op[1]))
        elif insn.mnemonic in ("add", "sub"):
            rhs = value(op[2])
            write_reg(op[0].reg, value(op[1]) + (rhs if insn.mnemonic == "add" else -rhs))
        elif insn.mnemonic in ("ldr", "ldp"):
            # Context error fields are zero along the success path. Other loads
            # are DSI/context/stack pointers, never command data or lengths.
            for operand in op:
                if operand.type == ARM64_OP_REG:
                    write_reg(operand.reg, 0)
        elif insn.mnemonic in ("str", "stp"):
            pass
        elif insn.mnemonic == "bl":
            target = op[0].imm
            if target in WRITE_FUNCTIONS:
                address = registers["x1"]
                size = registers["x2"]
                if not (1 <= size <= 64 and 0 <= address <= len(image) - size):
                    raise ValueError(f"Invalid write at {pc:#x}")
                events.append({"type": WRITE_FUNCTIONS[target],
                               "data": image[address:address + size].hex(),
                               "source_offset": hex(address)})
                registers["x0"] = size
            elif target == MSLEEP:
                events.append({"delay_ms": registers["x0"]})
                registers["x0"] = 0
            elif target == 0xD0EA0:  # Final informational printk.
                registers["x0"] = 0
            else:
                raise ValueError(f"Unexpected call {target:#x} at {pc:#x}")
        elif insn.mnemonic in ("tbnz", "tbz"):
            bit_set = bool(value(op[0]) & (1 << value(op[1])))
            if bit_set == (insn.mnemonic == "tbnz"):
                next_pc = op[2].imm
        elif insn.mnemonic == "b":
            next_pc = op[0].imm
        else:
            raise ValueError(f"Unexpected instruction at {pc:#x}: {insn.mnemonic}")
        pc = next_pc
    else:
        raise ValueError("Init path did not return")

    writes = [event for event in events if "data" in event]
    delays = [event["delay_ms"] for event in events if "delay_ms" in event]
    if len(writes) != 164 or delays != [1, 10, 70]:
        raise ValueError("Unexpected command count or delay sequence")
    if [event["data"] for event in writes[-2:]] != ["11", "29"]:
        raise ValueError("Unexpected sleep-out/display-on sequence")

    timing = struct.unpack_from("<10I", image, 0x3821748 + 0x58)
    return {"source_image_sha256": IMAGE_SHA256,
            "init_function_offset": hex(INIT_START),
            "compatible": "jdi,nt36672c,dphy,vdo",
            "mode": dict(zip(("clock_khz", "hdisplay", "hsync_start", "hsync_end",
                              "htotal", "hskew", "vdisplay", "vsync_start",
                              "vsync_end", "vtotal"), timing)),
            "events": events}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    try:
        result = extract(args.image.read_bytes())
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
