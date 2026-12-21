#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>

#define max(first, second) ((first) > (second) ? (first) : (second))
#define unlikely(value) (value)
#define IS_ERR(value) ((value) == NULL)
#define PTR_ERR(value) (-EINVAL)
#define dev_err(device, ...) ((void)0)
typedef unsigned int u32;
struct clk { unsigned long rate; struct clk *parent; };
struct regulator { int voltage; };
struct device { void *data; };
struct dev_pm_opp { int voltage; };
struct mutex { int locked; };
struct cpufreq_frequency_table { unsigned int frequency; };
struct mtk_cpufreq_platform_data { bool ccifreq_supported; };
struct mtk_cpu_dvfs_info {
    struct clk *cpu_clk, *inter_clk;
    struct device *cpu_dev;
    struct regulator *proc_reg;
    struct mutex reg_lock;
    const struct mtk_cpufreq_platform_data *soc_data;
    int intermediate_voltage, pre_vproc, vproc_on_boot;
    unsigned long current_freq;
    bool dvfs_failed;
};
struct cpufreq_policy {
    struct cpufreq_frequency_table *freq_table;
    struct clk *clk;
    struct mtk_cpu_dvfs_info *driver_data;
    int cpu;
};
struct mtk_ccifreq_drv {
    struct clk *cci_clk, *inter_clk;
    struct regulator *proc_reg;
    struct mutex reg_lock;
    int inter_voltage;
    unsigned long pre_freq;
    bool dvfs_failed;
};
static struct clk pll, intermediate, domain;
static struct regulator supply;
static struct dev_pm_opp target_opp;
static struct device device;
static struct mtk_cpu_dvfs_info cpu;
static struct mtk_ccifreq_drv cci;
static struct mtk_cpufreq_platform_data soc_data;
static unsigned long requested_frequency;
static int calls, first_failure, second_failure, applied_failure, cases;
static bool opp_failure;

static unsigned long clk_get_rate(struct clk *clock)
{
    return clock->parent ? clock->parent->rate : clock->rate;
}

static struct clk *clk_get_parent(struct clk *clock) { return clock->parent; }
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
static void mutex_lock(struct mutex *lock) { assert(!lock->locked++); }
static void mutex_unlock(struct mutex *lock) { assert(!--lock->locked); }
static int required_voltage(unsigned long frequency)
{
    if (frequency <= 500000000)
        return 650000;
    if (frequency <= 800000000)
        return 800000;
    return 1000000;
}

static void check(void)
{
    assert(supply.voltage >= required_voltage(clk_get_rate(&domain)));
}

static bool failure(void)
{
    calls++;
    return calls == first_failure || calls == second_failure;
}

static int set_voltage(int voltage)
{
    bool failed = failure();
    if (!failed || applied_failure)
        supply.voltage = voltage;
    check();
    return failed ? -EIO : 0;
}

static int mtk_cpufreq_set_voltage(struct mtk_cpu_dvfs_info *info, int voltage)
{
    int ret = set_voltage(voltage);
    info->pre_vproc = ret ? 0 : voltage;
    return ret;
}

static int mtk_ccifreq_set_voltage(struct mtk_ccifreq_drv *drv, int voltage)
{
    return set_voltage(voltage);
}

static int regulator_get_voltage(struct regulator *regulator) { return regulator->voltage; }
static bool is_ccifreq_ready(struct mtk_cpu_dvfs_info *info) { return false; }
static struct dev_pm_opp *dev_pm_opp_find_freq_ceil(struct device *dev, long *frequency)
{
    assert((unsigned long)*frequency == requested_frequency);
    return opp_failure ? NULL : &target_opp;
}

static struct dev_pm_opp *devfreq_recommended_opp(struct device *dev,
                                                unsigned long *frequency, int flags)
{
    assert(*frequency == requested_frequency);
    return opp_failure ? NULL : &target_opp;
}

static int dev_pm_opp_get_voltage(struct dev_pm_opp *opp) { return opp->voltage; }
static void dev_pm_opp_put(struct dev_pm_opp *opp) { assert(opp == &target_opp); }
static int clk_set_parent(struct clk *clock, struct clk *parent)
{
    assert(clock == &domain);
    bool failed = failure();
    if (!failed || applied_failure)
        clock->parent = parent;
    check();
    return failed ? -EIO : 0;
}

static int clk_set_rate(struct clk *clock, unsigned long frequency)
{
    assert(clock == &pll && domain.parent == &intermediate);
    bool failed = failure();
    if (!failed || applied_failure)
        clock->rate = frequency;
    check();
    return failed ? -EIO : 0;
}

DRIVER_FUNCTIONS

static void initialize(unsigned long old_frequency, unsigned long new_frequency,
                       unsigned long inter_frequency, bool cpu_domain)
{
    pll = (struct clk){.rate = old_frequency};
    intermediate = (struct clk){.rate = inter_frequency};
    domain = (struct clk){.parent = &pll};
    supply.voltage = required_voltage(old_frequency);
    target_opp.voltage = required_voltage(new_frequency);
    requested_frequency = new_frequency;
    cpu = (struct mtk_cpu_dvfs_info){.cpu_clk = &domain, .inter_clk = &intermediate,
        .cpu_dev = &device, .proc_reg = &supply, .soc_data = &soc_data,
        .intermediate_voltage = required_voltage(inter_frequency),
        .pre_vproc = supply.voltage, .current_freq = old_frequency};
    cci = (struct mtk_ccifreq_drv){.cci_clk = &domain, .inter_clk = &intermediate,
        .proc_reg = &supply, .inter_voltage = required_voltage(inter_frequency),
        .pre_freq = old_frequency};
    device.data = cpu_domain ? (void *)&cpu : (void *)&cci;
    calls = first_failure = second_failure = 0;
    opp_failure = false;
}

static int transition(bool cpu_domain)
{
    struct cpufreq_frequency_table table = {.frequency = requested_frequency / 1000};
    struct cpufreq_policy policy = {.freq_table = &table, .clk = &domain,
                                    .driver_data = &cpu};
    return cpu_domain ? mtk_cpufreq_set_target(&policy, 0) :
                        mtk_ccifreq_target(&device, &requested_frequency, 0);
}

int main(void)
{
    const unsigned long rates[] = {500000000, 800000000, 1200000000};
    for (int cpu_domain = 0; cpu_domain < 2; cpu_domain++) {
        for (int old_index = 0; old_index < 3; old_index++) {
            for (int new_index = 0; new_index < 3; new_index++) {
                if (old_index == new_index)
                    continue;
                for (int inter_index = 0; inter_index < 3; inter_index++) {
                    initialize(rates[old_index], rates[new_index], rates[inter_index], cpu_domain);
                    assert(!transition(cpu_domain));
                    assert(clk_get_rate(&domain) == requested_frequency);
                    assert(!cpu.dvfs_failed && !cci.dvfs_failed);
                    int successful_calls = calls;
                    cases++;
                    for (int fault = 1; fault <= successful_calls; fault++) {
                        for (applied_failure = 0; applied_failure < 2; applied_failure++) {
                            for (int secondary = 0; secondary <= 4; secondary++) {
                                initialize(rates[old_index], rates[new_index], rates[inter_index], cpu_domain);
                                first_failure = fault;
                                second_failure = secondary ? fault + secondary : 0;
                                assert(transition(cpu_domain) == -EIO);
                                assert(cpu_domain ? cpu.dvfs_failed : cci.dvfs_failed);
                                assert((cpu_domain ? cpu.current_freq : cci.pre_freq) == clk_get_rate(&domain));
                                assert(!cpu_domain || !cpu.pre_vproc);
                                int failed_calls = calls;
                                assert(transition(cpu_domain) == -EIO);
                                assert(calls == failed_calls);
                                assert(!cpu.reg_lock.locked && !cci.reg_lock.locked);
                                check();
                                cases++;
                            }
                        }
                    }
                    initialize(rates[old_index], rates[new_index], rates[inter_index], cpu_domain);
                    opp_failure = true;
                    assert(transition(cpu_domain) == -EINVAL);
                    assert(!calls && !cpu.dvfs_failed && !cci.dvfs_failed);
                    cases++;
                }
            }
        }
    }
    printf("PASS: %d CPU/CCI transition cases; failed writes before/after effect, rollback failures, safe voltage and latched retries\n", cases);
    return 0;
}
