#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Compare a read-only PECM30 LK display snapshot with audited BOE parameters.

This checks the preserved bootloader configuration, not Linux native DSC
programming. The input JSON maps MMIO address strings to {block, value} records.
"""

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def check(snapshot, stock):
    params = stock["dsc"]
    timing = stock["timing"]
    registers = {int(address, 0): entry["value"] for address, entry in snapshot.items()}
    passed = []

    def expect(address, value, mask=0xFFFFFFFF):
        actual = registers[address]
        if actual & mask != value & mask:
            raise ValueError(f"{address:#x}: {actual:#010x}, expected {value:#010x} mask {mask:#x}")
        passed.append(hex(address))

    width, height = params["pic_width"], params["pic_height"]
    slice_width, slice_height = params["slice_width"], params["slice_height"]
    slice_rows = (height + slice_height - 1) // slice_height
    chunk = params["chunk_size"]
    word_count = chunk * (params["slice_mode"] + 1)
    # Register layout from the MT6853 branch of vendor mtk_disp_dsc.c.
    expected = {
        0x00: 1 << 16 | 1,  # UFOE selected, DSC enabled, bypass/dual-input off.
        0x18: ((width + 2) // 3 - 1) << 16 | width,
        0x1C: (slice_rows * slice_height - 1) << 16 | (height - 1),
        0x20: ((slice_width + 2) // 3 - 1) << 16 | slice_width,
        0x24: (slice_width % 3) << 30 | (slice_rows - 1) << 16 | (slice_height - 1),
        0x28: chunk,
        0x2C: chunk * slice_height,
        0x34: params["dsc_cfg"],
        0x38: 0,  # 1080 compressed bytes already align to the 3-byte output bus.
        0x80: params["dsc_line_buf_depth"] | params["bit_per_channel"] << 4
              | params["bit_per_pixel"] << 8 | params["rct_on"] << 18 | params["bp_enable"] << 19,
        0x84: params["xmit_delay"] | params["dec_delay"] << 16,
        0x88: params["scale_value"] | params["increment_interval"] << 16,
        0x8C: params["decrement_interval"] | params["line_bpg_offset"] << 16,
        0x90: params["nfl_bpg_offset"] | params["slice_bpg_offset"] << 16,
        0x94: params["initial_offset"] | params["final_offset"] << 16,
        0x98: params["flatness_minqp"] | params["flatness_maxqp"] << 8 | params["rc_model_size"] << 16,
        0x9C: params["rc_edge_factor"] | params["rc_quant_incr_limit0"] << 8
              | params["rc_quant_incr_limit1"] << 16
              | params["rc_tgt_offset_hi"] << 24 | params["rc_tgt_offset_lo"] << 28,
    }
    rc_registers = (0x382A1C0E, 0x69625446, 0x7B797770, 0x00007E7D,
                    0x00800880, 0xF8C100A1, 0xE8E3F0E3, 0xE103E0E3,
                    0xD943E123, 0xD185D965, 0xD1A7D1A5, 0x0000D1ED)
    expected.update({0xA0 + i * 4: value for i, value in enumerate(rc_registers)})
    for offset, value in expected.items():
        expect(0x14012000 + offset, value, 0x1001D if offset == 0 else 0xFFFFFFFF)
    expect(0x14012030, params["slice_mode"] | params["rgb_swap"] << 2, 5)
    expect(0x14012200, 0x20, 0x60)  # DSC 1.1 version field.

    expect(0x14013014, 1, 3)  # Video sync-pulse mode.
    expect(0x14013018, 0x3C, 0x3C)  # Four lanes.
    expect(0x1401301C, 5 << 16 | word_count, 0x77FFF)
    expect(0x14013038, height << 16 | (word_count + 2) // 3)
    for offset, key in ((0x20, "vsa"), (0x24, "vbp"), (0x28, "vfp"), (0x2C, "height")):
        expect(0x14013000 + offset, timing[key])

    expect(0x1400502C, 2, 0xF)
    expect(0x14005058, height << 16 | width)
    expect(0x14005064, width * 4, 0xFFFF)
    expect(0x14005F60, 0x7AC06000)
    mfg_mask = (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 7)
    for address in (0x1000616C, 0x10006170):
        expect(address, 1 << 20, mfg_mask | (1 << 20))

    return {
        "checked_registers": len(passed),
        "scope": "Preserved LK scanout; Linux native BOE initialization/DSC was not exercised.",
        "dsc_enabled": True,
        "pic_size": [width, height],
        "slice_size": [slice_width, slice_height],
        "compressed_bytes_per_line": word_count,
        "dsi_size_bus_width": (word_count + 2) // 3,
        "dsc_mode_observed": hex(registers[0x14012030]),
        "dsi_horizontal_word_counts": [registers[0x14013000 + o] for o in (0x50, 0x54, 0x58)],
        "dsi_psctrl_observed": hex(registers[0x1401301C]),
        "addresses_checked": passed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--stock", type=Path, default=ROOT / "docs/hardware/pecm30-boe-nt36672c-stock.json")
    args = parser.parse_args()
    result = check(json.loads(args.snapshot.read_text()), json.loads(args.stock.read_text()))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
