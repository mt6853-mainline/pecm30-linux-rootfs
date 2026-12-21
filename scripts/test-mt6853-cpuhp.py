#!/usr/bin/env python3
"""Host-check the MT6853 core-off callback without invoking firmware."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-cpuhp-validation"


def function(source, name):
    match = re.search(r"^static (?:int|void) (?:__init |__exit )?" + name +
                      r"\([^;{]*\)\n\{", source, re.M)
    if match is None:
        raise ValueError(f"Cannot find driver helper {name}")
    depth = 1
    cursor = match.end()
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def main():
    source = (ROOT / "linux/drivers/soc/mediatek/mt6853-cpuhp.c").read_text()
    constants = source[source.index("#define MT6853_SIP_CORE_OFF"):
                       source.index("static int mt6853_cpuhp_power_down")]
    helpers = "\n".join(function(source, name) for name in (
        "mt6853_cpuhp_power_down", "mt6853_cpuhp_init", "mt6853_cpuhp_exit"))
    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define __init
#define __exit
#define MTK_SIP_SMC_CMD(number) (0xc2000000UL | (number))
#define CPUHP_BP_PREPARE_DYN 100
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
struct arm_smccc_res { unsigned long a0; };
static bool matching_machine, target_online;
static unsigned int smc_calls, setup_calls, remove_calls, target_cpu;
static unsigned long firmware_result;
static int setup_result = 103;
static int (*registered_teardown)(unsigned int);
static bool of_machine_is_compatible(const char *compatible)
{
    assert(strcmp(compatible, "mediatek,mt6853") == 0);
    return matching_machine;
}
static bool cpu_online(unsigned int cpu)
{
    assert(cpu < 8);
    return target_online;
}
static void arm_smccc_smc(unsigned long command, unsigned int cpu,
                         unsigned long second, unsigned long third,
                         unsigned long fourth, unsigned long fifth,
                         unsigned long sixth, unsigned long seventh,
                         struct arm_smccc_res *result)
{
    assert(command == 0xc2000212UL);
    assert(!second && !third && !fourth && !fifth && !sixth && !seventh);
    assert(!target_online && cpu < 8);
    smc_calls++;
    target_cpu = cpu;
    result->a0 = firmware_result;
}
static int cpuhp_setup_state_nocalls(int state, const char *name,
                                   int (*startup)(unsigned int),
                                   int (*teardown)(unsigned int))
{
    assert(state == CPUHP_BP_PREPARE_DYN);
    assert(strcmp(name, "soc/mediatek/mt6853:core-off") == 0);
    assert(startup == NULL && teardown != NULL);
    setup_calls++;
    registered_teardown = teardown;
    return setup_result;
}
static void cpuhp_remove_state_nocalls(int state)
{
    assert(state == setup_result);
    remove_calls++;
}
'''
    checks = r'''
int main(void)
{
    assert(mt6853_cpuhp_init() == -ENODEV);
    assert(!setup_calls && !smc_calls);
    matching_machine = true;
    setup_result = -ENOMEM;
    assert(mt6853_cpuhp_init() == -ENOMEM);
    assert(setup_calls == 1 && !smc_calls);
    setup_result = 103;
    assert(mt6853_cpuhp_init() == 0);
    assert(setup_calls == 2 && !smc_calls);
    assert(registered_teardown == mt6853_cpuhp_power_down);
    target_online = true;
    assert(registered_teardown(7) == -EINVAL && !smc_calls);
    target_online = false;
    assert(registered_teardown(8) == -EINVAL && !smc_calls);
    for (unsigned int cpu = 0; cpu < 8; cpu++) {
        assert(registered_teardown(cpu) == 0);
        assert(target_cpu == cpu && smc_calls == cpu + 1);
    }
    firmware_result = (unsigned long)-1;
    assert(registered_teardown(7) == -EIO && smc_calls == 9);
    mt6853_cpuhp_exit();
    assert(remove_calls == 1 && smc_calls == 9);
    puts("PASS: SoC gating, no-call registration, offline-only targeting, ABI, errors and removal");
    return 0;
}
'''
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as directory:
        source_file = Path(directory) / "cpuhp.c"
        executable = Path(directory) / "cpuhp-test"
        source_file.write_text(code + constants + helpers + checks)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-o", str(executable), str(source_file)], check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
