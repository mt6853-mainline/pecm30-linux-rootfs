#!/usr/bin/env python3

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "out/pecm30-scp-ownership-20261209/module/scp-pwr2.c"


def actual_function(source, name):
    match = re.search(rf"static (?:int|bool) {name}\([^;]*?\)\n\{{", source)
    depth = 1
    position = match.end()
    while depth:
        depth += (source[position] == "{") - (source[position] == "}")
        position += 1
    return source[match.start():position]


class OwnershipTests(unittest.TestCase):
    def test_actual_config_builder_and_io(self):
        source = SOURCE.read_text()
        names = ("SCP_SENSOR_CONFIG_BASE", "SCP_AP_SENSOR_CONFIG_BASE", "SCP_SENSOR_CONFIG_SIZE",
                 "SCP_SENSOR_GROUP_SIZE", "SCP_SENSOR_GROUPS", "SCP_SENSOR_INFO_OFFSET")
        definitions = [re.search(rf"^#define {name}\s+[^\n]+", source, re.M).group() for name in names]
        functions = [actual_function(source, name) for name in (
            "sensor_policy_identity", "scp_build_ap_imu_config", "scp_apply_ap_imu_policy")]
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-constants.inc").write_text("\n".join(definitions) + "\n")
            (directory / "actual-ownership.inc").write_text("\n\n".join(functions) + "\n")
            executable = directory / "test"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-scp-ownership.c"),
                            "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_policy_is_explicit_and_before_core_release(self):
        source = SOURCE.read_text()
        self.assertIn("module_param(ap_owns_imu, bool, 0444)", source)
        self.assertIn("module_param(sensor_policy_ready, bool, 0444)", source)
        initialize = source[source.index("static int __init scp_pwr_init(void)"):]
        self.assertLess(initialize.index("scp_sensor_policy_preflight()"), initialize.index("ioremap("))
        self.assertLess(initialize.index("scp_apply_ap_imu_policy()"), initialize.index("core0 + CORE_RSTN_RELEASE"))
        preflight = actual_function(source, "scp_sensor_policy_preflight")
        for needed in ("device_is_bound", "st_lsm6dsx_spi", "0x11012000", "no-map", "reset_mode != 1",
                       'of_property_read_string(of_chosen, "bootargs", &command_line)'):
            self.assertIn(needed, preflight)
        self.assertNotIn("saved_command_line", source)

    def test_real_shell_policy_gate_precedes_md_release(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        begin = source.index('if [ "$cold_scp" = --cold-scp ]; then')
        end = source.index('\ninsmod "$module_path" inspect=1 release=1')
        for policy, owner, ready in (("--ap-owned-imu", "Y", "Y"),
                                     ("--ap-owned-imu", "Y", "N"),
                                     ("--ap-owned-imu", "N", "Y"), ("", "N", "N")):
            with self.subTest(policy=policy, owner=owner, ready=ready), \
                    tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
                directory = Path(directory).resolve()
                (directory / "ap_owns_imu").write_text(owner)
                (directory / "sensor_policy_ready").write_text(ready)
                preamble = (f'set -eu\nevidence_dir="{directory}"\nscp_parameters="{directory}"\n'
                            f'imu_policy="{policy}"\nlogger_mode=\ncold_scp=--cold-scp\nmodule_path=loader\n'
                            'scp_assets=pack\nscp_tcm=tcm\n'
                            'insmod() { printf "%s\\n" "$*" >> "$evidence_dir/modules"; }\n'
                            'rmmod() { :; }\n')
                result = subprocess.run(["sh", "-c", preamble + source[begin:end] +
                                         '\nprintf released > "$evidence_dir/released"\n'],
                                        capture_output=True, text=True)
                accepted = not policy or owner == ready == "Y"
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                self.assertEqual((directory / "released").exists(), accepted)
                self.assertEqual("ap_owns_imu=1" in (directory / "modules").read_text(), bool(policy))

    def test_invalid_policy_combinations_stop_before_device_access(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        prefix = source[:source.index('if [ "$(id -u)" != 0 ]; then')]
        arguments = (("module", "evidence", "", "probe", "assets", "--ap-owned-imu"),
                     ("module", "evidence", "--cold-scp", "", "assets", "--ap-owned-imu"),
                     ("module", "evidence", "--cold-scp", "probe", "assets", "--unknown"),
                     ("module", "evidence", "", "", "", "", "extra"))
        for values in arguments:
            result = subprocess.run(["sh", "-c", prefix + '\nprintf accessed-device\n',
                                     "runtime", *values], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("accessed-device", result.stdout)


if __name__ == "__main__":
    unittest.main()
