#!/usr/bin/env python3
"""Exercise the production MediaTek GPU rail coupler without hardware access."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    match = re.search(r"^static int " + name + r"\([^;{]*\)\n\{", source, re.M)
    depth = 1
    cursor = match.end()
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def main():
    source = (ROOT / "linux/drivers/soc/mediatek/mtk-regulator-coupler.c").read_text()
    domains = (ROOT / "linux/drivers/pmdomain/mediatek/mt6853-pm-domains.h").read_text()
    for domain in ("MFG0", "MFG1"):
        definition = domains.split(f"[MT6853_POWER_DOMAIN_{domain}] = {{", 1)[1]
        capabilities = re.search(r"\.caps = ([^,]+),", definition).group(1)
        assert "MTK_SCPD_DOMAIN_SUPPLY" in capabilities
        assert "MTK_SCPD_KEEP_DEFAULT_OFF" in capabilities
    prefix = r'''
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#define max(first, second) ((first) > (second) ? (first) : (second))
#define min(first, second) ((first) < (second) ? (first) : (second))
#define pr_debug(...) ((void)0)
#define to_mediatek_coupler(pointer) ((struct mediatek_regulator_coupler *)(pointer))
typedef int suspend_state_t;
struct regulator_coupler { int unused; };
struct constraints { int max_spread[1], min_uV, max_uV; };
struct regulator_dev {
    const char *name;
    struct constraints *constraints;
    struct { int n_coupled; } coupling_desc;
    int use_count;
};
struct mediatek_regulator_coupler {
    struct regulator_coupler coupler;
    struct regulator_dev *vsram_rdev;
};
static bool matching_soc;
static int core_voltage, consumer_minimum, failure_step, step;
static int sram_minimum, sram_maximum, balance_calls;
static const char *rdev_get_name(struct regulator_dev *device) { return device->name; }
static bool of_machine_is_compatible(const char *compatible)
{
    assert(strcmp(compatible, "mediatek,mt6853") == 0);
    return matching_soc;
}
static int regulator_check_consumers(struct regulator_dev *device, int *minimum,
                                     int *maximum, suspend_state_t state)
{
    assert(device && state == 0 && *maximum == INT_MAX);
    *minimum = consumer_minimum;
    return ++step == failure_step ? -EIO : 0;
}
static int regulator_get_voltage_rdev(struct regulator_dev *device)
{
    assert(device);
    return ++step == failure_step ? -EIO : core_voltage;
}
static int regulator_check_voltage(struct regulator_dev *device, int *minimum, int *maximum)
{
    assert(device && *minimum >= 650000 && *minimum <= 825000 && *maximum == INT_MAX);
    return ++step == failure_step ? -EIO : 0;
}
static int regulator_set_voltage_rdev(struct regulator_dev *device, int minimum,
                                      int maximum, suspend_state_t state)
{
    assert(device && state == 0);
    sram_minimum = minimum;
    sram_maximum = maximum;
    return ++step == failure_step ? -EIO : 0;
}
static int regulator_do_balance_voltage(struct regulator_dev *device,
                                        suspend_state_t state, bool force)
{
    assert(device && state == 0 && force);
    balance_calls++;
    return ++step == failure_step ? -EIO : 0;
}
'''
    checks = r'''
int main(void)
{
    struct constraints core_limits = { .max_spread = {6250}, .min_uV = 400000, .max_uV = 1193750 };
    struct constraints sram_limits = { .max_spread = {6250}, .min_uV = 750000, .max_uV = 831250 };
    struct regulator_dev core = { .name = "vproc1", .constraints = &core_limits, .coupling_desc = {2} };
    struct regulator_dev sram = { .name = "vsram_md", .constraints = &sram_limits, .coupling_desc = {2} };
    struct mediatek_regulator_coupler coupler = {0};
    assert(mediatek_regulator_attach(&coupler.coupler, &core) == 1);
    matching_soc = true;
    assert(mediatek_regulator_attach(&coupler.coupler, &core) == 0);
    core.name = "vproc2";
    assert(mediatek_regulator_attach(&coupler.coupler, &core) == 1);
    core.name = "vgpu";
    matching_soc = false;
    assert(mediatek_regulator_attach(&coupler.coupler, &core) == 0);
    assert(mediatek_regulator_attach(&coupler.coupler, &sram) == 0);
    assert(mediatek_regulator_attach(&coupler.coupler, &sram) == -EINVAL);
    core.coupling_desc.n_coupled = 3;
    assert(mediatek_regulator_attach(&coupler.coupler, &core) == 1);
    core.coupling_desc.n_coupled = 2;
    const int voltages[] = {650000, 675000, 700000, 725000, 750000, 775000, 800000, 825000};
    for (unsigned int index = 0; index < sizeof(voltages) / sizeof(voltages[0]); index++) {
        step = balance_calls = 0;
        consumer_minimum = voltages[index];
        assert(mediatek_regulator_balance_voltage(&coupler.coupler, &core, 0) == 0);
        assert(balance_calls == 1);
        assert(sram_minimum == max(750000, consumer_minimum + 6250));
        assert(sram_maximum == min(831250, sram_minimum + 6250));
        for (unsigned int previous = 0; previous < sizeof(voltages) / sizeof(voltages[0]); previous++) {
            assert(sram_minimum - voltages[previous] >= -100000);
            assert(sram_maximum - voltages[previous] <= 300000);
        }
    }
    consumer_minimum = 0;
    core_voltage = 700000;
    step = 0;
    assert(mediatek_regulator_balance_voltage(&coupler.coupler, &core, 0) == 0);
    for (failure_step = 1; failure_step <= 5; failure_step++) {
        step = 0;
        assert(mediatek_regulator_balance_voltage(&coupler.coupler, &core, 0) == -EIO);
        assert(step == failure_step);
    }
    failure_step = step = 0;
    sram.use_count = 1;
    assert(mediatek_regulator_balance_voltage(&coupler.coupler, &sram, 0) == -EPERM);
    assert(step == 0);
    sram.use_count = 0;
    assert(mediatek_regulator_balance_voltage(&coupler.coupler, &sram, 0) == 0);
    puts("PASS: SoC/name gates, all GPU OPP rail transitions, SRAM ownership and error propagation");
    return 0;
}
'''
    work = ROOT / "out/pecm30-gpu-supply-validation"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        program = Path(directory) / "coupler.c"
        executable = Path(directory) / "coupler-test"
        program.write_text(prefix + "\n".join(function(source, name) for name in (
            "mediatek_regulator_balance_voltage", "mediatek_regulator_attach")) + checks)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        str(program), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
