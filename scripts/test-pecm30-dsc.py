#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Execute the actual DSC register builder and compare with the device snapshot."""

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    spec = importlib.util.spec_from_file_location("boe_test", ROOT / "scripts/test-pecm30-boe-panel.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    declaration = helper.declaration
    header = (ROOT / "linux/include/drm/display/drm_dsc.h").read_text()
    regs_header = (ROOT / "linux/drivers/gpu/drm/mediatek/mtk_disp_dsc.h").read_text()
    panel = (ROOT / "linux/drivers/gpu/drm/panel/panel-boe-nt36672c.c").read_text()
    builder = (ROOT / "linux/drivers/gpu/drm/mediatek/mtk_disp_dsc.c").read_text()
    source = '''#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define DSC_NUM_BUF_RANGES 15
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define BIT(n) (1U << (n))
'''
    source += declaration(header, "struct drm_dsc_rc_range_parameters {")
    source += declaration(header, "struct drm_dsc_config {")
    source += declaration(regs_header, "struct mtk_dsc_regs {")
    source += declaration(panel, "static const struct drm_dsc_config boe_nt36672c_dsc = {")
    source += re.sub(r"^#include[^\n]*\n", "", builder, flags=re.M)
    source += '''
int main(void) {
    struct mtk_dsc_regs regs;
    struct drm_dsc_config config = boe_nt36672c_dsc;
    assert(!mtk_dsc_build_regs(&config, &regs));
    const u32 offsets[] = { 0x18, 0x1c, 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34, 0x38 };
    const u32 values[] = { regs.pic_w, regs.pic_h, regs.slice_w, regs.slice_h,
        regs.chunk_size, regs.buf_size, regs.mode, regs.cfg, regs.pad };
    printf("{");
    for (unsigned int i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++)
        printf("%s\\"0x%x\\":%u", i ? "," : "", offsets[i], values[i]);
    for (unsigned int i = 0; i < 20; i++)
        printf(",\\"0x%x\\":%u", 0x80 + i * 4, regs.pps[i]);
    printf("}\\n");
    assert(mtk_dsc_build_regs(NULL, &regs) == -EINVAL);
#define BAD(field, value) do { \
    config = boe_nt36672c_dsc; config.field = value; \
    assert(mtk_dsc_build_regs(&config, &regs) == -EINVAL); \
} while (0)
    BAD(slice_width, 0); BAD(slice_height, 0); BAD(pic_height, 2401);
    BAD(slice_count, 3); BAD(pic_width, 1081); BAD(slice_chunk_size, 539);
    BAD(bits_per_pixel, 7 << 4); BAD(bits_per_component, 10);
    BAD(dsc_version_minor, 2); BAD(convert_rgb, false); BAD(simple_422, true);
    BAD(initial_xmit_delay, 1024); BAD(initial_scale_value, 64);
    BAD(scale_decrement_interval, 4096); BAD(rc_buf_thresh[0], 256);
    BAD(rc_range_params[0].range_min_qp, 32);
    BAD(rc_range_params[0].range_max_qp, 32);
    BAD(rc_range_params[0].range_bpg_offset, 64);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="pecm30-dsc-test-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(source)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        str(path / "test.c"), "-o", str(path / "test")], check=True)
        actual = json.loads(subprocess.check_output([str(path / "test")]))
    snapshot = json.loads((ROOT / "out/device-tests/20261103-boe/ram-01/display-registers.json").read_text())
    for offset, value in actual.items():
        address = hex(0x14012000 + int(offset, 16))
        expected = snapshot[address]["value"]
        mask = 0xFFFF if offset == "0x30" else 0xFFFFFFFF
        assert value & mask == expected & mask, (offset, hex(value), hex(expected))
    print(f"PASS: actual encoder builder matches {len(actual)} live BOE DSC registers")
    print("PASS: invalid DSC geometry/format/range parameters rejected, UBSan/bounds clean")


if __name__ == "__main__":
    main()
