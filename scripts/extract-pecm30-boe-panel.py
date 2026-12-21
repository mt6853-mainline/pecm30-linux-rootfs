#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Extract the BOE NT36672C tables and DSC parameters from the original LK.

Requires python-capstone. Addresses and structure layout are deliberately tied
to the SHA-256-checked, unmodified PECM30 LK image. This is not a generic parser.
Packet classes follow the matching vendor BOE driver's DSI write helper; the
LK table itself only contains command/count/payload, not packet identifiers.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from capstone import Cs, CS_ARCH_ARM, CS_MODE_LITTLE_ENDIAN, CS_MODE_THUMB
from capstone.arm_const import ARM_OP_IMM, ARM_OP_MEM, ARM_OP_REG, ARM_REG_R0, ARM_REG_R4


LK_SHA256 = "86516aa34719a3532b207cef8a8ec9dde2c0dd7b49aae143fa60eec07cd8b283"
VA_BASE = 0x4C3FFE00
DRIVER = 0x4C4EA870
GET_PARAMS = 0x4C440A6C
PARAMS_END = 0x4C440BFA
TABLES = {
    "init": (0x4C4EA98C, 80),
    "display_on": (0x4C4EA8FC, 2),
    "suspend": (0x4C4EC09C, 5),
    "backlight": (0x4C4EC00C, 2),
}
DSC_FIELDS = (
    "ver", "slice_mode", "rgb_swap", "dsc_cfg", "rct_on",
    "bit_per_channel", "dsc_line_buf_depth", "bp_enable", "bit_per_pixel",
    "pic_height", "pic_width", "slice_height", "slice_width", "chunk_size",
    "xmit_delay", "dec_delay", "scale_value", "increment_interval",
    "decrement_interval", "line_bpg_offset", "nfl_bpg_offset",
    "slice_bpg_offset", "initial_offset", "final_offset", "flatness_minqp",
    "flatness_maxqp", "rc_model_size", "rc_edge_factor", "rc_quant_incr_limit0",
    "rc_quant_incr_limit1", "rc_tgt_offset_hi", "rc_tgt_offset_lo",
)
VENDOR_COMMIT = "0322de2fcec98f0938b9475e1014eb8cb9ac64a3"
VENDOR_PANEL = ("https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/"
                + VENDOR_COMMIT
                + "/drivers/gpu/drm/panel/panel-oppo20041_nt36672c_fhdp_dsi_vdo_dphy.c")


def extract_params(image):
    """Evaluate only the audited, branch-free Thumb get_params function.

    Keep the memset call's clobbers explicit. Unknown instructions, register
    values or writes outside the parameter block are errors, not zero values.
    """
    decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_LITTLE_ENDIAN)
    decoder.detail = True
    pointer = 0x10000000
    registers = {ARM_REG_R0: pointer}
    params = None
    writes = []
    returned = False
    for insn in decoder.disasm(image[GET_PARAMS - VA_BASE:PARAMS_END - VA_BASE],
                               GET_PARAMS):
        op = insn.operands
        mnemonic = insn.mnemonic.removesuffix(".w")
        if mnemonic == "push":
            continue
        if mnemonic in ("mov", "movs", "movw"):
            if op[1].type == ARM_OP_IMM:
                value = op[1].imm
            elif op[1].type == ARM_OP_REG:
                value = registers[op[1].reg]
            else:
                raise ValueError(f"Unexpected move at {insn.address:#x}")
            registers[op[0].reg] = value
        elif mnemonic == "blx":
            if op[0].type != ARM_OP_IMM or op[0].imm != 0x4C4450C0 or params is not None:
                raise ValueError("Unexpected call in get_params")
            by_name = {decoder.reg_name(r): v for r, v in registers.items()}
            if (by_name.get("r0"), by_name.get("r1"), by_name.get("r2")) != (pointer, 0, 1180):
                raise ValueError("Unexpected parameter memset")
            params = bytearray(1180)
            registers = {r: v for r, v in registers.items()
                         if decoder.reg_name(r) not in ("r0", "r1", "r2", "r3", "ip", "lr")}
        elif mnemonic in ("str", "strb"):
            if (params is None or op[1].type != ARM_OP_MEM
                    or op[1].mem.base != ARM_REG_R4 or op[1].mem.index
                    or registers[ARM_REG_R4] != pointer):
                raise ValueError(f"Unexpected parameter destination at {insn.address:#x}")
            offset = op[1].mem.disp
            size = 1 if mnemonic == "strb" else 4
            if not 0 <= offset <= len(params) - size:
                raise ValueError("Out-of-range parameter write")
            value = registers[op[0].reg]
            params[offset:offset + size] = value.to_bytes(size, "little")
            writes.append({"offset": offset, "size": size, "value": value,
                           "instruction_offset": hex(insn.address - VA_BASE)})
        elif mnemonic == "pop":
            returned = True
            break
        else:
            raise ValueError(f"Unexpected instruction at {insn.address:#x}: {insn.mnemonic}")
    if not returned or len(writes) != 66:
        raise ValueError(f"Incomplete get_params extraction ({len(writes)} writes)")
    return params, writes


def extract(image):
    if hashlib.sha256(image).hexdigest() != LK_SHA256:
        raise ValueError("LK hash differs from the audited original firmware")
    name, set_util, get_params = struct.unpack_from("<III", image, DRIVER - VA_BASE)
    if (name, set_util, get_params) != (0x4C48F818, 0x4C440BFD, GET_PARAMS | 1):
        raise ValueError("Unexpected BOE driver table")
    name_offset = name - VA_BASE
    driver_name = image[name_offset:image.index(0, name_offset)].decode("ascii")
    if driver_name != "nt36672c_fhdp_dsi_vdo_dphy_boe_lcm_drv":
        raise ValueError("Unexpected BOE driver name")

    tables = {}
    for name, (va, count) in TABLES.items():
        events = []
        for i in range(count):
            offset = va - VA_BASE + i * 72
            cmd, size = struct.unpack_from("<IB", image, offset)
            event = {"source_offset": hex(offset)}
            if cmd == 0xFFFC:
                event["delay_ms"] = size
            elif cmd == 0xFFFB:
                event["delay_us"] = size
            elif cmd == 0xFFFD:
                event["end"] = True
            elif cmd <= 0xFF and size <= 64:
                event.update(type="dcs" if cmd < 0xB0 else "generic",
                             data=(bytes([cmd]) + image[offset + 5:offset + 5 + size]).hex())
            else:
                raise ValueError(f"Invalid table item at {offset:#x}")
            events.append(event)
        tables[name] = events

    params, writes = extract_params(image)

    def u32(offset):
        return struct.unpack_from("<I", params, offset)[0]

    timing_fields = ("vsa", "vbp", "vfp", "vfp_low_power", "height",
                     "hsa", "hbp", "hfp", "hblank", "width")
    timing = dict(zip(timing_fields, (u32(o) for o in range(428, 468, 4))))
    return {
        "source_lk_sha256": LK_SHA256,
        "va_to_file_subtract": hex(VA_BASE),
        "driver_name": driver_name,
        "driver_table_offset": hex(DRIVER - VA_BASE),
        "get_params_offset": hex(GET_PARAMS - VA_BASE),
        "vendor_boe_source": {"url": VENDOR_PANEL,
                              "sha256": "96e64b79c6e84c36248cdd2fc6c409f567b7175290a29b67b0ccb663437faa6d",
                              "clock_khz": 326420, "max_brightness": 4095,
                              "note": "Corroborating project-20041 BOE source, not the running generic DT."},
        "vendor_dsc_source": {
            "url": "https://github.com/Osilvfe/android_kernel_oppo_mt6853/blob/"
                   + VENDOR_COMMIT + "/drivers/gpu/drm/mediatek/mtk_disp_dsc.c",
            "sha256": "c3bd9117b5356d02472338a93f0153fea18db006875e10328c1f5239a64890f2",
            "note": "RC defaults from the MT6853 encoder, not from get_params."},
        "timing": timing,
        "lanes": u32(384),
        "pll_clock_mhz": u32(556),
        "data_rate_mbps": u32(560),
        "dsc": dict(zip(DSC_FIELDS, (u32(o) for o in range(616, 744, 4)))),
        "parameter_writes": writes,
        "tables": tables,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lk", type=Path)
    args = parser.parse_args()
    try:
        result = extract(args.lk.read_bytes())
    except (ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
