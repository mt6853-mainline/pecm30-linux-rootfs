#!/usr/bin/env python3
"""Check real CONNSYS PMIC helpers against SET/CLR-aware register mocks."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-local-validation"


def function(source, name):
    match = re.search(r"^(?:static )?(?:int|void) " + name + r"\([^;{]*\)\n\{", source, re.M)
    if match is None:
        raise ValueError(f"Cannot find driver helper {name}")
    depth = 1
    cursor = match.end()
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def main():
    source = (ROOT / "linux/drivers/soc/mediatek/mtk-consys.c").read_text()
    constants = source[source.index("#define MT6359P_LDO_VCN33_1_CON0"):
                       source.index("static struct regmap *g_pmic_regmap;")]
    helpers = "\n".join(function(source, name) for name in (
        "mtk_consys_pmic_rc_vote", "mtk_consys_pmic_rc_setup", "mtk_consys_xo_wcn_ctrl",
        "mtk_consys_regulators_enable", "mtk_consys_regulators_disable"))
    initialization = function(source, "mtk_consys_hw_init")
    assert initialization.index("mtk_consys_pmic_rc_setup()") < initialization.index(
        "mtk_consys_adie_power_cycle(consys)")
    resources = initialization.split("\tret = mtk_consys_regulators_enable(consys);", 1)[1]
    resources = "\tret = mtk_consys_regulators_enable(consys);" + resources.split(
        "\n\t/* 4. Turn on clock squarer", 1)[0]
    cleanup = "err_disable_all:" + initialization.split("err_disable_all:", 1)[1]
    resource_helper = ("static int resource_start(struct mtk_consys *consys)\n{\n"
                       "struct device *dev = consys->dev;\n"
                       "void *toprgu = &unmaps;\nint ret;\n" + resources +
                       "\nif (firmware_error) { ret = -EIO; goto err_disable_all; }\n"
                       "return 0;\n" + cleanup)
    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define BIT(position) (1U << (position))
#define EPROBE_DEFER 517
#define pr_info(...) ((void)0)
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define CONSYS_ADIE_MT6635 0x6635
#define dev_err_probe(device, status, ...) ((void)(device), (status))
typedef uint32_t u32;
struct device { int unused; };
struct regulator { int count, voltage; };
struct clk { int count; };
struct mtk_consys {
    struct device *dev;
    unsigned int adie_chipid;
    struct regulator *vcn18, *vcn13, *vcn33_1, *vcn33_2;
    struct clk *ccif_clk, *btif_clk, *apdma_clk;
};
static unsigned int resource_calls, resource_fail_at, unmaps;
static bool firmware_error;
static int resource_transaction(void)
{
    resource_calls++;
    return resource_calls == resource_fail_at ? -EIO : 0;
}
static int regulator_set_voltage(struct regulator *rail, int minimum, int maximum)
{
    int status = resource_transaction();
    assert(minimum == maximum);
    if (!status)
        rail->voltage = minimum;
    return status;
}
static int regulator_enable(struct regulator *rail)
{
    int status = resource_transaction();
    if (!status)
        rail->count++;
    return status;
}
static void regulator_disable(struct regulator *rail)
{
    assert(rail->count > 7);
    rail->count--;
}
static int clk_prepare_enable(struct clk *clock)
{
    if (!clock)
        return 0;
    int status = resource_transaction();
    if (!status)
        clock->count++;
    return status;
}
static void clk_disable_unprepare(struct clk *clock)
{
    if (!clock)
        return;
    assert(clock->count > 7);
    clock->count--;
}
static void iounmap(void *address)
{
    assert(address == &unmaps);
    assert(unmaps++ == 0);
}
struct regmap { unsigned int words[0x2000]; };
static struct regmap registers;
static bool available = true;
static unsigned int calls, fail_at, alias_reads;
static struct regmap *mtk_consys_get_pmic_regmap(void)
{
    return available ? &registers : NULL;
}
static int transaction(void)
{
    calls++;
    return calls == fail_at ? -EIO : 0;
}
static unsigned int alias_base(unsigned int address)
{
    switch (address) {
    case 0x1bea: return 0x1be8;
    case 0x1bec: return 0x1be8;
    case 0x1bf0: return 0x1bee;
    case 0x1bf2: return 0x1bee;
    case 0x1c10: return 0x1c0e;
    case 0x1c12: return 0x1c0e;
    case 0x1c16: return 0x1c14;
    case 0x1c18: return 0x1c14;
    case 0x1c36: return 0x1c34;
    case 0x1c38: return 0x1c34;
    case 0x1c3c: return 0x1c3a;
    case 0x1c3e: return 0x1c3a;
    case 0x078a: return 0x0788;
    case 0x078c: return 0x0788;
    default: return address;
    }
}
static bool clear_alias(unsigned int address)
{
    return address == 0x1bec || address == 0x1bf2 || address == 0x1c12 ||
           address == 0x1c18 || address == 0x1c38 || address == 0x1c3e ||
           address == 0x078c;
}
static int regmap_write(struct regmap *map, unsigned int address, unsigned int value)
{
    int status = transaction();
    if (status)
        return status;
    unsigned int base = alias_base(address);
    assert(base < 0x2000);
    if (base == address)
        map->words[base] = value;
    else if (clear_alias(address))
        map->words[base] &= ~value;
    else
        map->words[base] |= value;
    return 0;
}
static int regmap_read(struct regmap *map, unsigned int address, unsigned int *value)
{
    int status = transaction();
    if (status)
        return status;
    assert(address < 0x2000);
    if (alias_base(address) != address) {
        alias_reads++;
        *value = 0;
    } else {
        *value = map->words[address];
    }
    return 0;
}
static int regmap_update_bits(struct regmap *map, unsigned int address,
                              unsigned int mask, unsigned int value)
{
    int status = transaction();
    if (status)
        return status;
    assert(alias_base(address) == address);
    map->words[address] = (map->words[address] & ~mask) | (value & mask);
    return 0;
}
''' + constants + "\n" + helpers + "\n" + resource_helper + r'''
static void reset(unsigned int seed)
{
    for (unsigned int address = 0; address < 0x2000; address++)
        registers.words[address] = seed;
    calls = fail_at = alias_reads = 0;
    available = true;
    firmware_error = false;
}
static void test_resources(void)
{
    struct regulator rails[4];
    struct clk clocks[3];
    struct mtk_consys consys = {
        .vcn18 = &rails[0], .vcn13 = &rails[1], .vcn33_1 = &rails[2], .vcn33_2 = &rails[3],
        .ccif_clk = &clocks[0], .btif_clk = &clocks[1], .apdma_clk = &clocks[2],
    };
    for (unsigned int secondary = 0; secondary < 2; secondary++) {
        consys.adie_chipid = secondary ? CONSYS_ADIE_MT6635 : 0x6631;
        for (unsigned int optional = 0; optional < 4; optional++) {
            consys.btif_clk = optional & 1 ? &clocks[1] : NULL;
            consys.apdma_clk = optional & 2 ? &clocks[2] : NULL;
            unsigned int total = (secondary ? 8 : 6) + 1 + !!(optional & 1) + !!(optional & 2);
            for (unsigned int failure = 0; failure <= total + 1; failure++) {
                reset(0xffff);
                memset(rails, 0, sizeof(rails));
                for (unsigned int rail = 0; rail < 4; rail++)
                    rails[rail].count = 7;
                for (unsigned int clock = 0; clock < 3; clock++)
                    clocks[clock].count = 7;
                resource_calls = unmaps = 0;
                resource_fail_at = failure <= total ? failure : 0;
                firmware_error = failure == total + 1;
                int status = resource_start(&consys);
                assert(status == (failure ? -EIO : 0));
                assert(unmaps == !!failure);
                assert(resource_calls == (failure && failure <= total ? failure : total));
                if (!failure) {
                    assert(rails[0].voltage == 1800000);
                    assert(rails[1].voltage == (secondary ? 1300000 : 0));
                    assert(rails[2].voltage == 3300000 && rails[3].voltage == 2800000);
                    mtk_consys_regulators_disable(&consys);
                    clk_disable_unprepare(consys.apdma_clk);
                    clk_disable_unprepare(consys.btif_clk);
                    clk_disable_unprepare(consys.ccif_clk);
                }
                for (unsigned int rail = 0; rail < 4; rail++)
                    assert(rails[rail].count == 7);
                for (unsigned int clock = 0; clock < 3; clock++)
                    assert(clocks[clock].count == 7);
            }
        }
    }
    for (unsigned int failure = 1; failure <= 3; failure++) {
        reset(0xffff);
        for (unsigned int rail = 0; rail < 4; rail++)
            rails[rail].count = 7;
        for (unsigned int clock = 0; clock < 3; clock++)
            clocks[clock].count = 7;
        resource_calls = resource_fail_at = unmaps = 0;
        fail_at = failure;
        assert(resource_start(&consys) == -EIO);
        assert(unmaps == 1);
        for (unsigned int rail = 0; rail < 4; rail++)
            assert(rails[rail].count == 7);
    }
}
int main(void)
{
    const unsigned int seeds[] = { 0xffff, 0, 0xa55a, 0x5aa5 };
    const unsigned int enable_regs[] = { 0x1c34, 0x1be8, 0x1c0e };
    const unsigned int config_regs[] = { 0x1c3a, 0x1bee, 0x1c14 };
    const unsigned int control_regs[] = { 0x1c2e, 0x1be2, 0x1c08 };
    const unsigned int votes[] = { 0xf0, 0xf0, 0x90 };
    for (unsigned int pattern = 0; pattern < 4; pattern++) {
        unsigned int seed = seeds[pattern];
        reset(seed);
        assert(mtk_consys_pmic_rc_setup() == 0);
        for (unsigned int rail = 0; rail < 3; rail++) {
            assert(registers.words[enable_regs[rail]] == (seed | votes[rail]));
            assert(registers.words[config_regs[rail]] == (seed & ~votes[rail]));
            assert(registers.words[control_regs[rail]] == (seed & ~BIT(1)));
        }
        assert(alias_reads == 0);
        unsigned int setup_calls = calls;
        for (unsigned int failure = 1; failure <= setup_calls; failure++) {
            reset(seed);
            fail_at = failure;
            assert(mtk_consys_pmic_rc_setup() == -EIO);
            assert(calls == failure);
        }
        for (unsigned int on = 0; on < 2; on++) {
            reset(seed);
            assert(mtk_consys_xo_wcn_ctrl(on) == 0);
            unsigned int expected = seed & ~(BIT(3) | BIT(4) | BIT(5));
            if (on)
                expected |= BIT(5);
            assert(registers.words[0x0788] == expected);
            unsigned int clock_calls = calls;
            for (unsigned int failure = 1; failure <= clock_calls; failure++) {
                reset(seed);
                fail_at = failure;
                assert(mtk_consys_xo_wcn_ctrl(on) == -EIO);
                assert(calls == failure);
            }
        }
    }
    reset(0xffff);
    available = false;
    assert(mtk_consys_pmic_rc_setup() == -EPROBE_DEFER);
    assert(mtk_consys_xo_wcn_ctrl(true) == -EPROBE_DEFER);
    assert(calls == 0);
    test_resources();
    puts("PASS: PMIC aliases/CFG, all I/O failures, XO bits, primary/secondary rail and clock unwind");
    return 0;
}
'''
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="consys-power-", dir=WORK) as directory:
        work = Path(directory)
        (work / "test.c").write_text(code)
        subprocess.run([
            "cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
            str(work / "test.c"), "-o", str(work / "test")], check=True)
        subprocess.run([str(work / "test")], check=True)


if __name__ == "__main__":
    main()
