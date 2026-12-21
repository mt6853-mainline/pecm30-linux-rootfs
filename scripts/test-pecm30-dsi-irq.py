#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Reproduce a permanently BUSY video engine against the actual DSI IRQ handler."""

from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = (ROOT / "linux/drivers/gpu/drm/mediatek/mtk_dsi.c").read_text()
    begin = source.index("static irqreturn_t mtk_dsi_irq(")
    end = source.index("\nstatic ", begin + 1)
    handler = source[begin:end]
    def function(name):
        begin = source.index("static ", source.index(name) - 20)
        return source[begin:source.index("\n}", begin) + 2] + "\n"

    quiesce = "".join(function(name) for name in (
        "mtk_dsi_reset_engine(", "mtk_dsi_stop(", "mtk_dsi_set_cmd_mode(",
        "mtk_dsi_quiesce_bootloader("))
    test = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
typedef uint32_t u32;
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define DSI_INTSTA 0x0c
#define DSI_RACK 0x84
#define RACK 1
#define DSI_BUSY (1U << 31)
#define DSI_CON_CTRL 0x10
#define DSI_EN 2
#define DSI_RESET 1
#define DPHY_RESET 4
#define DSI_START 0
#define DSI_INTEN 8
#define DSI_MODE_CTRL 0x14
#define CMD_MODE 0
#define BYPASS_SHADOW 2
#define dev_dbg(dev, ...) ((void)0)
#define LPRX_RD_RDY_INT_FLAG 1
#define CMD_DONE_INT_FLAG 2
#define VM_DONE_INT_FLAG 8
struct data { bool reset_bootloader_mode; int reg_shadow_dbg_off; };
struct mtk_dsi {
    void *regs;
    struct data *driver_data;
    int irq_wait_queue;
    void *engine_clk, *digital_clk;
};
static u32 memory[256], irq_data;
static unsigned int reads, racks, wakes;
static unsigned int reset_calls, active_clocks, drain_reads;
static bool legacy, drain_test, drain_timeout;
static u32 readl(void *address) {
    reads++;
    assert(reads < 500);
    if (drain_test && address == (void *)memory + DSI_INTSTA &&
        memory[DSI_MODE_CTRL/4] == CMD_MODE && !drain_timeout && ++drain_reads > 2)
        *(u32 *)address = VM_DONE_INT_FLAG;
    u32 value = *(u32 *)address;
    return legacy && reads > 3 ? value & ~DSI_BUSY : value;
}
static void mtk_dsi_mask(struct mtk_dsi *dsi, u32 offset, u32 mask, u32 value) {
    if (offset == DSI_RACK) racks++;
    if (offset == DSI_CON_CTRL && value & DSI_RESET) reset_calls++;
    u32 *reg = (u32 *)(dsi->regs + offset);
    *reg = (*reg & ~mask) | (value & mask);
}
static void mtk_dsi_irq_data_set(struct mtk_dsi *dsi, u32 status) { irq_data |= status; }
static void wake_up_interruptible(int *queue) { wakes++; }
static void writel(u32 value, void *address) {
    if (address == (void *)memory + DSI_INTSTA)
        value = (value & ~DSI_BUSY) | (*(u32 *)address & DSI_BUSY);
    *(u32 *)address = value;
}
static int clk_prepare_enable(void *clk) { active_clocks++; return 0; }
static void clk_disable_unprepare(void *clk) {
    assert(active_clocks);
    assert(drain_timeout || !(memory[DSI_INTSTA/4] & DSI_BUSY));
    active_clocks--;
}
#define readl_poll_timeout(address, value, condition, delay, timeout) ({ \
    int result = -ETIMEDOUT; \
    for (int i = 0; i < 10; i++) { \
        value = readl(address); \
        if (condition) { result = 0; break; } \
    } \
    result; \
})
'''
    test += quiesce
    test += handler
    test += r'''
int main(void) {
    struct data data = { .reset_bootloader_mode = true, .reg_shadow_dbg_off = 0x190 };
    struct mtk_dsi dsi = { .regs = memory, .driver_data = &data };
    memory[DSI_INTSTA/4] = DSI_BUSY | CMD_DONE_INT_FLAG | VM_DONE_INT_FLAG;
    assert(mtk_dsi_irq(0, &dsi) == IRQ_HANDLED);
    assert(reads == 1 && racks == 0 && wakes == 1);
    assert(irq_data == (CMD_DONE_INT_FLAG | VM_DONE_INT_FLAG));
    assert(memory[DSI_INTSTA/4] == DSI_BUSY);
    memory[DSI_INTSTA/4] |= LPRX_RD_RDY_INT_FLAG;
    assert(mtk_dsi_irq(0, &dsi) == IRQ_HANDLED);
    assert(reads == 2 && racks == 1 && wakes == 2);
    assert(irq_data & LPRX_RD_RDY_INT_FLAG);
    assert(memory[DSI_INTSTA/4] == DSI_BUSY);
    data.reset_bootloader_mode = false;
    legacy = true;
    reads = racks = wakes = 0;
    memory[DSI_INTSTA/4] |= CMD_DONE_INT_FLAG;
    assert(mtk_dsi_irq(0, &dsi) == IRQ_HANDLED);
    assert(reads == 4 && racks == 3 && wakes == 1);
    legacy = false;
    drain_test = true;
    reads = 0;
    memory[DSI_MODE_CTRL/4] = 1;
    memory[DSI_INTSTA/4] = DSI_BUSY;
    assert(!mtk_dsi_quiesce_bootloader(&dsi));
    assert(drain_reads == 3 && active_clocks == 0 && reset_calls == 1);
    assert(memory[DSI_MODE_CTRL/4] == CMD_MODE);
    assert(memory[DSI_INTEN/4] == 0);
    drain_timeout = true;
    memory[DSI_MODE_CTRL/4] = 1;
    memory[DSI_INTSTA/4] = DSI_BUSY;
    assert(mtk_dsi_quiesce_bootloader(&dsi) == -ETIMEDOUT);
    assert(active_clocks == 0 && reset_calls == 1);
    puts("PASS: permanent-BUSY IRQ returns; LK frame drains before clocks stop; timeout unwinds clocks");
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="pecm30-dsi-irq-") as directory:
        path = Path(directory)
        (path / "test.c").write_text(test)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-fsanitize=undefined,bounds",
                        "-fno-sanitize-recover=all", str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True, timeout=2)


if __name__ == "__main__":
    main()
