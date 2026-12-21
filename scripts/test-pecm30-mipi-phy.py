#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Run the MT6853 PHY callbacks with MMIO tracing and undefined-behavior checks."""

from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    driver = (ROOT / "linux/drivers/phy/mediatek/phy-mtk-mipi-dsi-mt6853.c").read_text()
    source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define __iomem
#define BIT(n) (1U << (n))
#define GENMASK(h,l) ((~0U >> (31-(h))) & (~0U << (l)))
#define clamp_val(x,l,h) ((x)<(l)?(l):((x)>(h)?(h):(x)))
#define div_u64(n,d) ((n)/(d))
#define dev_info(dev, ...) ((void)0)
struct clk_hw { int unused; };
struct clk_rate_request { unsigned long rate; };
struct clk_ops {
    int (*prepare)(struct clk_hw *);
    void (*unprepare)(struct clk_hw *);
    int (*determine_rate)(struct clk_hw *, struct clk_rate_request *);
    int (*set_rate)(struct clk_hw *, unsigned long, unsigned long);
    unsigned long (*recalc_rate)(struct clk_hw *, unsigned long);
};
struct phy { void *data; };
struct mtk_mipi_tx { void *regs; u32 data_rate; struct clk_hw pll_hw; };
struct mtk_mipitx_data {
    const struct clk_ops *mipi_tx_clk_ops;
    void (*mipi_tx_enable_signal)(struct phy *);
    void (*mipi_tx_disable_signal)(struct phy *);
};
static u32 memory[1024];
static unsigned int writes;
static struct mtk_mipi_tx tx = { .regs = memory };
static struct mtk_mipi_tx *mtk_mipi_tx_from_clk_hw(struct clk_hw *hw) { return &tx; }
static void *phy_get_drvdata(struct phy *phy) { return phy->data; }
static void writel(u32 value, void *address) {
    assert(address >= (void *)memory && address < (void *)(memory + 1024));
    *(u32 *)address = value; writes++;
}
static void mtk_phy_update_bits(void *a, u32 mask, u32 value) {
    writel((*(u32 *)a & ~mask) | (value & mask), a);
}
#define mtk_phy_update_field(a,m,v) mtk_phy_update_bits(a,m,(v)<<__builtin_ctz(m))
static void mtk_phy_set_bits(void *a, u32 v) { mtk_phy_update_bits(a,v,v); }
static void mtk_phy_clear_bits(void *a, u32 v) { mtk_phy_update_bits(a,v,0); }
static void usleep_range(unsigned int min, unsigned int max) { assert(min <= max); }
static int mtk_mipi_tx_pll_set_rate(struct clk_hw *hw, unsigned long rate,
                                   unsigned long parent) { tx.data_rate=rate; return 0; }
static unsigned long mtk_mipi_tx_pll_recalc_rate(struct clk_hw *hw,
                                               unsigned long parent) { return tx.data_rate; }
'''
    source += re.sub(r'^#include[^\n]*\n', '', driver, flags=re.M)
    source += r'''
int main(void) {
    const unsigned int rates[] = {125, 250, 251, 499, 500, 999, 1000, 1107, 1600};
    struct phy phy = { .data = &tx };
    for (unsigned int n = 0; n < sizeof(rates)/sizeof(rates[0]); n++) {
        for (unsigned int i = 0; i < 1024; i++) memory[i] = 0xa5a50000 | i;
        tx.data_rate = rates[n] * 1000000;
        assert(!mt6853_mipi_tx_pll_prepare(&tx.pll_hw));
        unsigned int divider = 1U << ((memory[0x30/4] >> 8) & 7);
        u64 recovered = (u64)memory[0x2c/4] * 26000000 / divider >> 24;
        assert(recovered <= tx.data_rate && tx.data_rate - recovered <= 1);
        if (rates[n] == 1107) {
            assert(memory[0x2c/4] == 0x55276276);
            assert(divider == 2);
        }
        assert(memory[0xc/4] == 0x3fff0080);
        assert(memory[0x3c/4] == 0x00ff12e0);
        assert((memory[0x28/4] & 3) == 1);
        assert(memory[0x30/4] & BIT(4));
        assert(memory[0x60/4] & 1);
        mt6853_mipi_tx_enable_signal(&phy);
        for (unsigned int lane = 0; lane < 5; lane++) {
            assert(!(memory[(0x144 + lane * 0x100)/4] & 1));
            /* Bootloader calibration, including DEM code, survives power-up. */
            for (unsigned int o = 0x100; o <= 0x124; o += 4) {
                unsigned int index = (o + lane * 0x100)/4;
                assert(memory[index] == (0xa5a50000 | index));
            }
            assert(memory[(0x1c8 + lane * 0x100)/4] ==
                   (0xa5a50000 | ((0x1c8 + lane * 0x100)/4)));
            assert(memory[(0x1cc + lane * 0x100)/4] ==
                   (0xa5a50000 | ((0x1cc + lane * 0x100)/4)));
        }
        mt6853_mipi_tx_disable_signal(&phy);
        mt6853_mipi_tx_pll_unprepare(&tx.pll_hw);
        assert((memory[0x28/4] & 3) == 2);
        assert(!(memory[0x30/4] & BIT(4)));
        assert(!(memory[0x60/4] & 1));
        assert(memory[0xc/4] == 0x3fff0100);
    }
    unsigned int before = writes;
    tx.data_rate = 124999999;
    assert(mt6853_mipi_tx_pll_prepare(&tx.pll_hw) == -EINVAL);
    tx.data_rate = 1600000001;
    assert(mt6853_mipi_tx_pll_prepare(&tx.pll_hw) == -EINVAL);
    assert(writes == before);
    puts("PASS: PHY PLL frequency at 9 divider boundaries, BOE 1107 Mbps PCW, power-off, and retained trims");
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="pecm30-phy-test-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(source)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-fsanitize=undefined,bounds",
                        "-fno-sanitize-recover=all", str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True)


if __name__ == "__main__":
    main()
