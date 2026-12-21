#!/usr/bin/env python3
"""Offline NetAgent ordering, address confirmation and never-probe regressions."""

from collections import deque
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("pecm30-cellular-mux-prepare.py")
SPEC = importlib.util.spec_from_file_location("pecm30_mux_prepare", SCRIPT)
PREP = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PREP
SPEC.loader.exec_module(PREP)
CODEC = PREP.CODEC
ADDRESS6 = "FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01"


def backend():
    instance = PREP.MuxDeviceBackend.__new__(PREP.MuxDeviceBackend)
    instance.moved = True
    instance.namespace_created = True
    instance.dma_started = True
    instance.calls = []
    instance.interface_events = deque()
    instance.ifup = None
    instance.up_acknowledged = False
    instance.down_acknowledged = False
    instance.ifdown_seen = False
    instance.down_ack_terminal = None
    instance.down_completed_by_deactivation = False
    instance.active_aid = None
    instance.mtu_policy = None
    instance.netagent_mtu = None
    instance.auxiliary = None
    instance.auxiliary_kind = None
    instance.tearing_down = False
    instance.servicing = False
    instance.log = mock.Mock()
    instance.evidence = mock.MagicMock()
    instance.mux = PREP.MUX.MuxTransport(-1)
    instance.sent = []
    instance.mux.core = PREP.MUX.MuxCore(instance.sent.append)
    for channel in PREP.MUX.CHANNELS:
        instance.mux.core.open_channel(channel)
        instance.mux.core.feed(CODEC.encode_frame(channel, control=0x73))
    instance.sent.clear()
    return instance


def snapshot(up=True, addresses=True):
    return json.dumps([{"ifname": "ccmni0", "flags": ["UP"] if up else [], "mtu": 1500,
                        "addr_info": [
                            {"family": "inet", "local": "10.0.0.2", "prefixlen": 32},
                            {"family": "inet6", "local": "fe80::1", "prefixlen": 64},
                        ] if addresses else []}])


class NetAgentTests(unittest.TestCase):
    def test_default_cli_never_touches_hardware_or_enables_probe(self):
        output = subprocess.check_output([sys.executable, str(SCRIPT)], text=True)
        self.assertFalse(json.loads(output)["hardware_access"])
        self.assertFalse(json.loads(output)["gate_open_implemented"])

    def test_ip_operations_are_unconditionally_refused(self):
        for operation in ("probe", "arm_probe"):
            with self.assertRaises(PREP.PLAN.PreparationError):
                backend().perform(operation, 8)

    def test_configured_addresses_precede_ifup_ack_on_separate_channel(self):
        instance = backend()
        results = ["", "", "", "", "", snapshot()]
        with mock.patch.object(PREP.DEVICE, "read_parameter", side_effect=["Y", "0"]), \
                mock.patch.object(PREP.DEVICE, "command", side_effect=results) as command:
            instance.event(44, f"+EIF: 100,ifup,3,10.0.0.2,{ADDRESS6},0")
        self.assertEqual(command.call_count, 6)
        encoded = json.dumps(command.call_args_list, default=str)
        for setting in ("accept_ra=0", "autoconf=0", "accept_dad=0", "router_solicitations=0", "nodad", "noprefixroute"):
            self.assertIn(setting, encoded)
        self.assertNotIn("mtu", encoded)
        frame = CODEC.decode_frame(instance.sent[-1])
        self.assertEqual(frame.channel, 45)
        self.assertEqual(frame.payload, b'AT+EIF=100,"ifst","up",3\r')
        self.assertFalse(instance.up_acknowledged)
        instance.mux.core.feed(CODEC.encode_frame(45, b"OK\r\n"))
        instance.service_events()
        self.assertTrue(instance.up_acknowledged)
        self.assertIsNone(instance.auxiliary)

    def test_failed_kernel_configuration_never_sends_ifup_confirmation(self):
        for failure in (OSError("configuration failed"), snapshot(addresses=False), snapshot(up=False)):
            instance = backend()
            results = [failure] if isinstance(failure, OSError) else ["", "", "", "", "", failure]
            with mock.patch.object(PREP.DEVICE, "read_parameter", side_effect=["Y", "0"]), \
                    mock.patch.object(PREP.DEVICE, "command", side_effect=results), \
                    self.assertRaises((OSError, PREP.PLAN.PreparationError)):
                instance.event(44, f"+EIF: 100,ifup,3,10.0.0.2,{ADDRESS6},0")
            self.assertEqual(instance.sent, [])
            self.assertFalse(instance.up_acknowledged)

    def test_failed_ack_is_not_success_and_does_not_leave_a_phantom_transaction(self):
        instance = backend()
        with mock.patch.object(PREP.DEVICE, "read_parameter", side_effect=["Y", "0"]), \
                mock.patch.object(PREP.DEVICE, "command", side_effect=["", "", "", snapshot()]):
            instance.event(1, "+EIF: 100,ifup,1,10.0.0.2,0")
        instance.mux.core.feed(CODEC.encode_frame(45, b"+CME ERROR: 5636\r\n"))
        with self.assertRaises(PREP.PLAN.PreparationError):
            instance.service_events()
        self.assertFalse(instance.up_acknowledged)
        self.assertIsNone(instance.auxiliary)
        self.assertNotIn(45, instance.mux.core.pending)

    def test_lhif_interface_and_event_channel_are_not_guessed(self):
        for values in (("N",), ("Y", "1")):
            instance = backend()
            with mock.patch.object(PREP.DEVICE, "read_parameter", side_effect=values), \
                    mock.patch.object(PREP.DEVICE, "command") as command, \
                    self.assertRaises(PREP.PLAN.PreparationError):
                instance.event(44, "+EIF: 100,ifup,1,10.0.0.2,0")
            command.assert_not_called()
            self.assertFalse(instance.sent)
        with self.assertRaises(PREP.PLAN.PreparationError):
            backend().event(2, "+EIF: 100,ifup,1,10.0.0.2,0")

    def test_command_channel_urc_still_uses_independent_netagent_ack(self):
        instance = backend()
        with mock.patch.object(PREP.DEVICE, "read_parameter", side_effect=["Y", "0"]), \
                mock.patch.object(PREP.DEVICE, "command", side_effect=["", "", "", snapshot()]):
            instance.event(1, "+EIF: 100,ifup,1,10.0.0.2,0")
        self.assertEqual(CODEC.decode_frame(instance.sent[-1]).channel, 45)

    def test_ifdown_is_not_confirmed_before_cleanup_and_uses_original_family_zero(self):
        instance = backend()
        instance.ifup = CODEC.parse_ifup("+EIF: 100,ifup,1,10.0.0.2,0")
        with self.assertRaises(PREP.PLAN.PreparationError):
            instance.event(44, "+EIF: 100,ifdown,0")
        self.assertFalse(instance.sent)
        instance = backend()
        instance.ifup = CODEC.parse_ifup("+EIF: 100,ifup,1,10.0.0.2,0")
        instance.tearing_down = True
        instance.up_acknowledged = True
        instance.active_aid = 1
        with mock.patch.object(PREP.DEVICE, "command", side_effect=["", snapshot(up=False)]):
            instance.event(44, "+EIF: 100,ifdown,0")
        self.assertEqual(CODEC.decode_frame(instance.sent[-1]).payload, b'AT+EIF=100,"ifst","down",0\r')
        instance.mux.core.feed(CODEC.encode_frame(45, b"OK\r\n"))
        instance.service_events()
        self.assertTrue(instance.down_acknowledged)

    def down_result(self, terminal="+CME ERROR: 5636"):
        instance = backend()
        instance.ifup = CODEC.parse_ifup("+EIF: 100,ifup,1,10.0.0.2,0")
        instance.up_acknowledged = True
        instance.active_aid = 1
        instance.tearing_down = True
        with mock.patch.object(PREP.DEVICE, "command", side_effect=["", snapshot(up=False)]):
            instance.event(1, "+EIF: 100,ifdown,0")
        instance.mux.core.feed(CODEC.encode_frame(45, terminal.encode() + b"\r\n"))
        return instance

    def test_down_5636_is_deferred_until_matching_main_deactivation_and_kernel_down(self):
        instance = self.down_result()
        instance.service_events()
        self.assertFalse(instance.down_acknowledged or instance.down_completed_by_deactivation)
        self.assertEqual(instance.down_ack_terminal, "+CME ERROR: 5636")
        with mock.patch.object(PREP.DEVICE, "command", return_value=snapshot(up=False)), \
                mock.patch.object(PREP.DEVICE, "read_parameter", return_value="N"):
            instance.complete_deactivation(1, b"+CGEV: ME PDN DEACT 1\r\nOK\r\n")
        self.assertTrue(instance.down_completed_by_deactivation)
        self.assertFalse(instance.down_acknowledged)
        self.assertIsNone(instance.active_aid)

    def test_successful_down_ack_remains_distinct_from_deactivation_fallback(self):
        instance = self.down_result("OK")
        instance.service_events()
        with mock.patch.object(PREP.DEVICE, "command", return_value=snapshot(up=False)), \
                mock.patch.object(PREP.DEVICE, "read_parameter", return_value="N"):
            instance.complete_deactivation(1, b"+CGEV: ME PDN DEACT 1\r\nOK\r\n")
        self.assertTrue(instance.down_acknowledged)
        self.assertFalse(instance.down_completed_by_deactivation)

    def test_deferred_down_failure_never_replaces_missing_or_wrong_main_proof(self):
        for response in (b"OK\r\n", b"+CGEV: ME PDN DEACT 2\r\nOK\r\n", b"ERROR\r\n", b""):
            instance = self.down_result()
            instance.service_events()
            with self.subTest(response=response), self.assertRaises((PREP.PLAN.PreparationError, TimeoutError)):
                instance.complete_deactivation(1, response)
            self.assertFalse(instance.down_completed_by_deactivation)
            self.assertEqual(instance.active_aid, 1)

    def test_deactivation_fallback_requires_down_link_and_closed_gate(self):
        for link, gate in ((snapshot(), "N"), (snapshot(up=False), "Y")):
            instance = self.down_result()
            instance.service_events()
            with mock.patch.object(PREP.DEVICE, "command", return_value=link), \
                    mock.patch.object(PREP.DEVICE, "read_parameter", return_value=gate), \
                    self.assertRaises(PREP.PLAN.PreparationError):
                instance.complete_deactivation(1, b"+CGEV: ME PDN DEACT 1\r\nOK\r\n")
            self.assertFalse(instance.down_completed_by_deactivation)

    def test_other_down_errors_and_wrong_transport_are_not_ignored(self):
        for terminal in ("ERROR", "+CME ERROR: 5637"):
            instance = self.down_result(terminal)
            with self.assertRaises(PREP.PLAN.PreparationError):
                instance.service_events()
            self.assertFalse(instance.down_completed_by_deactivation)
        instance = self.down_result()
        with self.assertRaises(PREP.PLAN.PreparationError):
            instance.event(1, "+EIF: 200,ifdown,0")

    def test_mtu_event_preserved_and_late_conflict_fails_closed(self):
        instance = backend()
        instance.ifup = CODEC.parse_ifup("+EIF: 100,ifup,1,10.0.0.2,0")
        with mock.patch.object(PREP.DEVICE, "command"):
            instance.event(1, "+EIF: 100,mtu,1440")
        self.assertEqual(instance.netagent_mtu, 1440)
        instance.mtu_policy = {"mtu": 1440, "origin": "netagent-eif", "network_reported": True}
        with mock.patch.object(PREP.DEVICE, "command") as command, self.assertRaises(PREP.PLAN.PreparationError):
            instance.event(1, "+EIF: 100,mtu,1500")
        command.assert_not_called()

    def test_interface_binding_requires_completed_ack_and_matching_transport_source(self):
        instance = backend()
        instance.settle_events = mock.Mock()
        instance.ifup = CODEC.parse_ifup("+EIF: 100,ifup,1,10.0.0.2,0")
        with mock.patch.object(PREP.DEVICE.DeviceBackend, "perform") as perform:
            for acknowledged, transport, address in ((False, 100, "10.0.0.2"),
                                                     (True, 200, "10.0.0.2"),
                                                     (True, 100, "10.0.0.3")):
                instance.up_acknowledged = acknowledged
                with self.assertRaises(PREP.PLAN.PreparationError):
                    instance.perform("bind_source", 8, transport=transport, address=address)
            perform.assert_not_called()

    def test_ipv4_configuration_updates_previously_confirmed_address(self):
        instance = backend()
        commands = PREP.PLAN.network_commands("ccmni0", "10.0.0.2", "1.1.1.1", 1500)
        with mock.patch.object(PREP.DEVICE.DeviceBackend, "perform", return_value={"ok": True}) as perform:
            instance.perform("configure", 8, commands=commands)
        updated = perform.call_args.kwargs["commands"]
        self.assertEqual(updated[1][4], "replace")
        self.assertEqual(commands[1][4], "add")

    def test_ifdown_and_mtu_parsers_reject_unknown_or_injected_events(self):
        self.assertEqual(CODEC.parse_interface_event("+EIF: 100,ifdown,normal"), ("ifdown", 100, "normal"))
        self.assertEqual(CODEC.parse_interface_event("+EIF: 100,mtu,1500"), ("mtu", 100, 1500))
        for line in ("+EIF: 121,ifdown,0", "+EIF: 100,ifdown,", "+EIF: 100,mtu,1501",
                     "+EIF: 100,mtu,67", "+EIF: 100,mtu,0x500", "+EIF: 100,ifdown,0\rAT",
                     "+EIF: 100,ipchg,1,10.0.0.2"):
            with self.subTest(line=line), self.assertRaises(CODEC.ProtocolError):
                CODEC.parse_interface_event(line)


if __name__ == "__main__":
    unittest.main()
