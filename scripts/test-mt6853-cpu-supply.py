#!/usr/bin/env python3
"""Compile the candidate CPU rail coupler and exhaustively check intermediate voltages."""

from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    source = (ROOT / "linux/drivers/soc/mediatek/mt6853-cpu-regulator-coupler.c").read_text()
    source = "\n".join(line for line in source.splitlines() if not line.startswith("#include"))
    kconfig = (ROOT / "linux/drivers/soc/mediatek/Kconfig").read_text()
    option = kconfig.split("config MTK_MT6853_CPU_COUPLER\n", 1)[1].split("\nconfig ", 1)[0]
    assert "default" not in option
    makefile = (ROOT / "linux/drivers/soc/mediatek/Makefile").read_text()
    assert makefile.index("mtk-regulator-coupler.o") < makefile.index("mt6853-cpu-regulator-coupler.o")
    prefix = r'''
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define __init
#define arch_initcall(function)
#define MODULE_DESCRIPTION(text)
#define MODULE_LICENSE(text)
#define PM_SUSPEND_ON 0
#define ARRAY_SIZE(array) ((int)(sizeof(array) / sizeof((array)[0])))
#define container_of(pointer, type, member) ((type *)((char *)(pointer) - offsetof(type, member)))
#define min(first, second) ((first) < (second) ? (first) : (second))
#define max(first, second) ((first) > (second) ? (first) : (second))
#define clamp(value, lower, upper) min(max(value, lower), upper)
#define roundup(value, step) (((value) + (step) - 1) / (step) * (step))
#define DIV_ROUND_UP(value, step) (((value) + (step) - 1) / (step))
typedef int suspend_state_t;
struct regulator_dev;
struct regulator_coupler {
    int (*attach_regulator)(struct regulator_coupler *, struct regulator_dev *);
    int (*detach_regulator)(struct regulator_coupler *, struct regulator_dev *);
    int (*balance_voltage)(struct regulator_coupler *, struct regulator_dev *, suspend_state_t);
};
struct constraints { int min_uV, max_uV, max_spread[1]; };
struct regulator_dev {
    const char *name;
    struct constraints *constraints;
    struct { int n_coupled, n_resolved; struct regulator_dev **coupled_rdevs; } coupling_desc;
    int voltage;
    int consumer_minimum[3], consumer_maximum[3];
};
static struct constraints core_limits, sram_limits;
static struct regulator_dev core, sram, other;
static struct regulator_dev *core_peers[2], *sram_peers[2];
static int calls, fail_call, writes, drop_write, registrations;
static bool matching_soc = true, apply_failed_write;
static bool settled = true;
static unsigned int required_delay;
static unsigned long transitions;
static bool safe_pair(int core_voltage, int sram_voltage)
{
    return core_voltage >= 600000 && core_voltage <= 1000000 &&
           sram_voltage >= 750000 && sram_voltage <= 1000000 &&
           sram_voltage >= min(core_voltage + 100000, 1000000) &&
           sram_voltage - core_voltage <= 250000;
}
static bool failing(void) { return ++calls == fail_call; }
static const char *rdev_get_name(struct regulator_dev *device) { return device->name; }
static bool of_machine_is_compatible(const char *compatible)
{
    assert(strcmp(compatible, "mediatek,mt6853") == 0);
    return matching_soc;
}
static int regulator_coupler_register(struct regulator_coupler *coupler)
{
    assert(coupler->balance_voltage && coupler->attach_regulator && coupler->detach_regulator);
    registrations++;
    return 0;
}
static int regulator_get_voltage_rdev(struct regulator_dev *device)
{
    assert(device == &core || device == &sram);
    assert(settled);
    return failing() ? -EIO : device->voltage;
}
static int regulator_check_consumers(struct regulator_dev *device, int *lower,
                                     int *upper, suspend_state_t state)
{
    assert(state == PM_SUSPEND_ON);
    if (failing())
        return -EIO;
    for (unsigned int consumer = 0; consumer < 3; consumer++) {
        *lower = max(*lower, device->consumer_minimum[consumer]);
        if (device->consumer_maximum[consumer])
            *upper = min(*upper, device->consumer_maximum[consumer]);
    }
    return *lower > *upper ? -EINVAL : 0;
}
static int regulator_check_voltage(struct regulator_dev *device, int *lower, int *upper)
{
    assert(*lower <= *upper);
    if (failing())
        return -EIO;
    *lower = max(*lower, device->constraints->min_uV);
    *upper = min(*upper, device->constraints->max_uV);
    return *lower > *upper ? -EINVAL : 0;
}
static int regulator_set_voltage_rdev(struct regulator_dev *device, int lower, int upper,
                                      suspend_state_t state)
{
    assert(state == PM_SUSPEND_ON && lower == upper && lower % 6250 == 0);
    assert(settled);
    assert(lower >= device->constraints->min_uV && lower <= device->constraints->max_uV);
    writes++;
    int ramp = lower > device->voltage ? 12500 : 5000;
    required_delay = (unsigned int)((abs(lower - device->voltage) + ramp - 1) / ramp + 5);
    settled = false;
    bool fail = failing();
    if ((!fail || apply_failed_write) && writes != drop_write)
        device->voltage = lower;
    assert(safe_pair(core.voltage, sram.voltage));
    return fail ? -EIO : 0;
}
static void udelay(unsigned int delay)
{
    assert(!settled && delay >= required_delay);
    settled = true;
}
'''
    checks = r'''
static void initialize(int core_voltage, int sram_voltage)
{
    core_limits = (struct constraints){400000, 1193750, {250000}};
    sram_limits = (struct constraints){500000, 1293750, {250000}};
    core = (struct regulator_dev){.name = "vproc2", .constraints = &core_limits,
                                 .coupling_desc = {2, 2, core_peers}, .voltage = core_voltage};
    sram = (struct regulator_dev){.name = "vsram_proc2", .constraints = &sram_limits,
                                 .coupling_desc = {2, 2, sram_peers}, .voltage = sram_voltage};
    core_peers[0] = &core;
    core_peers[1] = &sram;
    sram_peers[0] = &sram;
    sram_peers[1] = &core;
    for (unsigned int index = 0; index < 2; index++) {
        mt6853_cpu_couplers[index].core = NULL;
        mt6853_cpu_couplers[index].sram = NULL;
    }
    calls = fail_call = writes = drop_write = 0;
    apply_failed_write = false;
    settled = true;
    matching_soc = true;
}
static struct regulator_coupler *attach(unsigned int index)
{
    struct mt6853_cpu_coupler *pair = &mt6853_cpu_couplers[index];
    core.name = pair->core_name;
    sram.name = pair->sram_name;
    assert(pair->coupler.attach_regulator(&pair->coupler, &core) == 0);
    assert(pair->coupler.attach_regulator(&pair->coupler, &sram) == 0);
    return &pair->coupler;
}
static void verify_transition(int starting_core, int starting_sram, int request,
                              int sram_request, unsigned int pair_index)
{
    initialize(starting_core, starting_sram);
    struct regulator_coupler *coupler = attach(pair_index);
    core.consumer_minimum[0] = request;
    sram.consumer_minimum[0] = sram_request;
    int expected_core = roundup(max(request, max(750000, sram_request) - 250000), 6250);
    int expected_sram = roundup(max(sram_request, max(750000, min(expected_core + 100000, 1000000))), 6250);
    assert(coupler->balance_voltage(coupler, &core, PM_SUSPEND_ON) == 0);
    assert(core.voltage == expected_core && sram.voltage == expected_sram);
    assert(safe_pair(core.voltage, sram.voltage));
    assert(writes <= 8);
    transitions++;
}
static void attachment_checks(void)
{
    initialize(650000, 750000);
    struct regulator_coupler *coupler = &mt6853_cpu_couplers[0].coupler;
    matching_soc = false;
    assert(coupler->attach_regulator(coupler, &core) == 1);
    assert(mt6853_cpu_coupler_init() == 0);
    assert(registrations == 0);
    matching_soc = true;
    assert(mt6853_cpu_coupler_init() == 0);
    assert(registrations == 2 && writes == 0 && calls == 0);
    for (unsigned int index = 0; index < 2; index++) {
        initialize(650000, 750000);
        coupler = attach(index);
        assert(coupler->attach_regulator(coupler, &core) == -EINVAL);
        assert(coupler->detach_regulator(coupler, &core) == 0);
        core.coupling_desc.n_coupled = 3;
        assert(coupler->attach_regulator(coupler, &core) == 1);
        core.coupling_desc.n_coupled = 1;
        assert(coupler->attach_regulator(coupler, &core) == 1);
        core.coupling_desc.n_coupled = 2;
        core_limits.max_spread[0] = 100000;
        assert(coupler->attach_regulator(coupler, &core) == -EINVAL);
        core_limits.max_spread[0] = 250000;
        core.name = "vproc1";
        assert(coupler->attach_regulator(coupler, &core) == 1);
        core.name = "vgpu11_extra";
        assert(coupler->attach_regulator(coupler, &core) == 1);
        assert(coupler->detach_regulator(coupler, &sram) == 0);
        assert(mt6853_cpu_couplers[index].core == NULL);
        assert(mt6853_cpu_couplers[index].sram == NULL);
        assert(mt6853_cpu_couplers[1 - index].core == NULL);
        assert(mt6853_cpu_couplers[1 - index].sram == NULL);
    }
}
static void shared_votes_and_ranges(void)
{
    initialize(1000000, 1000000);
    struct regulator_coupler *coupler = attach(0);
    core.consumer_minimum[0] = 650000;
    core.consumer_minimum[1] = 825000;
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    assert(core.voltage == 825000 && sram.voltage == 925000);
    core.consumer_minimum[1] = 700000;
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    assert(core.voltage == 700000 && sram.voltage == 800000);
    core.consumer_minimum[1] = 600000;
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    assert(core.voltage == 650000 && sram.voltage == 750000);
    sram.consumer_minimum[0] = 950000;
    assert(coupler->balance_voltage(coupler, &sram, 0) == 0);
    assert(core.voltage == 700000 && sram.voltage == 950000);
    core.consumer_maximum[0] = 675000;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL);
    assert(core.voltage == 700000 && sram.voltage == 950000);

    initialize(706250, 806250);
    coupler = attach(0);
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    assert(core.voltage == 706250 && sram.voltage == 806250 && writes == 0);
    core.consumer_minimum[0] = 706251;
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    assert(core.voltage == 712500 && sram.voltage == 812500);
    core.consumer_maximum[0] = 706251;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL);
    core.consumer_maximum[0] = 1000000;
    core.consumer_minimum[1] = 1100000;
    int before = writes;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL);
    assert(writes == before);

    initialize(650000, 750000);
    coupler = attach(0);
    core.consumer_minimum[0] = 800000;
    sram.consumer_maximum[0] = 850000;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL);
    assert(writes == 0);
}
static void rejected_states(void)
{
    initialize(650000, 750000);
    struct regulator_coupler *coupler = attach(0);
    assert(coupler->balance_voltage(coupler, &core, 1) == -EPERM && calls == 0);
    assert(coupler->balance_voltage(coupler, &other, 0) == -EINVAL && calls == 0);
    core.coupling_desc.n_resolved = 1;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL && calls == 0);
    core.coupling_desc.n_resolved = 2;
    core_peers[1] = &other;
    assert(coupler->balance_voltage(coupler, &core, 0) == -EINVAL && calls == 0);
    core_peers[1] = &sram;
    core.voltage = 1006250;
    sram.voltage = 1106250;
    assert(coupler->balance_voltage(coupler, &core, 0) == -ERANGE && writes == 0);
    core.voltage = 600000;
    sram.voltage = 1000000;
    assert(coupler->balance_voltage(coupler, &core, 0) == -ERANGE && writes == 0);
}
static void failures(int starting_core, int starting_sram, int target)
{
    initialize(starting_core, starting_sram);
    struct regulator_coupler *coupler = attach(0);
    core.consumer_minimum[0] = target;
    assert(coupler->balance_voltage(coupler, &core, 0) == 0);
    int total_calls = calls, total_writes = writes;
    for (int call = 1; call <= total_calls; call++) {
        for (int apply = 0; apply < 2; apply++) {
            initialize(starting_core, starting_sram);
            coupler = attach(0);
            core.consumer_minimum[0] = target;
            fail_call = call;
            apply_failed_write = apply;
            assert(coupler->balance_voltage(coupler, &core, 0) == -EIO);
            assert(calls == call);
            assert(safe_pair(core.voltage, sram.voltage));
        }
    }
    for (int step = 1; step <= total_writes; step++) {
        initialize(starting_core, starting_sram);
        coupler = attach(0);
        core.consumer_minimum[0] = target;
        drop_write = step;
        assert(coupler->balance_voltage(coupler, &core, 0) == -EIO);
        assert(writes == step);
        assert(safe_pair(core.voltage, sram.voltage));
    }
}
int main(void)
{
    attachment_checks();
    shared_votes_and_ranges();
    rejected_states();
    for (int core_voltage = 600000; core_voltage <= 1000000; core_voltage += 6250) {
        for (int sram_voltage = 750000; sram_voltage <= 1000000; sram_voltage += 6250) {
            if (!safe_pair(core_voltage, sram_voltage))
                continue;
            for (int target = 600000; target <= 1000000; target += 6250)
                verify_transition(core_voltage, sram_voltage, target, 0,
                                  (unsigned int)transitions % 2);
        }
    }
    for (int target = 600000; target <= 1000000; target += 6250) {
        for (int sram_minimum = 750000; sram_minimum <= 1000000; sram_minimum += 6250) {
            verify_transition(650000, 750000, target, sram_minimum, 0);
            verify_transition(1000000, 1000000, target, sram_minimum, 1);
        }
    }
    failures(600000, 750000, 1000000);
    failures(1000000, 1000000, 600000);
    printf("PASS: %lu rail transitions, every intermediate pair safe; CPU/CCI voting, limits, ownership-neutral init and injected failures\n", transitions);
    return 0;
}
'''
    work = ROOT / "out/pecm30-cpu-supply-validation"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        program = Path(directory) / "coupler.c"
        executable = Path(directory) / "coupler-test"
        program.write_text(prefix + source + checks)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        str(program), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
