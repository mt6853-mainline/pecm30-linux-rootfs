#!/usr/bin/env python3
"""Fault-inject the actual CPU and CCI clock transition functions locally."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    match = re.search(rf"^static int {name}\([^;{{]+\)\n\{{", source, re.M)
    cursor, depth = match.end(), 1
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def main():
    cpu = (ROOT / "linux/drivers/cpufreq/mediatek-cpufreq.c").read_text()
    cci = (ROOT / "linux/drivers/devfreq/mtk-cci-devfreq.c").read_text()
    helpers = "\n".join((function(cpu, "mtk_cpufreq_restore_freq"),
                          function(cpu, "mtk_cpufreq_set_target"),
                          function(cci, "mtk_ccifreq_target")))
    tracking = "\n".join((function(cpu, "mtk_cpufreq_voltage_tracking"),
                           function(cci, "mtk_ccifreq_set_voltage")))
    for source, name in ((cpu, "mtk_cpufreq_opp_notifier"),
                         (cci, "mtk_ccifreq_opp_notifier")):
        notifier = function(source, name)
        assert "dvfs_failed" in notifier and "notifier_from_errno(-EIO)" in notifier
    work = ROOT / "out/pecm30-dvfs-failure-validation"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as directory:
        for name, functions in (("mt6853-dvfs-failures", helpers),
                                ("mt6853-native-voltage", tracking)):
            source = Path(directory) / f"{name}.c"
            executable = Path(directory) / name
            harness = (ROOT / f"scripts/tests/{name}.c").read_text()
            source.write_text(harness.replace("DRIVER_FUNCTIONS", functions))
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-Wno-unused-variable",
                            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                            str(source), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
