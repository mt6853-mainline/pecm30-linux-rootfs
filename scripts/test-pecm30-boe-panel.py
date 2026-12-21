#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Compile actual BOE panel functions and compare bus I/O with audited firmware.

Checks rail order, physical reset levels, every init-write failure, supply
rollback, backlight encoding/error handling, sleep failures, mode and DSC data.
Requires a host C compiler and python-capstone. Does not access the device.
"""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def declaration(source, marker):
    start = source.index(marker)
    opening = source.index("{", start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    if source[end:end + 1] == ";":
        end += 1
    return source[start:end] + "\n"


def main():
    spec = importlib.util.spec_from_file_location("extract_boe", ROOT / "scripts/extract-pecm30-boe-panel.py")
    extractor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extractor)
    image = (ROOT / "docs/firmware/PECM30/lk/lk.img").read_bytes()
    stock = extractor.extract(image)
    saved = json.loads((ROOT / "docs/hardware/pecm30-boe-nt36672c-stock.json").read_text())
    assert stock == saved, "Saved extraction differs from original firmware"
    try:
        extractor.extract(bytes([image[0] ^ 1]) + image[1:])
    except ValueError:
        pass
    else:
        raise AssertionError("Extractor accepted a changed firmware")

    source = (ROOT / "linux/drivers/gpu/drm/panel/panel-boe-nt36672c.c").read_text()
    dsc_header = (ROOT / "linux/include/drm/display/drm_dsc.h").read_text()
    structs = (declaration(dsc_header, "struct drm_dsc_rc_range_parameters {")
               + declaration(dsc_header, "struct drm_dsc_config {"))
    body = source[source.index("struct boe_nt36672c {"):source.index("static int boe_nt36672c_get_modes(")]
    body += declaration(source, "static int boe_nt36672c_backlight_update(")
    fields = {
        "dsc_line_buf_depth": "line_buf_depth", "bit_per_channel": "bits_per_component",
        "rct_on": "convert_rgb", "slice_width": "slice_width", "slice_height": "slice_height",
        "pic_width": "pic_width", "pic_height": "pic_height", "bit_per_pixel": "bits_per_pixel",
        "bp_enable": "block_pred_enable", "xmit_delay": "initial_xmit_delay",
        "dec_delay": "initial_dec_delay", "scale_value": "initial_scale_value",
        "increment_interval": "scale_increment_interval", "decrement_interval": "scale_decrement_interval",
        "line_bpg_offset": "first_line_bpg_offset", "nfl_bpg_offset": "nfl_bpg_offset",
        "slice_bpg_offset": "slice_bpg_offset", "initial_offset": "initial_offset",
        "final_offset": "final_offset", "flatness_minqp": "flatness_min_qp",
        "flatness_maxqp": "flatness_max_qp", "rc_model_size": "rc_model_size",
        "rc_edge_factor": "rc_edge_factor", "rc_quant_incr_limit0": "rc_quant_incr_limit0",
        "rc_quant_incr_limit1": "rc_quant_incr_limit1", "rc_tgt_offset_hi": "rc_tgt_offset_high",
        "rc_tgt_offset_lo": "rc_tgt_offset_low", "chunk_size": "slice_chunk_size",
    }
    mode_fields = ("clock", "hdisplay", "hsync_start", "hsync_end", "htotal",
                   "vdisplay", "vsync_start", "vsync_end", "vtotal")
    # Read values from the compiled C objects, not a second Python copy of them.
    output_fields = {k: f"boe_nt36672c_dsc.{v}" for k, v in fields.items()}
    output_fields.update({"ver": "boe_nt36672c_dsc.dsc_version_major * 16 + boe_nt36672c_dsc.dsc_version_minor",
                          "slice_count": "boe_nt36672c_dsc.slice_count"})
    output_fields.update({"mode_" + k: f"boe_nt36672c_mode.{k}" for k in mode_fields})
    output_fields.update({"mode_90_" + k: f"boe_nt36672c_mode_90.{k}" for k in mode_fields})
    body += 'static void print_dsc_and_mode(void) {\n'
    for k, expr in output_fields.items():
        body += f'printf(",\\\"{k}\\\":%u", (unsigned int)({expr}));\n'
    body += 'printf(",\\\"rc_words\\\":[");\n'
    body += '''for (unsigned int i = 0; i < 15; i++) {
        const struct drm_dsc_rc_range_parameters *r = &boe_nt36672c_dsc.rc_range_params[i];
        printf("%s%u", i ? "," : "", r->range_min_qp | (r->range_max_qp << 5) | (r->range_bpg_offset << 10));
    }
    printf("]");
    printf(",\\"rc_thresholds\\":[");
    for (unsigned int i = 0; i < 14; i++)
        printf("%s%u", i ? "," : "", boe_nt36672c_dsc.rc_buf_thresh[i]);
    printf("]");
}
'''
    with tempfile.TemporaryDirectory(prefix="pecm30-boe-test-") as directory:
        temporary = Path(directory)
        (temporary / "panel-body.inc").write_text("#define DSC_NUM_BUF_RANGES 15\n" + structs + body)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", directory,
                        str(ROOT / "scripts/tests/pecm30-boe-panel.c"), "-o", str(temporary / "panel-test")], check=True)
        actual = json.loads(subprocess.check_output([str(temporary / "panel-test")]))

    def events(name):
        return [{k: v for k, v in e.items() if k != "source_offset"}
                for e in stock["tables"][name]]

    assert actual["init"] == events("init"), "Initialization differs from BOE LK"
    assert actual["suspend"] == events("suspend"), "Sleep sequence differs from BOE LK"
    for level, entry in zip((0, 512, 4095), actual["brightness"]):
        assert entry["writes"] == [{"type": "generic", "data": "ff10"},
                                   {"type": "generic", "data": "fb01"},
                                   {"type": "dcs", "data": "51" + level.to_bytes(2, "big").hex()}]
    for key in fields.keys() | {"ver"}:
        assert actual[key] == stock["dsc"][key], f"Wrong DSC {key}"
    assert actual["slice_count"] == stock["dsc"]["slice_mode"] + 1
    timing = stock["timing"]
    expected_mode = (stock["vendor_boe_source"]["clock_khz"], 1080, 1436, 1458, 1480,
                     2400, 3675, 3685, 3695)
    assert tuple(actual["mode_" + k] for k in mode_fields) == expected_mode
    assert actual["mode_vsync_start"] - actual["mode_vdisplay"] == timing["vfp"]
    # Project-20041 BOE vendor performance_mode: identical clock/DSC, VFP 48.
    expected_90 = (326420, 1080, 1436, 1458, 1480, 2400, 2448, 2458, 2468)
    assert tuple(actual["mode_90_" + k] for k in mode_fields) == expected_90
    # MT6853 vendor mtk_disp_dsc.c default PPS12..19 words, lower half first.
    rc_registers = (0x00800880, 0xF8C100A1, 0xE8E3F0E3, 0xE103E0E3,
                    0xD943E123, 0xD185D965, 0xD1A7D1A5, 0x0000D1ED)
    rc_words = [half for word in rc_registers for half in (word & 0xFFFF, word >> 16)][:15]
    assert actual["rc_words"] == rc_words
    thresholds = bytes.fromhex("0e1c2a38465462697077797b7d7e")
    assert actual["rc_thresholds"] == list(thresholds)
    print(f"PASS: {len(actual['init'])} BOE LK init events, sleep sequence, reset and rail order")
    print(f"PASS: {actual['init_failures_tested']} init-write failures, 3 supply-enable failures, sleep failures")
    print("PASS: 12-bit backlight endpoints, unprepared writes and page/write errors")
    print("PASS: failed DCS status read and 4 invalid power modes unwind rails and block brightness")
    print("PASS: BOE 60/90 Hz modes, 29 DSC fields, 15 RC ranges, 14 thresholds and firmware hash rejection")


if __name__ == "__main__":
    main()
