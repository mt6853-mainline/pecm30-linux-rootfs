#!/usr/bin/env python3
"""No-hardware checks for explicit recovery, ownership and truthful preparation results."""

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("pecm30-cellular-prepare-session.py")
SPEC = importlib.util.spec_from_file_location("pecm30_safe_session", SCRIPT)
SAFE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SAFE)
IDLE = "run=0 touched=0 pinned=0 budget_tx=0 budget_rx=0 md_pit_init=4000008f"
REGISTERED = {"state": "registered", "registration": "home", "packet_service": "attached", "bearers": []}
POLICY = {"mtu": 1500, "origin": "official-ccmni-host-default", "network_reported": False}
PREPARED = {"preprobe_ready": True, "replay_passed": True, "real_ip_tested": False,
            "cleanup_errors": [], "pending_aids": [], "retain_dma_owner": False,
            "retain_isolation": False, "actions": [{"operation": "verify_preprobe"}],
            "mtu_policy": POLICY, "raw_restored": False, "cold_recovery_required": True}
SNAPSHOT = {"gate_closed": True, "tx_bytes": 0, "mtu_policy": POLICY}


def parameters(name, *parent):
    values = {"run": "N", "probe": "N", "faulted": "N", "probe_source": "0.0.0.0",
              "probe_target": "1.1.1.1",
              "tx_bytes": "0", "rx_bytes": "0", "status": IDLE,
              "at_char_active": "N", "at_tty_active": "N", "md_exceptions": "0", "ccism_hs2_seen": "Y"}
    return values[name]


class SessionTests(unittest.TestCase):
    def test_default_cli_does_not_touch_hardware_or_reset(self):
        output = subprocess.check_output([sys.executable, str(SCRIPT)], text=True)
        self.assertEqual(json.loads(output), {"hardware_access": False, "ip_probe": False, "cold_reset": False})

    def test_execution_requires_explicit_cold_recovery_and_paths(self):
        for arguments in (("--execute",), ("--execute", "--recover-cold")):
            result = subprocess.run([sys.executable, str(SCRIPT), *arguments], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("requires --recover-cold", result.stderr)

    def test_preparation_proof_is_independent_of_failed_native_mux_exit(self):
        self.assertTrue(SAFE.preparation_verified(PREPARED, SNAPSHOT))
        for changed in ({"preprobe_ready": False}, {"real_ip_tested": True}, {"cleanup_errors": ["failed"]},
                        {"pending_aids": [1]}, {"retain_dma_owner": True}, {"retain_isolation": True},
                        {"actions": [{"operation": "arm_probe"}]}, {"actions": []}):
            with self.subTest(changed=changed):
                self.assertFalse(SAFE.preparation_verified({**PREPARED, **changed}, SNAPSHOT))
        for changed in ({"gate_closed": False}, {"tx_bytes": 44}, {"mtu_policy": {}},
                        {"mtu_policy": {**POLICY, "network_reported": True}}):
            self.assertFalse(SAFE.preparation_verified(PREPARED, {**SNAPSHOT, **changed}))

    def test_busy_dma_or_at_owner_always_refuses_reset(self):
        for changed, value in (("status", "run=0 touched=1 pinned=0"), ("status", "run=0 touched=0 pinned=1"),
                               ("status", "run=1 touched=1 pinned=1"), ("probe", "Y"),
                               ("at_char_active", "Y"), ("at_tty_active", "Y")):
            def read(name, *parent):
                return value if name == changed else parameters(name, *parent)
            with self.subTest(changed=changed, value=value), \
                    mock.patch.object(SAFE.DEVICE, "read_parameter", side_effect=read), \
                    self.assertRaises(SAFE.PLAN.PreparationError):
                SAFE.require_idle()

    def run_synthetic_session(self, preparation=None, fail_unload=False, fail_reset=False, md_receive_ready=True):
        root = SCRIPT.parents[1] / "out/pecm30-cellular-session-tests"
        root.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            directory = Path(temporary)
            loader = directory / "loader.ko"
            dpmaif = directory / "dpmaif.ko"
            loader.write_bytes(b"synthetic loader")
            dpmaif.write_bytes(b"synthetic dpmaif")
            evidence = directory / "evidence"
            loaded = [True]
            commands = []
            processes = []

            def command(arguments, timeout=8, allowed=(0,)):
                commands.append(arguments)
                if arguments[:3] == ["modinfo", "-F", "name"]:
                    return "pecm30_md_loader" if arguments[-1] == str(loader) else "pecm30_dpmaif"
                if arguments[:3] == ["modinfo", "-F", "vermagic"]:
                    return os.uname().release
                if arguments == ["systemctl", "is-active", "ModemManager"]:
                    return "inactive"
                if arguments == ["rmmod", "pecm30_dpmaif"]:
                    if fail_unload:
                        raise SAFE.PLAN.PreparationError("normal unload refused")
                    loaded[0] = False
                if arguments and arguments[0] == "insmod":
                    loaded[0] = True
                return ""

            def read(name, *parent):
                if name == "status" and not md_receive_ready:
                    return IDLE.replace("md_pit_init=4000008f", "md_pit_init=00000000")
                return parameters(name, *parent)

            def process(arguments, **options):
                processes.append(arguments)
                if arguments[0] == sys.executable:
                    child = evidence / "prepare"
                    child.mkdir()
                    (child / "result.json").write_text(json.dumps(preparation or PREPARED))
                    (child / "preprobe.json").write_text(json.dumps(SNAPSHOT))
                    return subprocess.CompletedProcess(arguments, 1)
                self.assertEqual(arguments[0], "/usr/local/sbin/pecm30-md-runtime-test")
                self.assertFalse(loaded[0])
                self.assertEqual(arguments[-1], "--cold-scp")
                if fail_reset:
                    raise subprocess.CalledProcessError(1, arguments)
                return subprocess.CompletedProcess(arguments, 0)

            with mock.patch.object(SAFE.DEVICE.AT, "verify_identity"), \
                    mock.patch.object(SAFE.os, "geteuid", return_value=0), \
                    mock.patch.object(SAFE, "LOADER_SHA256", hashlib.sha256(loader.read_bytes()).hexdigest()), \
                    mock.patch.object(SAFE, "DPMAIF_SHA256", hashlib.sha256(dpmaif.read_bytes()).hexdigest()), \
                    mock.patch.object(SAFE.DEVICE, "read_parameter", side_effect=read), \
                    mock.patch.object(SAFE.DEVICE, "PARAMETERS") as parameter_directory, \
                    mock.patch.object(SAFE.DEVICE, "command", side_effect=command), \
                    mock.patch.object(SAFE, "modem_state", return_value=REGISTERED), \
                    mock.patch.object(SAFE, "final_snapshot", return_value={"synthetic": True}), \
                    mock.patch.object(SAFE.subprocess, "run", side_effect=process):
                parameter_directory.exists.side_effect = lambda: loaded[0]
                result = SAFE.run_session(evidence, loader, dpmaif)
            self.assertEqual(json.loads((evidence / "result.json").read_text()), result)
            return result, commands, processes

    def test_cold_recovery_follows_normal_unload_and_preserves_native_failure(self):
        result, commands, processes = self.run_synthetic_session()
        self.assertTrue(result["passed"] and result["preparation_verified"] and result["transport_recovery_verified"])
        self.assertFalse(result["native_raw_restored"] or result["real_ip_tested"])
        self.assertTrue(result["cold_recovery_attempted"] and result["cold_recovery_performed"])
        self.assertEqual(len(processes), 2)
        self.assertIn(["rmmod", "pecm30_dpmaif"], commands)
        self.assertEqual(commands[-1], ["systemctl", "start", "ModemManager"])

    def test_normal_unload_failure_never_resets_or_restarts_mm(self):
        result, commands, processes = self.run_synthetic_session(fail_unload=True)
        self.assertFalse(result["passed"] or result["cold_recovery_attempted"])
        self.assertEqual(len(processes), 1)
        self.assertNotIn(["systemctl", "start", "ModemManager"], commands)

    def test_recovery_failure_is_not_native_restore_or_verified_recovery(self):
        result, commands, _ = self.run_synthetic_session(fail_reset=True)
        self.assertTrue(result["cold_recovery_attempted"])
        self.assertFalse(result["passed"] or result["cold_recovery_performed"] or result["transport_recovery_verified"])
        self.assertNotIn(["systemctl", "start", "ModemManager"], commands)

    def test_failed_preparation_can_recover_but_must_not_pass(self):
        preparation = {**PREPARED, "preprobe_ready": False, "replay_passed": False}
        result, _, _ = self.run_synthetic_session(preparation=preparation)
        self.assertFalse(result["passed"] or result["preparation_verified"])
        self.assertTrue(result["transport_recovery_verified"])

    def test_native_restore_does_not_trigger_unneeded_cold_reset(self):
        preparation = {**PREPARED, "raw_restored": True, "cold_recovery_required": False}
        result, _, processes = self.run_synthetic_session(preparation=preparation)
        self.assertTrue(result["passed"] and result["native_raw_restored"])
        self.assertFalse(result["cold_recovery_attempted"])
        self.assertEqual(len(processes), 1)

    def test_native_raw_ok_does_not_hide_lost_md_receive_configuration(self):
        preparation = {**PREPARED, "raw_restored": True, "cold_recovery_required": False}
        result, _, processes = self.run_synthetic_session(preparation=preparation, md_receive_ready=False)
        self.assertTrue(result["passed"] and result["cold_recovery_performed"])
        self.assertFalse(result["md_receive_initialized_after_stop"])
        self.assertEqual(len(processes), 2)

    def test_final_snapshot_rejects_stale_source_bearer_route_or_unhealthy_dma(self):
        def command(arguments, **options):
            if arguments == ["ip", "netns", "list"]:
                return ""
            if "address" in arguments:
                return '[{"flags":[],"addr_info":[]}]'
            return '[{"dev":"wlan0"}]'

        with mock.patch.object(SAFE.DEVICE, "command", side_effect=command), \
                mock.patch.object(SAFE, "modem_state", return_value=REGISTERED), \
                mock.patch.object(SAFE.DEVICE, "read_parameter", side_effect=parameters):
            self.assertEqual(SAFE.final_snapshot()["modem"], REGISTERED)
        for changed, value in (("probe_source", "10.0.0.2"), ("probe", "Y"), ("status", "run=0 touched=0 pinned=1"),
                               ("md_exceptions", "1"), ("tx_bytes", "44"), ("probe_target", "(null)"),
                               ("status", IDLE.replace("md_pit_init=4000008f", "md_pit_init=00000000"))):
            def read(name, *parent):
                return value if name == changed else parameters(name, *parent)
            with mock.patch.object(SAFE.DEVICE, "command", side_effect=command), \
                    mock.patch.object(SAFE, "modem_state", return_value=REGISTERED), \
                    mock.patch.object(SAFE.DEVICE, "read_parameter", side_effect=read), \
                    self.assertRaises(SAFE.PLAN.PreparationError):
                SAFE.final_snapshot()
        with mock.patch.object(SAFE.DEVICE, "command", return_value='[{"dev":"ccmni0"}]'), \
                mock.patch.object(SAFE, "modem_state", return_value={**REGISTERED, "bearers": ["unexpected"]}), \
                mock.patch.object(SAFE.DEVICE, "read_parameter", side_effect=parameters), \
                self.assertRaises(SAFE.PLAN.PreparationError):
            SAFE.final_snapshot()


if __name__ == "__main__":
    unittest.main()
