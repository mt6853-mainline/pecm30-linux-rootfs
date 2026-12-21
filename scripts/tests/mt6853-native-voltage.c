#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>

#define max(first, second) ((first) > (second) ? (first) : (second))
#define clamp(value, lower, upper) ((value) < (lower) ? (lower) : (value) > (upper) ? (upper) : (value))
#define dev_err(device, ...) ((void)0)
struct device { int unused; };
struct regulator { int voltage; };
struct mtk_cpufreq_platform_data {
    int min_volt_shift, max_volt_shift, proc_max_volt, sram_min_volt, sram_max_volt;
};
struct mtk_ccifreq_platform_data {
    int min_volt_shift, max_volt_shift, proc_max_volt, sram_min_volt, sram_max_volt;
};
struct mtk_cpu_dvfs_info {
    const struct mtk_cpufreq_platform_data *soc_data;
    struct regulator *proc_reg, *sram_reg;
    struct device *cpu_dev;
    int vtrack_max;
};
struct mtk_ccifreq_drv {
    const struct mtk_ccifreq_platform_data *soc_data;
    struct regulator *proc_reg, *sram_reg;
    struct device *dev;
    int vtrack_max;
};
static struct regulator core, sram;
static int writes, reads, fail_write, fail_read, minimum_core;
static bool applied_failure;
static struct mtk_cpufreq_platform_data cpu_data = {100000, 250000, 1000000, 750000, 1100000};
static struct mtk_ccifreq_platform_data cci_data = {100000, 250000, 1000000, 750000, 1100000};
static struct mtk_cpu_dvfs_info cpu = {.soc_data = &cpu_data, .proc_reg = &core,
                                      .sram_reg = &sram, .vtrack_max = 128};
static struct mtk_ccifreq_drv cci = {.soc_data = &cci_data, .proc_reg = &core,
                                   .sram_reg = &sram, .vtrack_max = 128};

static void check(void)
{
    assert(core.voltage >= minimum_core);
    assert(core.voltage >= 600000 && core.voltage <= 1000000);
    assert(sram.voltage >= 750000 && sram.voltage <= 1100000);
    assert(sram.voltage - core.voltage >= 100000);
    assert(sram.voltage - core.voltage <= 250000);
}

static int regulator_get_voltage(struct regulator *supply)
{
    return ++reads == fail_read ? -EIO : supply->voltage;
}

static int regulator_set_voltage(struct regulator *supply, int voltage, int upper)
{
    assert(voltage <= upper);
    bool failed = ++writes == fail_write;
    if (!failed || applied_failure)
        supply->voltage = voltage;
    check();
    return failed ? -EIO : 0;
}

DRIVER_FUNCTIONS

static void initialize(int old_voltage, int new_voltage)
{
    core.voltage = old_voltage;
    sram.voltage = clamp(old_voltage + 100000, 750000, 1100000);
    minimum_core = old_voltage < new_voltage ? old_voltage : new_voltage;
    writes = reads = fail_write = fail_read = 0;
}

static int transition(int target, bool cpu_domain)
{
    return cpu_domain ? mtk_cpufreq_voltage_tracking(&cpu, target) :
                        mtk_ccifreq_set_voltage(&cci, target);
}

int main(void)
{
    unsigned int cases = 0;
    for (int cpu_domain = 0; cpu_domain < 2; cpu_domain++) {
        for (int old_voltage = 600000; old_voltage <= 1000000; old_voltage += 6250) {
            for (int new_voltage = 600000; new_voltage <= 1000000; new_voltage += 6250) {
                initialize(old_voltage, new_voltage);
                assert(!transition(new_voltage, cpu_domain));
                assert(core.voltage == new_voltage);
                assert(sram.voltage == clamp(new_voltage + 100000, 750000, 1100000));
                int successful_writes = writes;
                cases++;
                for (int fault = 1; fault <= successful_writes; fault++) {
                    for (applied_failure = false; ; applied_failure = true) {
                        initialize(old_voltage, new_voltage);
                        fail_write = fault;
                        assert(transition(new_voltage, cpu_domain) == -EIO);
                        assert(writes == fault);
                        check();
                        cases++;
                        if (applied_failure)
                            break;
                    }
                }
                for (int fault = 1; fault <= 2; fault++) {
                    initialize(old_voltage, new_voltage);
                    fail_read = fault;
                    assert(transition(new_voltage, cpu_domain) == -EIO);
                    assert(!writes);
                    cases++;
                }
            }
        }
    }
    printf("PASS: %u actual native CPU/CCI voltage cases; safe intermediate pairs, partial writes stop without blind rollback\n", cases);
    return 0;
}
