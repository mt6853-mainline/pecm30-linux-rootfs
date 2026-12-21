#!/usr/bin/env python3
"""Check the real MediaTek rollback helper never raises frequency before voltage."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    source = (ROOT / "linux/drivers/cpufreq/mediatek-cpufreq.c").read_text()
    match = re.search(r"^static int mtk_cpufreq_restore_freq\([^;{]+\)\n\{", source, re.M)
    cursor, depth = match.end(), 1
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    helper = source[match.start():cursor]
    failure_branch = source.split("failed to scale down voltage!", 1)[1].split("goto out;", 1)[0]
    assert "mtk_cpufreq_restore_freq(info, armpll, pre_freq_hz, pre_vproc)" in failure_branch
    assert "clk_set_rate(" not in failure_branch
    prefix = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define max(first, second) ((first) > (second) ? (first) : (second))
struct clk { unsigned long rate; struct clk *parent; };
struct mtk_cpu_dvfs_info {
    struct clk *cpu_clk, *inter_clk;
    int intermediate_voltage, pre_vproc;
    unsigned long current_freq;
};
static struct clk pll, intermediate, cpu;
static struct mtk_cpu_dvfs_info info;
static int voltage, call, fail_call;
static bool apply_failure;
static unsigned long clk_get_rate(struct clk *clock)
{
    return clock->parent ? clock->parent->rate : clock->rate;
}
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
    assert(voltage >= required_voltage(clk_get_rate(&cpu)));
}
static bool failure(void) { return ++call == fail_call; }
static int mtk_cpufreq_set_voltage(struct mtk_cpu_dvfs_info *state, int target)
{
    bool fail = failure();
    if (!fail || apply_failure)
        voltage = target;
    if (!fail)
        state->pre_vproc = target;
    check();
    return fail ? -EIO : 0;
}
static int clk_set_parent(struct clk *clock, struct clk *parent)
{
    assert(clock == &cpu);
    bool fail = failure();
    if (!fail || apply_failure)
        clock->parent = parent;
    check();
    return fail ? -EIO : 0;
}
static int clk_set_rate(struct clk *clock, unsigned long frequency)
{
    assert(clock == &pll && cpu.parent == &intermediate);
    bool fail = failure();
    if (!fail || apply_failure)
        clock->rate = frequency;
    check();
    return fail ? -EIO : 0;
}
'''
    checks = r'''
static void initialize(int intermediate_uv)
{
    pll = (struct clk){.rate = 500000000};
    intermediate = (struct clk){.rate = intermediate_uv == 800000 ? 800000000 : 1200000000};
    cpu = (struct clk){.parent = &pll};
    info = (struct mtk_cpu_dvfs_info){.cpu_clk = &cpu, .inter_clk = &intermediate,
             .intermediate_voltage = intermediate_uv, .pre_vproc = 1000000,
             .current_freq = 1200000000};
    voltage = 650000;
    call = fail_call = 0;
    apply_failure = false;
}
int main(void)
{
    for (int intermediate_uv = 800000; intermediate_uv <= 1000000; intermediate_uv += 200000) {
        initialize(intermediate_uv);
        assert(mtk_cpufreq_restore_freq(&info, &pll, 1200000000, 1000000) == 0);
        assert(call == 4 && info.current_freq == 1200000000 && voltage == 1000000);
        for (int fault = 1; fault <= 4; fault++) {
            for (int applied = 0; applied < 2; applied++) {
                initialize(intermediate_uv);
                fail_call = fault;
                apply_failure = applied;
                assert(mtk_cpufreq_restore_freq(&info, &pll, 1200000000, 1000000) == -EIO);
                assert(call == fault);
                assert(info.current_freq == clk_get_rate(&cpu));
                assert(info.pre_vproc == 0);
                check();
            }
        }
    }
    initialize(1000000);
    assert(mtk_cpufreq_restore_freq(&info, &pll, 800000000, 800000) == 0);
    assert(voltage == 1000000 && info.pre_vproc == 1000000 && info.current_freq == 800000000);
    puts("PASS: actual CPU rollback helper restores voltage first, stops at every failure, tracks real clock and invalidates stale voltage cache");
    return 0;
}
'''
    work = ROOT / "out/pecm30-cpu-rollback-validation"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        program = Path(directory) / "rollback.c"
        executable = Path(directory) / "rollback-test"
        program.write_text(prefix + helper + checks)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                        str(program), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
