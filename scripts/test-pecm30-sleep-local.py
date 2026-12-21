#!/usr/bin/env python3
"""Host-only regression checks for PECM30 sleep and diagnostic boot guards."""

import importlib.util
import fcntl
import os
from pathlib import Path
import pty
import select
import shlex
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-local-validation"
WORK.mkdir(parents=True, exist_ok=True)
SPECIFICATION = importlib.util.spec_from_file_location(
    "rootfs_boot", ROOT / "scripts/build-pecm30-rootfs-boot.py")
BOOT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BOOT)
ACM_SPECIFICATION = importlib.util.spec_from_file_location(
    "acm", ROOT / "scripts/pecm30-acm-run.py")
ACM = importlib.util.module_from_spec(ACM_SPECIFICATION)
ACM_SPECIFICATION.loader.exec_module(ACM)
DEVICE = (ROOT / "scripts/pecm30-wifi-resume-device.sh").read_text()
RUNNER = (ROOT / "scripts/pecm30-acm-boot-preflight.sh").read_text()
HOST = ROOT / "scripts/pecm30-sleep-selftest-run.sh"


class PtySerial:
    def __init__(self, descriptor):
        self.descriptor = descriptor

    def read(self, size):
        if select.select([self.descriptor], [], [], 0.1)[0]:
            return os.read(self.descriptor, size)
        return b""

    def write(self, data):
        return os.write(self.descriptor, data)

    def flush(self):
        pass

    def close(self):
        os.close(self.descriptor)


class LocalSleepTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)

    def run_device(self, mode, *, functions="", pm_test_directory=False, seconds="0"):
        marker = self.work / "watchdog-disarmed"
        marker.touch()
        pm_test = self.work / "pm_test"
        if pm_test_directory:
            pm_test.mkdir()
        else:
            pm_test.write_text("[none] devices processors core\n")
        power_state = self.work / "power_state"
        power_state.write_text("mem freeze\n")
        watchdog = self.work / "watchdog"
        watchdog.write_text("untouched")
        script = DEVICE.replace("/run/pecm30-watchdog-disarmed", str(marker))
        script = script.replace("/dev/watchdog", str(watchdog))
        script = script.replace("/sys/power/pm_test", str(pm_test))
        script = script.replace("/sys/power/state", str(power_state))
        script = script.replace("/run/lock/pecm30-sleep.lock", str(self.work / "sleep.lock"))
        script = script.replace('\n: >"$LOG"\n',
                                '\nsnapshot() { :; }\nsync() { :; }\n' +
                                functions + '\n: >"$LOG"\n', 1)
        result = subprocess.run(["bash", "-c", script, "test", mode, seconds],
                                env=os.environ | {"LOG": str(self.work / "log")},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(power_state.read_text(), "mem freeze\n")
        self.assertEqual(watchdog.read_text(), "untouched")
        return result

    def test_missing_pm_test_cannot_enter_real_suspend(self):
        result = self.run_device("pmtest:devices", pm_test_directory=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing suspend", (self.work / "log").read_text())

    def test_pm_test_readback_must_confirm_selected_stage(self):
        result = self.run_device("pmtest:core")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("readback mismatch", (self.work / "log").read_text())
        self.assertEqual((self.work / "pm_test").read_text(), "none\n")

    def test_platform_stage_requires_readback_before_suspend(self):
        result = self.run_device("pmtest:platform")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("readback mismatch", (self.work / "log").read_text())
        self.assertEqual((self.work / "pm_test").read_text(), "none\n")

    def test_unknown_stage_is_rejected_before_opening_log(self):
        result = self.run_device("pmtest:typo")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.work / "log").exists())

    def test_real_sleep_rejects_invalid_duration_before_watchdog_or_power_write(self):
        for duration in ("0", "08", "3601", "999999999999999999999"):
            with self.subTest(duration=duration):
                result = self.run_device("mem", seconds=duration)
                self.assertEqual(result.returncode, 2)
                self.assertIn("refusing suspend", (self.work / "log").read_text())

    def test_real_sleep_refuses_an_existing_pm_test_stage(self):
        result = self.run_device("freeze", seconds="20", functions=(
            f"printf '[devices] none\\n' >{shlex.quote(str(self.work / 'pm_test'))}"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("pm_test must be none", (self.work / "log").read_text())

    def test_systemd_mode_refuses_masked_targets_without_unmasking_them(self):
        result = self.run_device("systemd:mem", seconds="25", functions=(
            'systemctl() { printf "masked\\n"; }'))
        self.assertEqual(result.returncode, 1)
        self.assertIn("not loaded; refusing systemd suspend", (self.work / "log").read_text())
        self.assertNotIn("systemctl unmask", DEVICE)

    def test_network_check_waits_for_reassociation(self):
        result = self.run_functions(
            'GATEWAY=192.0.2.1; attempts=0\n'
            'ping() { attempts=$((attempts + 1)); [ "$attempts" -ge 3 ]; }\n'
            'sleep() { :; }\nnetwork_check\n'
            'printf "attempts=%s\\n" "$attempts"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("network alive", result.stdout)
        self.assertIn("attempts=3", result.stdout)

    def test_network_failure_cannot_report_successful_run(self):
        result = self.run_functions(
            'GATEWAY=192.0.2.1; SECONDS=0\n'
            'date() { printf "%s\\n" "$SECONDS"; }\n'
            'ping() { return 1; }\nsleep() { SECONDS=$((SECONDS + 10)); }\n'
            'network_check')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("network DEAD", result.stdout)
        self.assertIn('network_check >>"$LOG" || RC=1', DEVICE)

    def test_preflight_failure_propagates_exit_status(self):
        result = self.run_device("preflight", functions=(
            'power_check() { echo "RESULT: POWER FAIL: fixture"; return 1; }\n'
            'deep_check() { echo "RESULT: DEEP PASS: fixture"; }'))
        self.assertEqual(result.returncode, 1)

    def test_concurrent_test_is_rejected_before_any_power_operation(self):
        with (self.work / "sleep.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_device("preflight")
        self.assertEqual(result.returncode, 2)
        self.assertIn("another PECM30 sleep test", result.stderr)
        self.assertFalse((self.work / "log").exists())

    def test_preflight_does_not_open_watchdog(self):
        result = self.run_device("preflight", functions=(
            f"unlink {shlex.quote(str(self.work / 'watchdog-disarmed'))}\n"
            'power_check() { echo "RESULT: POWER PASS: fixture"; }\n'
            'deep_check() { echo "RESULT: DEEP PASS: fixture"; }'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "watchdog-disarmed").exists())

    def run_functions(self, commands, *, interrupts=""):
        irq_file = self.work / "interrupts"
        irq_file.write_text(interrupts)
        definitions = DEVICE.split('\nacquire_test_lock\n', 1)[0]
        definitions = definitions.replace("/proc/interrupts", str(irq_file))
        cmdline = self.work / "cmdline"
        cmdline.write_text("")
        definitions = definitions.replace("/proc/cmdline", str(cmdline))
        for node, relative in (
                ("/sys/power/pm_test", "function-pm-test"),
                ("/sys/power/pm_debug_messages", "function-pm-debug"),
                ("/sys/devices/platform/soc/11201000.usb/power/wakeup", "function-usb-wake")):
            path = self.work / relative
            path.write_text("changed\n")
            definitions = definitions.replace(node, str(path))
        rtc = self.work / "rtc"
        (rtc / "device/power").mkdir(parents=True, exist_ok=True)
        (rtc / "device/power/wakeup").write_text("enabled\n")
        definitions = definitions.replace("/sys/class/rtc/rtc0", str(rtc))
        return subprocess.run(["bash", "-c", definitions + "\n" + commands,
                               "test", "preflight"],
                              capture_output=True, text=True, timeout=5)

    def test_exit_trap_restores_test_and_wakeup_state_without_masking_error(self):
        alarm = self.work / "alarm-cleanup"
        result = self.run_functions(
            f"LOG={shlex.quote(str(self.work / 'cleanup.log'))}\n"
            f"rtcwake() {{ printf '%s\\n' \"$*\" >{shlex.quote(str(alarm))}; }}\n"
            "OLD_PM_TEST=none; PM_TEST_CHANGED=1; OLD_RTC_WAKE=disabled; "
            "OLD_USB_WAKE=enabled; OLD_PM_DEBUG=0; RTC_ALARM_OWNED=1; exit 7")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual((self.work / "function-pm-test").read_text(), "none\n")
        self.assertEqual((self.work / "function-pm-debug").read_text(), "0\n")
        self.assertEqual((self.work / "function-usb-wake").read_text(), "enabled\n")
        self.assertEqual((self.work / "rtc/device/power/wakeup").read_text(), "disabled\n")
        self.assertEqual(alarm.read_text(), "-m disable\n")

    def test_signal_trap_restores_pm_test_before_terminating(self):
        result = self.run_functions("OLD_PM_TEST=none; PM_TEST_CHANGED=1; kill -TERM $$")
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual((self.work / "function-pm-test").read_text(), "none\n")

    def test_failed_cleanup_cannot_emit_a_successful_exit_marker(self):
        path = self.work / "function-pm-test"
        log = self.work / "cleanup-failed.log"
        result = self.run_functions(
            f"rm {shlex.quote(str(path))}; mkdir {shlex.quote(str(path))}\n"
            f"LOG={shlex.quote(str(log))}; LOG_STARTED=1; sync() {{ :; }}\n"
            "OLD_PM_TEST=none; PM_TEST_CHANGED=1; exit 0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("RESULT: RUN EXIT 1\nRESULT: done", log.read_text())
        self.assertNotIn("RESULT: RUN EXIT 0", log.read_text())

    def test_power_preflight_refuses_global_regulator_preservation(self):
        result = self.run_functions(
            "printf '%s\\n' 'regulator_ignore_unused clk_ignore_unused' >\"$CMDLINE\"\n"
            "power_check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("regulator_ignore_unused still set", result.stdout)
        self.assertNotIn("POWER PASS", result.stdout)

    def test_real_sleep_requires_current_cycle_rtc_and_requested_duration(self):
        valid = "PM: suspend entry (deep)\nPM: suspend exit\n"
        cases = (
            ("", 0, 25, 1, 2, "", 1),
            (valid, 1, 25, 1, 2, "", 1),
            (valid + "Wakeup pending. Abort CPU freeze\n", 0, 25, 1, 2, "", 1),
            (valid, 0, 3, 1, 2, "", 1),
            (valid, 0, 25, -1, -1, "", 1),
            (valid, 0, 25, 1, 1, "", 1),
            (valid, 0, 25, 1, 2, "1234567", 1),
            (valid.replace("deep", "s2idle"), 0, 25, 1, 2, "", 1),
            (valid, 0, 25, 1, 2, "", 0),
        )
        for text, status, elapsed, before, after, alarm, expected in cases:
            with self.subTest(text=text, status=status, elapsed=elapsed, alarm=alarm):
                cycle = self.work / "cycle.log"
                cycle.write_text(text)
                result = self.run_functions(
                    f"MODE=mem; SECONDS_TO_SLEEP=25; CYCLE_LOG={shlex.quote(str(cycle))}\n"
                    f"real_sleep_check {status} {elapsed} {before} {after} {shlex.quote(alarm)}")
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertIn("SUSPEND mem " + ("FAIL:" if expected else "PASS:"), result.stdout)

    def test_rtc_counter_excludes_other_pmic_irqs_and_hwirq_number(self):
        result = self.run_functions("rtc_irq_count", interrupts=(
            "           CPU0 CPU1\n"
            " 150:       200   4 mt6358-irq 63 Edge other-pmic\n"
            " 151:         2   3 mt6358-irq 64 Edge mt6397-rtc\n"))
        self.assertEqual(result.stdout.strip(), "5")

    def test_rtc_counter_rejects_missing_child_irq(self):
        result = self.run_functions("rtc_irq_count", interrupts=(
            " 150: 200 4 mt6358-irq 63 Edge other-pmic\n"))
        self.assertEqual(result.stdout.strip(), "-1")

    def test_wowlan_query_uses_the_interfaces_wiphy(self):
        wiphy = self.work / "phy-test"
        wiphy.mkdir()
        result = self.run_functions(
            'readlink() { [ "$*" = "-f /sys/class/net/wlan0/phy80211" ] || return 1; '
            f"printf '%s\\n' {shlex.quote(str(wiphy))}; }}\n"
            'iw() { [ "$*" = "phy phy-test wowlan show" ] || return 1; '
            "echo 'WoWLAN is disabled.'; }\nwowlan_show wlan0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "WoWLAN is disabled.")

    def test_wowlan_query_rejects_missing_wiphy_without_calling_iw(self):
        marker = self.work / "unexpected-iw"
        result = self.run_functions(
            f"readlink() {{ printf '%s\\n' {shlex.quote(str(self.work / 'missing-phy'))}; }}\n"
            f"iw() {{ touch {shlex.quote(str(marker))}; }}\nwowlan_show wlan0")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(marker.exists())

    def test_both_imu_supply_consumers_are_required(self):
        result = self.run_functions(
            "dmesg() { :; }\n"
            "imu_supply_parent() { echo 'vio18 spi2.0-vdd'; }\n"
            "vcn33_check() { return 0; }\ngpu_supply_check() { return 0; }\npower_check")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("POWER PASS", result.stdout)

    def test_archived_regulator_tree_has_correct_imu_parent(self):
        archive = (ROOT / "artifacts/pecm30-sleep-selftest-20261127-144030/preflight.log")
        summary = archive.read_text().split("--- regulators ---\n", 1)[1]
        summary = summary.split("--- regulator errors ---", 1)[0]
        fixture = self.work / "regulators"
        fixture.write_text(summary)
        result = self.run_functions(
            f"REG_SUMMARY={shlex.quote(str(fixture))}\n"
            "dmesg() { :; }\ngpu_supply_check() { return 0; }\npower_check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("POWER PASS", result.stdout)

    def test_gpu_supply_preflight_requires_both_domain_consumers(self):
        fixture = self.work / "gpu-regulators"
        for missing in ("", "vproc1", "vsram_md"):
            with self.subTest(missing=missing):
                contents = ""
                for rail in ("vproc1", "vsram_md"):
                    contents += f"    {rail} 0 1 0 normal 750mV 0mA 750mV 831mV\n"
                    if rail != missing:
                        contents += "       10006000.syscon:power-controller-domain 0 0mA 0mV 0mV\n"
                fixture.write_text(contents)
                result = self.run_functions(f"REG_SUMMARY={shlex.quote(str(fixture))}\ngpu_supply_check")
                self.assertEqual(result.returncode, 1 if missing else 0, result.stdout + result.stderr)

    def test_current_dtb_passes_and_old_peripheral_dtb_is_rejected(self):
        BOOT.validate_power_supplies(
            ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb")
        with self.assertRaisesRegex(ValueError, "missing"):
            BOOT.validate_power_supplies(ROOT / "out/pecm30-debug-peripheral-wdt.dtb")

    def test_boot_dtb_requires_explicit_vrf12_hold(self):
        candidate = self.work / "missing-vrf12-hold.dtb"
        source_dtb = ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb"
        candidate.write_bytes(source_dtb.read_bytes())
        subprocess.run(["fdtput", "-d", str(candidate),
                        "/soc/pwrap@10026000/pmic/regulators/ldo_vrf12",
                        "regulator-always-on"], check=True)
        with self.assertRaisesRegex(ValueError, "ldo_vrf12/regulator-always-on"):
            BOOT.validate_power_supplies(candidate)

    def test_boot_dtb_requires_gpu_sram_consumer_and_reciprocal_coupling(self):
        source_dtb = ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb"
        domain = "/soc/syscon@10006000/power-controller/power-domain@0/power-domain@1"
        regulators = "/soc/pwrap@10026000/pmic/regulators"
        for node, attribute in ((domain, "domain-supply"),
                                (regulators + "/buck_vproc1", "regulator-coupled-with"),
                                (regulators + "/ldo_vsram_md", "regulator-coupled-max-spread")):
            with self.subTest(node=node, attribute=attribute):
                candidate = self.work / "missing-gpu-ownership.dtb"
                candidate.write_bytes(source_dtb.read_bytes())
                subprocess.run(["fdtput", "-d", str(candidate), node, attribute], check=True)
                with self.assertRaises(ValueError):
                    BOOT.validate_power_supplies(candidate)

    def run_host(self, *, arguments=None, **overrides):
        bindir = self.work / "bin"
        bindir.mkdir()
        commands = self.work / "commands"
        ssh = bindir / "ssh"
        ssh.write_text("#!/bin/bash\n"
                       f"printf '%s\\n' \"$*\" >>{shlex.quote(str(commands))}\n"
                       "case \"$*\" in *'sh -s --'*) [ \"${FIXTURE_IDENTITY:-PASS}\" = PASS ] || exit 1 ;; esac\n"
                       "exit 0\n")
        ssh.chmod(0o755)
        scp = bindir / "scp"
        scp.write_text(r'''#!/bin/bash
target="${!#}"
case "$*" in
    *preflight.log*) printf '%s\n' "$FIXTURE_PREFLIGHT" >"$target" ;;
    *rtcalarm.log*) printf '%s\n' "$FIXTURE_RTC" >"$target" ;;
    *devices.log*) printf 'RESULT: PM TEST devices %s\nRESULT: done\n' "$FIXTURE_DEVICES" >"$target" ;;
    *platform.log*) printf 'RESULT: PM TEST platform PASS: fixture\nRESULT: done\n' >"$target" ;;
    *processors.log*) printf 'RESULT: PM TEST processors PASS: fixture\nRESULT: done\n' >"$target" ;;
    *core.log*) printf 'RESULT: PM TEST core PASS: fixture\nRESULT: done\n' >"$target" ;;
    *freeze.log*) printf 'RESULT: SUSPEND freeze %s\nRESULT: done\n' "${FIXTURE_FREEZE:-PASS: fixture}" >"$target" ;;
    *mem.log*) printf 'RESULT: SUSPEND mem %s\nRESULT: done\n' "${FIXTURE_MEM:-PASS: fixture}" >"$target" ;;
esac
case "$target" in
    "$PROJECT_ROOT"/artifacts/*) printf 'RESULT: RUN EXIT %s\n' "${FIXTURE_EXIT:-0}" >>"$target" ;;
esac
exit 0
''')
        scp.chmod(0o755)
        environment = os.environ | {
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "PROJECT_ROOT": str(self.work), "DEVICE_IP": "192.0.2.1",
            "SKIP_FREEZE": "0",
            "FIXTURE_PREFLIGHT": "RESULT: POWER PASS\nRESULT: DEEP PASS\nRESULT: done",
            "FIXTURE_RTC": "RESULT: RTC ALARM FAIL: fixture\nRESULT: done",
            "FIXTURE_DEVICES": "PASS: fixture",
        } | overrides
        environment = {key: value for key, value in environment.items() if value is not None}
        if arguments is None:
            arguments = ["--final", "25"]
        result = subprocess.run(["bash", str(HOST), *arguments],
                                env=environment, capture_output=True, text=True, timeout=5)
        return result, commands.read_text() if commands.exists() else ""

    def test_wrong_phone_is_rejected_before_upload_or_sleep(self):
        result, commands = self.run_host(FIXTURE_IDENTITY="FAIL")
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("sh -s -- 'PECM30TEST000001'", commands)
        self.assertNotIn("'preflight'", commands)
        self.assertNotIn("'pmtest:", commands)
        self.assertNotIn("== upload device script ==", result.stdout)

    def test_failed_device_exit_blocks_following_stages(self):
        result, commands = self.run_host(FIXTURE_EXIT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("state restoration did not finish successfully", result.stderr)
        self.assertNotIn("'rtcalarm'", commands)

    def test_identity_check_precedes_any_test_command(self):
        result, commands = self.run_host()
        self.assertEqual(result.returncode, 3)
        self.assertLess(commands.index("sh -s -- 'PECM30TEST000001'"),
                        commands.index("'preflight'"))

    def test_default_host_run_does_not_request_freeze_or_mem(self):
        result, commands = self.run_host(
            arguments=[], SKIP_FREEZE=None,
            FIXTURE_RTC="RESULT: RTC ALARM PASS: fixture\nRESULT: done")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("'pmtest:core'", commands)
        self.assertNotIn("'freeze'", commands)
        self.assertNotIn("'mem'", commands)

    def test_enabled_freeze_cannot_precede_failed_pm_test(self):
        result, commands = self.run_host(
            FIXTURE_DEVICES="FAIL: fixture",
            FIXTURE_RTC="RESULT: RTC ALARM PASS: fixture\nRESULT: done")
        self.assertEqual(result.returncode, 3)
        self.assertNotIn("'freeze'", commands)

    def test_ssh_options_never_become_remote_commands(self):
        result, commands = self.run_host()
        self.assertEqual(result.returncode, 3)
        for call in commands.splitlines():
            fields = shlex.split(call)
            target = fields.index("alarm@192.0.2.1")
            self.assertNotEqual(fields[target + 1], "-o", call)

    def test_invalid_final_duration_fails_before_any_ssh(self):
        result, commands = self.run_host(arguments=["--final", "0"])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(commands, "")

    def test_ssh_return_alone_cannot_pass_deep_suspend(self):
        result, commands = self.run_host(
            SKIP_FREEZE="1", FIXTURE_MEM="FAIL: early wake",
            FIXTURE_RTC="RESULT: RTC ALARM PASS: fixture\nRESULT: done")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("'mem' '25'", commands)
        self.assertIn("SSH availability alone is not a pass", result.stderr)

    def test_failed_freeze_blocks_deep_suspend(self):
        result, commands = self.run_host(
            FIXTURE_FREEZE="FAIL: missing cycle",
            FIXTURE_RTC="RESULT: RTC ALARM PASS: fixture\nRESULT: done")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("'freeze'", commands)
        self.assertNotIn("'mem'", commands)

    def test_waiter_allows_expected_offline_window(self):
        source = HOST.read_text()
        waiter = "wait_for_log() {" + source.split("wait_for_log() {", 1)[1].split(
            "\nrun_mode() {", 1)[0]
        script = ("set -euo pipefail\nSECONDS=0\nSSH=(fake_ssh)\n"
                  "fake_ssh() { SECONDS=$((SECONDS + 1)); [ \"$SECONDS\" -ge 40 ] && return 0; return 255; }\n"
                  "sleep() { SECONDS=$((SECONDS + 1)); }\n" + waiter +
                  "\nwait_for_log fake.log 100 75\nprintf '%s\\n' \"$SECONDS\"\n")
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(int(result.stdout.strip()), 40)

    def test_mode_windows_allow_wifi_reassociation_after_resume(self):
        source = HOST.read_text().split("run_mode() {", 1)[1]
        mode_case = 'case "$mode" in' + source.split('case "$mode" in', 1)[1]
        mode_case = mode_case.split("\tesac", 1)[0] + "\tesac\n"
        for mode, seconds, minimum in (("pmtest:core", 8, 60),
                                       ("freeze", 20, 80), ("mem", 25, 85)):
            with self.subTest(mode=mode):
                command = (f"mode={shlex.quote(mode)}; seconds={seconds}; "
                           "timeout=150; offline=0\n" + mode_case +
                           "printf '%s\\n' \"$offline\"\n")
                result = subprocess.run(["bash", "-c", command], check=True,
                                        capture_output=True, text=True)
                self.assertGreaterEqual(int(result.stdout.strip()), minimum)

    def test_host_requires_positive_preflight_results(self):
        result, commands = self.run_host(FIXTURE_PREFLIGHT="RESULT: done")
        self.assertEqual(result.returncode, 3)
        self.assertNotIn("'rtcalarm'", commands)
        self.assertNotIn("'mem'", commands)

    def test_host_stops_after_failed_stage(self):
        result, commands = self.run_host(FIXTURE_DEVICES="FAIL: fixture")
        self.assertEqual(result.returncode, 3)
        self.assertNotIn("'pmtest:processors'", commands)
        self.assertNotIn("'mem'", commands)

    def test_rtc_failure_skips_freeze_and_blocks_deep(self):
        result, commands = self.run_host()
        self.assertEqual(result.returncode, 3)
        self.assertIn("'pmtest:core'", commands)
        self.assertNotIn("'freeze'", commands)
        self.assertNotIn("'mem'", commands)

    def test_fastbootd_reboots_before_any_boot_upload(self):
        commands = self.work / "commands"
        state = self.work / "state"
        bindir = self.work / "bin"
        bindir.mkdir()
        fastboot = bindir / "fastboot"
        fastboot.write_text(
            "#!/bin/bash\n"
            f"printf '%s\\n' \"$*\" >>{shlex.quote(str(commands))}\n"
            "case \"$*\" in\n"
            "devices) echo 'PECM30TEST000001 fastboot' ;;\n"
            f"*'getvar is-userspace') if [ -e {shlex.quote(str(state))} ]; then "
            "echo 'is-userspace: no' >&2; else echo 'is-userspace: yes' >&2; fi ;;\n"
            f"*'reboot bootloader') touch {shlex.quote(str(state))} ;;\n"
            "*'boot '*) exit 7 ;;\n"
            "*) exit 9 ;;\nesac\n")
        fastboot.chmod(0o755)
        sleeper = bindir / "sleep"
        sleeper.write_text("#!/bin/sh\nexit 0\n")
        sleeper.chmod(0o755)
        image = self.work / "test.img"
        image.touch()
        script = "\n".join(
            f"ROOT={shlex.quote(str(self.work))}" if line.startswith("ROOT=") else line
            for line in RUNNER.splitlines())
        result = subprocess.run(["bash", "-c", script, "test", str(image), "15"],
                                env=os.environ | {"PATH": f"{bindir}:{os.environ['PATH']}"},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        calls = commands.read_text().splitlines()
        reboot_index = calls.index("-s PECM30TEST000001 reboot bootloader")
        uploads = [index for index, call in enumerate(calls) if " boot " in call]
        self.assertEqual(len(uploads), 1, calls)
        self.assertGreater(uploads[0], reboot_index)

    def test_acm_preflight_default_uses_the_verified_gpu_supply_image(self):
        self.assertIn('IMAGE="${1:-$ROOT/artifacts/boot-rootfs-pm-gpu-sram2-20261203.img}"',
                      RUNNER)

    def test_acm_roundtrip_upload_and_exit_status_with_real_shell(self):
        child, descriptor = pty.fork()
        if child == 0:
            os.execve("/bin/bash", ["bash", "--noprofile", "--norc", "-i"],
                      os.environ | {"PS1": "local # ", "PS2": "> "})
        try:
            with patch.object(ACM.serial, "Serial", return_value=PtySerial(descriptor)):
                shell = ACM.AcmShell("local-pty", shell_timeout=3)
            try:
                code, output = shell.run("printf LOCAL_SHELL_OK", timeout=3)
                self.assertEqual(code, 0, output)
                self.assertIn("LOCAL_SHELL_OK", output)
                code, output = shell.run("false", timeout=3)
                self.assertEqual(code, 1, output)
                source = self.work / "source"
                source.write_bytes(bytes(range(256)) * 100)
                target = self.work / "target"
                code, output = shell.upload(source, str(target))
                self.assertEqual(code, 0, output)
                self.assertEqual(source.read_bytes(), target.read_bytes())
            finally:
                shell.close()
        finally:
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)

    def test_watchdog_probe_keeps_software_state_consistent(self):
        driver = (ROOT / "linux/drivers/watchdog/mtk_wdt.c").read_text()
        function = "static void mtk_wdt_init" + driver.split(
            "static void mtk_wdt_init", 1)[1].split("static int mtk_wdt_stop", 1)[0]
        harness = self.work / "watchdog.c"
        harness.write_text(r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#define __iomem
#define WDT_MODE 0
#define WDT_MODE_EN 1
#define WDOG_HW_RUNNING 0
typedef uint32_t u32;
struct device { void *of_node; };
struct watchdog_device { unsigned long status; struct device *parent; int timeout; };
struct mtk_wdt_dev { void *wdt_base; };
static u32 mode;
static bool disable_boot;
static int stops, timeouts;
static struct mtk_wdt_dev state = { .wdt_base = &mode };
static void *watchdog_get_drvdata(void *device) { return &state; }
static u32 readl(void *address) { return *(u32 *)address; }
static void set_bit(int bit, unsigned long *status) { *status |= 1UL << bit; }
static void clear_bit(int bit, unsigned long *status) { *status &= ~(1UL << bit); }
static bool of_property_read_bool(void *node, const char *property) { return disable_boot; }
static int mtk_wdt_stop(void *device) { mode &= ~WDT_MODE_EN; stops++; return 0; }
static int mtk_wdt_set_timeout(void *device, int timeout) { timeouts++; return 0; }
#define dev_info(...) ((void)0)
''' + function + r'''
int main(void) {
    struct device parent = {0};
    struct watchdog_device watchdog = { .parent = &parent, .timeout = 31 };
    for (int enabled = 0; enabled <= 1; enabled++) {
        for (int disable = 0; disable <= 1; disable++) {
            mode = enabled;
            disable_boot = disable;
            watchdog.status = 0;
            stops = timeouts = 0;
            mtk_wdt_init(&watchdog);
            assert(mode == (enabled && !disable));
            assert(watchdog.status == (unsigned long)(enabled && !disable));
            assert(stops == disable);
            assert(timeouts == (enabled && !disable));
        }
    }
    return 0;
}
''')
        binary = self.work / "watchdog-test"
        subprocess.run(["gcc", "-Wall", "-Werror", "-o", str(binary), str(harness)],
                       check=True, capture_output=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
