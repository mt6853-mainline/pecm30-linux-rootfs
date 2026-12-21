#!/usr/bin/env python3
"""Check device-adapter failure paths without opening a real device or namespace."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("pecm30-cellular-device-test.py")
SPEC = importlib.util.spec_from_file_location("pecm30_cellular_device", SCRIPT)
DEVICE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DEVICE)


def backend():
    instance = DEVICE.DeviceBackend.__new__(DEVICE.DeviceBackend)
    instance.calls = []
    instance.namespace_created = False
    instance.moved = False
    instance.descriptor = 9
    instance.dma_started = False
    instance.mtu_policy = None
    instance.netagent_mtu = None
    instance.log = mock.Mock()
    return instance


class DeviceAdapterTests(unittest.TestCase):
    def test_host_mtu_policy_requires_real_kernel_default_and_driver_limits(self):
        instance = backend()
        instance.moved = True
        instance.namespace_created = True
        instance.evidence = mock.MagicMock()
        link = {"ifname": "ccmni0", "mtu": 1500, "min_mtu": 68, "max_mtu": 1500}
        with mock.patch.object(DEVICE, "command", return_value=json.dumps([link])) as command:
            result = instance.perform("resolve_ipv4_mtu", 8, interface="ccmni0")
        self.assertEqual((result["mtu"], result["origin"], result["network_reported"]),
                         (1500, "official-ccmni-host-default", False))
        self.assertIn("-d", command.call_args.args[0])
        for changed in ({"mtu": 1440}, {"max_mtu": 9000}, {"min_mtu": 0}, {"ifname": "wlan0"}):
            with self.subTest(changed=changed), \
                    mock.patch.object(DEVICE, "command", return_value=json.dumps([{**link, **changed}])), \
                    self.assertRaises(DEVICE.PLAN.PreparationError):
                instance.perform("resolve_ipv4_mtu", 8, interface="ccmni0")

    def test_modem_mtu_event_must_match_kernel_and_is_preserved(self):
        instance = backend()
        instance.moved = True
        instance.namespace_created = True
        instance.evidence = mock.MagicMock()
        instance.netagent_mtu = 1440
        link = {"ifname": "ccmni0", "mtu": 1440, "min_mtu": 68, "max_mtu": 1500}
        with mock.patch.object(DEVICE, "command", return_value=json.dumps([link])):
            result = instance.perform("resolve_ipv4_mtu", 8, interface="ccmni0")
        self.assertEqual((result["mtu"], result["origin"], result["network_reported"]), (1440, "netagent-eif", True))
        with mock.patch.object(DEVICE, "command", return_value=json.dumps([{**link, "mtu": 1500}])), \
                self.assertRaises(DEVICE.PLAN.PreparationError):
            instance.perform("resolve_ipv4_mtu", 8, interface="ccmni0")

    def test_mtu_policy_requires_owned_namespace(self):
        with mock.patch.object(DEVICE, "command") as command, self.assertRaises(DEVICE.PLAN.PreparationError):
            backend().perform("resolve_ipv4_mtu", 8, interface="ccmni0")
        command.assert_not_called()

    def test_configuration_refuses_conflicting_netagent_mtu_before_changes(self):
        instance = backend()
        instance.netagent_mtu = 1440
        policy = {"mtu": 1500, "origin": "epdn-mtu", "network_reported": True}
        with mock.patch.object(DEVICE, "command") as command, self.assertRaises(DEVICE.PLAN.PreparationError):
            instance.perform("configure", 8, mtu_policy=policy, commands=[])
        command.assert_not_called()

    def test_default_cli_never_accesses_hardware(self):
        result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, check=True)
        self.assertIn('"hardware_access": false', result.stdout)

    def test_identity_failure_precedes_directory_or_device_access(self):
        with mock.patch.object(Path, "read_text", return_value="androidboot.serialno=unrelated"), \
                mock.patch.object(Path, "mkdir") as mkdir, mock.patch.object(DEVICE.os, "open") as open_device:
            with self.assertRaisesRegex(ValueError, "serial mismatch"):
                DEVICE.DeviceBackend("1.1.1.1", Path("/unused"))
            mkdir.assert_not_called()
            open_device.assert_not_called()

    def test_command_errors_and_timeouts_do_not_leak_raw_output(self):
        failure = subprocess.CompletedProcess(["ip"], 1, "secret-response", "private-response")
        with mock.patch.object(DEVICE.subprocess, "run", return_value=failure):
            with self.assertRaisesRegex(DEVICE.PLAN.PreparationError, "ip failed with exit 1"):
                DEVICE.command(["ip", "netns", "list"])
        with mock.patch.object(DEVICE.subprocess, "run", side_effect=subprocess.TimeoutExpired("ping", 6)):
            with self.assertRaisesRegex(TimeoutError, "ping timed out"):
                DEVICE.command(["ping"], 6)

    def test_modem_exception_refuses_another_at_but_not_dma_stop(self):
        instance = backend()
        with mock.patch.object(DEVICE, "read_parameter", return_value="1"), \
                mock.patch.object(DEVICE.AT, "transact") as transact:
            with self.assertRaises(DEVICE.PLAN.PreparationError):
                instance.at("AT", 1)
            transact.assert_not_called()
        with mock.patch.object(DEVICE, "read_parameter", return_value="run=0 touched=0 pinned=0 fault=1"), \
                mock.patch.object(DEVICE, "PARAMETERS") as parameters:
            self.assertEqual(instance.perform("stop_dma", 8), {"ok": True, "idle": True})
            parameters.__truediv__.return_value.write_text.assert_called_once_with("0\n")

    def test_stopping_requires_all_idle_and_unpinned_fields(self):
        for field in ("run", "touched", "pinned"):
            fields = {"run": 0, "touched": 0, "pinned": 0}
            fields[field] = 1
            status = " ".join(f"{name}={value}" for name, value in fields.items())
            with self.subTest(field=field), mock.patch.object(DEVICE, "PARAMETERS"), \
                    mock.patch.object(DEVICE, "read_parameter", return_value=status):
                self.assertFalse(backend().perform("stop_dma", 8)["idle"])

    def test_at_wait_checks_modem_and_running_dma_health(self):
        for states, message in ((("1",), "modem exception during"),
                                (("0", "N"), "DMA stopped/faulted"),
                                (("0", "Y", "Y"), "DMA stopped/faulted")):
            instance = backend()
            instance.dma_started = True

            def wait(descriptor, text, timeout, health_check):
                self.assertEqual((descriptor, text, timeout), (9, "AT+EPDN=5,\"addr\"", 900))
                health_check()

            with self.subTest(states=states), \
                    mock.patch.object(DEVICE, "read_parameter", side_effect=("0", *states)), \
                    mock.patch.object(DEVICE.AT, "transact", side_effect=wait) as transact:
                with self.assertRaisesRegex(DEVICE.PLAN.PreparationError, message):
                    instance.at('AT+EPDN=5,"addr"', 900)
                transact.assert_called_once()

    def test_dma_tracking_changes_only_after_confirmed_transition(self):
        instance = backend()
        with mock.patch.object(DEVICE, "PARAMETERS"), \
                mock.patch.object(DEVICE, "read_parameter", side_effect=["Y", "run=0 touched=1 pinned=1",
                                                                          "run=0 touched=0 pinned=0"]):
            instance.perform("start_dma", 8)
            self.assertTrue(instance.dma_started)
            self.assertFalse(instance.perform("stop_dma", 8)["idle"])
            self.assertTrue(instance.dma_started)
            self.assertTrue(instance.perform("stop_dma", 8)["idle"])
            self.assertFalse(instance.dma_started)

    def test_expired_gate_is_not_written_after_dma_stopped(self):
        with mock.patch.object(DEVICE, "PARAMETERS") as parameters, \
                mock.patch.object(DEVICE, "read_parameter", return_value="N"):
            self.assertTrue(backend().perform("close_gate", 8)["ok"])
            parameters.__truediv__.return_value.write_text.assert_not_called()

    def test_source_binding_never_accepts_budget_reset_or_armed_gate(self):
        scenarios = (("budget_rx=10 budget_tx=0", "budget_rx=0 budget_tx=0", "192.0.2.5", "N"),
                     ("budget_rx=0 budget_tx=0", "budget_rx=0 budget_tx=0", "192.0.2.5", "Y"),
                     ("budget_rx=0 budget_tx=0", "budget_rx=0 budget_tx=0", "192.0.2.6", "N"))
        for values in scenarios:
            with self.subTest(values=values), mock.patch.object(DEVICE, "PARAMETERS"), \
                    mock.patch.object(DEVICE, "read_parameter", side_effect=("Y", *values)):
                with self.assertRaises(DEVICE.PLAN.PreparationError):
                    backend().perform("bind_source", 8, address="192.0.2.5")

    def test_missing_lhif_mapping_refuses_source_and_probe(self):
        with mock.patch.object(DEVICE, "PARAMETERS") as parameters, \
                mock.patch.object(DEVICE, "read_parameter", return_value="N"):
            with self.assertRaisesRegex(DEVICE.PLAN.PreparationError, "LHIF queue mapping"):
                backend().perform("bind_source", 8, address="192.0.2.5")
            parameters.__truediv__.return_value.write_text.assert_not_called()

    def test_partially_created_namespace_retains_precise_ownership(self):
        instance = backend()
        with mock.patch.object(DEVICE, "command", side_effect=["", DEVICE.PLAN.PreparationError("sysctl failed")]):
            with self.assertRaises(DEVICE.PLAN.PreparationError):
                instance.perform("isolate", 8)
        self.assertTrue(instance.namespace_created)
        self.assertFalse(instance.moved)
        with mock.patch.object(DEVICE, "command", return_value="") as run_command:
            instance.perform("release_isolation", 8)
            run_command.assert_called_once_with(["ip", "netns", "delete", DEVICE.PLAN.NAMESPACE])
        self.assertFalse(instance.namespace_created)

    def test_failed_namespace_create_never_deletes_existing_namespace(self):
        instance = backend()
        with mock.patch.object(DEVICE, "command", side_effect=DEVICE.PLAN.PreparationError("already exists")):
            with self.assertRaises(DEVICE.PLAN.PreparationError):
                instance.perform("isolate", 8)
        with mock.patch.object(DEVICE, "command") as run_command:
            instance.perform("release_isolation", 8)
            run_command.assert_not_called()

    def test_unknown_operation_does_not_execute_commands(self):
        with mock.patch.object(DEVICE, "command") as run_command:
            with self.assertRaises(DEVICE.PLAN.PreparationError):
                backend().perform("unknown", 8)
            run_command.assert_not_called()

    def test_preprobe_verifies_actual_address_mtu_route_and_closed_gate(self):
        instance = backend()
        instance.moved = True
        instance.namespace_created = True
        instance.target = "1.1.1.1"
        instance.configured_mtu = 1500
        instance.mtu_policy = {"mtu": 1500, "origin": "official-ccmni-host-default", "network_reported": False}
        instance.evidence = mock.MagicMock()
        link = '[{"flags":["UP"],"mtu":1500,"addr_info":[{"family":"inet","local":"10.0.0.2","prefixlen":32}]}]'
        route = '[{"dev":"ccmni0","prefsrc":"10.0.0.2"}]'
        parameters = {"status":"budget_tx=0", "run":"Y", "probe":"N", "faulted":"N",
                      "lhif_mapping":"Y", "probe_source":"10.0.0.2", "tx_bytes":"0", "md_exceptions":"0"}
        with mock.patch.object(DEVICE, "command", side_effect=[link, route]), \
                mock.patch.object(DEVICE, "read_parameter", side_effect=lambda name, *parent: parameters[name]):
            self.assertTrue(instance.perform("verify_preprobe", 8, interface="ccmni0", address="10.0.0.2")["ok"])
        instance.evidence.__truediv__.return_value.write_text.assert_called_once()
        for changed in ("probe", "run", "tx_bytes"):
            values = {**parameters, changed:"Y" if changed == "probe" else "1"}
            with mock.patch.object(DEVICE, "command", side_effect=[link, route]), \
                    mock.patch.object(DEVICE, "read_parameter", side_effect=lambda name, *parent: values[name]), \
                    self.assertRaises(DEVICE.PLAN.PreparationError):
                instance.perform("verify_preprobe", 8, interface="ccmni0", address="10.0.0.2")

    def test_preprobe_rejects_foreign_namespace_without_running_commands(self):
        with mock.patch.object(DEVICE, "command") as command, self.assertRaises(DEVICE.PLAN.PreparationError):
            backend().perform("verify_preprobe", 8, interface="ccmni0", address="10.0.0.2")
        command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
