#!/usr/bin/env python3
"""Offline future-probe authorization and exact traffic checks; never runs live IP."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("pecm30-cellular-mux-probe.py")
SPEC = importlib.util.spec_from_file_location("pecm30_mux_probe_test", SCRIPT)
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


def backend():
    instance = PROBE.MuxProbeBackend.__new__(PROBE.MuxProbeBackend)
    instance.preprobe_verified = False
    instance.arm_attempted = False
    instance.probe_attempted = False
    instance.tearing_down = False
    instance.target = "1.1.1.1"
    return instance


class ProbeTests(unittest.TestCase):
    def test_ping_count_has_no_deadline_that_overrides_send_count(self):
        command = PROBE.PLAN.probe_command("ccmni0", "1.1.1.1")
        self.assertEqual(command[command.index("-c") + 1], "3")
        self.assertEqual(command[command.index("-W") + 1], "1")
        self.assertNotIn("-w", command)

    def test_full_synthetic_plan_verifies_before_arming_and_keeps_counter_checks(self):
        fixture = json.loads((SCRIPT.parent / "tests/pecm30-cellular-success.json").read_text())
        for fail_verification, bad_counter in ((False, False), (True, False), (False, True)):
            recording = copy.deepcopy(fixture)
            recording["target"] = "1.1.1.1"
            recording["preflight"]["probe_target"] = "1.1.1.1"
            if fail_verification:
                recording["fail_operation"] = "verify_preprobe"
            if bad_counter:
                recording["probe"]["tx_reclaimed"] = 0
            replay = PROBE.PLAN.ReplayBackend(recording)
            instance = backend()

            def perform(owner, operation, timeout, **arguments):
                return replay.perform(operation, timeout, **arguments)

            with mock.patch.object(PROBE.PREPARE.MuxDeviceBackend, "perform", autospec=True, side_effect=perform), \
                    mock.patch.object(PROBE.DEVICE.DeviceBackend, "perform", autospec=True, side_effect=perform), \
                    mock.patch.object(PROBE.DEVICE, "read_parameter", return_value="Y"):
                result = PROBE.PLAN.Session(instance, "1.1.1.1").run(probe=True)
            names = [call["operation"] for call in replay.calls]
            with self.subTest(fail_verification=fail_verification, bad_counter=bad_counter):
                self.assertEqual(result["replay_passed"], not (fail_verification or bad_counter), result)
                self.assertFalse(result["pending_aids"] or result["retain_isolation"])
                if fail_verification:
                    self.assertNotIn("arm_probe", names)
                    self.assertFalse(instance.arm_attempted)
                else:
                    self.assertLess(names.index("verify_preprobe"), names.index("arm_probe"))
                    self.assertEqual(names.count("probe"), 1)
                    self.assertEqual(next(call["command"] for call in replay.calls if call["operation"] == "probe"),
                                     PROBE.PLAN.probe_command("ccmni0", "1.1.1.1"))

    def test_default_cli_is_dry_run_with_fixed_small_budget(self):
        result = json.loads(subprocess.check_output([sys.executable, str(SCRIPT)], text=True))
        self.assertFalse(result["hardware_access"] or result["ip_probe"])
        self.assertEqual(result["future_probe"], {"packets": 3, "payload": 16, "identifier": 6853,
                                                 "seconds": 10, "combined_byte_budget": 65536})

    def test_execute_without_exact_explicit_acceptance_is_refused_before_hardware(self):
        for flags in ([], ["--probe-ip"], ["--probe-ip", "--accept-byte-budget", "65537"],
                      ["--probe-ip", "--accept-byte-budget", "65536", "--evidence", "relative"]):
            result = subprocess.run([sys.executable, str(SCRIPT), "--execute", *flags], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("requires --probe-ip", result.stderr)

    def test_arm_requires_kernel_verification_and_exact_limits_once(self):
        instance = backend()
        with mock.patch.object(PROBE.DEVICE.DeviceBackend, "perform", return_value={"ok": True}) as perform:
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.perform("arm_probe", 8, seconds=10, byte_budget=65536)
            instance.preprobe_verified = True
            for seconds, budget in ((11, 65536), (10, 65537), (9, 65536)):
                with self.assertRaises(PROBE.PLAN.PreparationError):
                    instance.perform("arm_probe", 8, seconds=seconds, byte_budget=budget)
            perform.assert_not_called()
            self.assertTrue(instance.perform("arm_probe", 8, seconds=10, byte_budget=65536)["ok"])
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.perform("arm_probe", 8, seconds=10, byte_budget=65536)
            perform.assert_called_once()

    def test_probe_requires_live_window_exact_command_and_no_repeat(self):
        instance = backend()
        command = PROBE.PLAN.probe_command("ccmni0", "1.1.1.1")
        with mock.patch.object(PROBE.DEVICE.DeviceBackend, "perform", return_value={"synthetic": True}) as perform, \
                mock.patch.object(PROBE.DEVICE, "read_parameter", return_value="Y"):
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.perform("probe", 6, command=command)
            instance.arm_attempted = True
            for changed in (["curl", "https://example.com"], command[:-1] + ["example.com"],
                            ["ping", "-c", "4", "1.1.1.1"]):
                with self.assertRaises(PROBE.PLAN.PreparationError):
                    instance.perform("probe", 6, command=changed)
            perform.assert_not_called()
            self.assertEqual(instance.perform("probe", 6, command=command), {"synthetic": True})
            instance.probe_attempted = True
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.perform("probe", 6, command=command)
            perform.assert_called_once()

    def test_foreign_open_gate_never_passes_health(self):
        instance = backend()
        with mock.patch.object(PROBE.PREPARE.MuxDeviceBackend, "transport_health") as health, \
                mock.patch.object(PROBE.DEVICE, "read_parameter", return_value="Y"):
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.health()
            health.assert_not_called()
            instance.arm_attempted = True
            instance.health()
            health.assert_called_once()
            instance.tearing_down = True
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.health()

    def test_failed_kernel_verification_does_not_authorize_window(self):
        instance = backend()
        with mock.patch.object(PROBE.PREPARE.MuxDeviceBackend, "perform", side_effect=PROBE.PLAN.PreparationError("not verified")):
            with self.assertRaises(PROBE.PLAN.PreparationError):
                instance.perform("verify_preprobe", 8)
        self.assertFalse(instance.preprobe_verified)


if __name__ == "__main__":
    unittest.main()
