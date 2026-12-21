#!/usr/bin/env python3
"""Offline protocol, fake-AT lifecycle and safety-failure regression tests."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/pecm30-cellular-plan.py"
FIXTURE = ROOT / "scripts/tests/pecm30-cellular-success.json"
SPEC = importlib.util.spec_from_file_location("pecm30_cellular", SCRIPT)
CELLULAR = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CELLULAR
SPEC.loader.exec_module(CELLULAR)
SUCCESS = json.loads(FIXTURE.read_text())


def reply(wire, command="AT"):
    return CELLULAR.parse_reply(command, wire)


def run_replay(recording):
    backend = CELLULAR.ReplayBackend(recording)
    session = CELLULAR.Session(backend, recording["target"], recording.get("netif", 0))
    return session.run(), backend, session


def commands(backend):
    return [call["command"] for call in backend.calls if call["operation"] == "at"]


def replace_step(recording, index, response):
    recording["at"] = recording["at"][:index + 1] + [copy.deepcopy(SUCCESS["at"][-1])]
    recording["at"][index]["response"] = response


def ipv4_recording():
    recording = copy.deepcopy(SUCCESS)
    recording["at"][9]["response"] = '+EPDN: 5,"new",1,100,0,1,"192.0.2.5"\r\nOK\r\n'
    recording["at"][10]["response"] = '+EPDN: 5,"addr",1,"192.0.2.5"\r\nOK\r\n'
    del recording["at"][11]
    recording["ipv4_mtu_policy"] = {"mtu": 1500, "origin": "official-ccmni-host-default", "network_reported": False}
    return recording


class ProtocolTests(unittest.TestCase):
    def test_official_index_and_ifst_evidence(self):
        evidence = json.loads((ROOT / "artifacts/pecm30-dpmaif-20261207/ril-pdn-codec-evidence.json").read_text())
        functions = evidence["functions"]
        self.assertIn('"default",0', CELLULAR.activation_command())
        self.assertIn('"cmnet",1,"",""', CELLULAR.prepare_commands()[5])
        self.assertIn('"cmnet",2,', CELLULAR.prepare_commands()[6])
        self.assertEqual(evidence["protocol_bitmap"]["values"], [1, 2, 4])
        self.assertTrue(any(" - 1)" in line for line in functions["getCmdIndexFromApnTable"]))
        self.assertTrue(any("a3: 3, a4: 16" in line for line in functions["requestSetupDataCall"]))
        self.assertEqual(4 + 16, 20)

    def test_framing_echo_and_urc(self):
        parsed = reply('AT\r\n+CEREG: 1\r\n+EPDN: 5,"mtu",1,1500\r\nOK\r\n')
        self.assertEqual(parsed.lines, ('+EPDN: 5,"mtu",1,1500',))
        parsed.require_ok()
        parsed = reply('+CGEV: ME PDN ACT 5\r\nOK\r\n+EWIFIPDNACT: 0\r\n+CEREG: 1\r\n')
        self.assertEqual(CELLULAR.activated_aids(parsed), [5])
        for length in range(len("OK\r\n")):
            with self.subTest(length=length), self.assertRaises(TimeoutError):
                reply("OK\r\n"[:length]).require_ok()

    def test_invalid_framing(self):
        for wire in ("OK\r\nOK\r\n", "OK\r\nERROR\r\n", "OK\r\nextra", "ab\rcd\n",
                     "OK\r\nAT\r\n", "OK\r\n+UNKNOWN: 0\r\n", "OK\r\n+CGEV: ME PDN ACT 5\r\n",
                     "\x00\n", "\x7f\n", "非ASCII\n", "x" * 2049 + "\n", "x" * 32769):
            with self.subTest(wire_length=len(wire)), self.assertRaises(CELLULAR.PreparationError):
                reply(wire)

    def test_activation_reason_is_not_deactivate_index(self):
        self.assertEqual(CELLULAR.activated_aids(reply('+CGEV: ME PDN ACT 5,0,6\r\nOK\r\n')), [5])
        for wire in ("OK\r\n", "+CGEV: ME PDN ACT 5\r\n+CGEV: ME PDN ACT 5\r\nOK\r\n",
                     "+CGEV: ME PDN ACT 2147483648\r\nOK\r\n", "+CGEV: ME PDN ACT 5,-1\r\nOK\r\n"):
            with self.subTest(wire=wire), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.activated_aids(reply(wire))
        with self.assertRaisesRegex(CELLULAR.PreparationError, "CME 5841"):
            CELLULAR.activated_aids(reply("+CME ERROR: 5841\r\n"))

    def test_real_pending_activation_urc_is_not_a_result_or_pdn(self):
        wire = "\r\n+EWIFIPDNACT: 0\r\n\r\n+EWIFIPDNACT: 0\r\n"
        parsed = reply(wire)
        self.assertEqual(parsed.lines, ())
        with self.assertRaises(TimeoutError):
            CELLULAR.activated_aids(parsed)
        self.assertEqual(CELLULAR.activated_aids(reply(wire + "+CGEV: ME PDN ACT 5\r\nOK\r\n")), [5])
        recording = copy.deepcopy(SUCCESS)
        replace_step(recording, 8, wire)
        result, transport, _ = run_replay(recording)
        self.assertIn("incomplete", result["error"])
        self.assertTrue(result["activation_uncertain"] and result["channel_resync_required"])
        self.assertEqual(commands(transport)[-1], CELLULAR.activation_command())

    def test_real_activation_and_interface_urc_share_one_read(self):
        wire = ('\r\n+EWIFIPDNACT: 0\r\n\r\n+EWIFIPDNACT: 0\r\n'
                '\r\n+CGEV: ME PDN ACT 1,2\r\n\r\nOK\r\n'
                '\r\n+EIF: 100, ifup, 3, 10.0.0.2, '
                'FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0\r\n')
        self.assertEqual(CELLULAR.activated_aids(reply(wire)), [1])
        self.assertEqual(CELLULAR.activated_aids(reply(wire.replace(' ACT 1,2', ' ACT 5,2'))), [5])
        recording = copy.deepcopy(SUCCESS)
        recording["at"][8]["response"] = wire.replace(' ACT 1,2', ' ACT 5,2')
        result, backend, _ = run_replay(recording)
        self.assertTrue(result["replay_passed"], result)
        self.assertIn('AT+EPDN=5,"ifst",20', commands(backend))

    def test_binding_maps_transport_not_aid(self):
        binding = CELLULAR.parse_binding(reply(SUCCESS["at"][9]["response"]), 5)
        self.assertEqual((binding.aid, binding.transport, binding.interface, binding.address6),
                         (5, 100, 0, "2001:db8::5/64"))
        self.assertEqual(CELLULAR.parse_addresses(reply(SUCCESS["at"][10]["response"]), binding), "192.0.2.5")
        self.assertEqual(CELLULAR.parse_mtu(reply(SUCCESS["at"][11]["response"]), binding), 1500)

    def test_original_ril_network_urc_is_not_an_activation_result(self):
        wire = ('+EDMFAPP: 2,1014,"46000",41,504990,92,73,11,9143685122,1,0,0,0\r\n'
                '+CGEV: ME PDN ACT 1,2\r\nOK\r\n')
        self.assertEqual(CELLULAR.activated_aids(reply(wire)), [1])
        with self.assertRaises(CELLULAR.PreparationError):
            CELLULAR.activated_aids(reply(wire.replace("+EDMFAPP:", "+EDMFAPX:")))

    def test_binding_rejects_unknown_or_ambiguous_rows(self):
        for row in ('6,"new",1,0,1500,1,"192.0.2.5"', '5,"update",0,1,"192.0.2.5"',
                    '5,"new",2,0,1500,1,"192.0.2.5"', '5,"new",1,121,1500,1,"192.0.2.5"',
                    '5,"new",1,-1,1500,1,"192.0.2.5"', '5,"new",1,0,1500,2,"192.0.2.5"',
                    '5,"new",1,0,1500,3,"192.0.2.5"', '5,"err",5841',
                    '5,"new",1,0,1500,1,"192.0.2.5"junk'):
            with self.subTest(row=row), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_binding(reply(f"+EPDN: {row}\r\nOK\r\n"), 5)

    def test_address_validation(self):
        for address in ("100.64.0.2", "10.0.0.1", "192.0.2.5"):
            self.assertEqual(CELLULAR.ipv4(address), address)
        for address in ("0.0.0.0", "0.1.2.3", "127.0.0.1", "169.254.1.2", "224.0.0.1",
                        "255.255.255.255", "1.2.3", "1.2.3.4/32", "1.2.3.4\nAT", "01.2.3.4"):
            with self.subTest(address=address), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.ipv4(address)
        for address in ("2001:db8::1", ".".join(["256"] * 16), ".".join(["0"] * 16),
                        ".".join(["32"] * 16) + "/129", ".".join(["32"] * 15)):
            with self.subTest(address=address), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.ipv6(address)

    def test_captured_absent_ipv6_sentinel_only_applies_to_ipv4_binding(self):
        binding = CELLULAR.parse_binding(reply('+EPDN: 1,"new",1,100,0,1,"10.0.0.2"\r\nOK\r\n'), 1)
        sentinel = ".".join(["0"] * 16) + "/0"
        wire = f'+EPDN: 1,"addr",1,"10.0.0.2"\r\n+EPDN: 1,"addr",5,"{sentinel}"\r\nOK\r\n'
        self.assertEqual(CELLULAR.parse_addresses(reply(wire), binding), "10.0.0.2")
        for invalid in (wire.replace(sentinel, sentinel[:-2]),
                        wire.replace(sentinel, sentinel[:-1] + "64"),
                        wire.replace("OK\r\n", f'+EPDN: 1,"addr",5,"{sentinel}"\r\nOK\r\n')):
            with self.subTest(invalid=invalid), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_addresses(reply(invalid), binding)
        dual = CELLULAR.parse_binding(reply(SUCCESS["at"][9]["response"]), 5)
        with self.assertRaises(CELLULAR.PreparationError):
            CELLULAR.parse_addresses(reply(wire.replace('+EPDN: 1,', '+EPDN: 5,').replace('10.0.0.2', '192.0.2.5')), dual)

    def test_contrdp_mtu_fallback_requires_matching_context_apn_and_address(self):
        binding = CELLULAR.parse_binding(reply(SUCCESS["at"][9]["response"]), 5)
        wire = '+CGCONTRDP: 5,5,"cmnet","192.0.2.5.255.255.255.255","192.0.2.1","192.0.2.53","192.0.2.54","","",0,0,1500\r\nOK\r\n'
        self.assertEqual(CELLULAR.parse_contrdp_mtu(reply(wire), binding), 1500)
        for invalid in (wire.replace("5,5,", "6,5,"), wire.replace('"cmnet"', '"ims"'),
                        wire.replace("192.0.2.5.", "192.0.2.6."), wire.replace(",1500", ",0"),
                        wire.replace(",1500", ",1501"), wire.replace("255.255.255.255", "255.0.255.0"),
                        wire.replace(",1500", ""), wire + wire):
            with self.subTest(invalid=invalid), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_contrdp_mtu(reply(invalid), binding)

    def test_epdn_mtu_error_uses_original_ril_contrdp_without_guessing(self):
        recording = copy.deepcopy(SUCCESS)
        recording["at"][11]["response"] = "ERROR\r\n"
        recording["at"].insert(12, {"command": "AT+CGCONTRDP=5", "response":
            '+CGCONTRDP: 5,5,"cmnet","192.0.2.5.255.255.255.255","192.0.2.1","192.0.2.53","192.0.2.54","","",0,0,1500\r\nOK\r\n'})
        transport = CELLULAR.ReplayBackend(recording)
        result = CELLULAR.Session(transport, SUCCESS["target"]).run(probe=False)
        self.assertTrue(result["preprobe_ready"] and result["replay_passed"], result)
        self.assertNotIn("probe", [call["operation"] for call in transport.calls])

    def test_address_and_mtu_are_not_guessed(self):
        binding = CELLULAR.parse_binding(reply(SUCCESS["at"][9]["response"]), 5)
        for wire in ('+EPDN: 5,"addr",1,"192.0.2.6"\r\nOK\r\n',
                     '+EPDN: 6,"addr",1,"192.0.2.5"\r\nOK\r\n',
                     '+EPDN: 5,"addr",1,"192.0.2.5"\r\n+EPDN: 5,"addr",1,"192.0.2.5"\r\nOK\r\n',
                     'OK\r\n'):
            with self.subTest(wire=wire), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_addresses(reply(wire), binding)
        for value in (0, 67, 1501, 65536):
            with self.subTest(mtu=value), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_mtu(reply(f'+EPDN: 5,"mtu",1,{value}\r\nOK\r\n'), binding)
        for rows in ('+EPDN: 5,"mtu",2,1500', '+EPDN: 5,"mtu",1,1500\r\n+EPDN: 5,"mtu",1,1500'):
            with self.subTest(rows=rows), self.assertRaises(CELLULAR.PreparationError):
                CELLULAR.parse_mtu(reply(rows + "\r\nOK\r\n"), binding)


class LifecycleTests(unittest.TestCase):
    def test_ipv4_zero_mtu_uses_explicit_host_policy_without_unsupported_queries(self):
        recording = ipv4_recording()
        transport = CELLULAR.ReplayBackend(recording)
        result = CELLULAR.Session(transport, SUCCESS["target"]).run(probe=False)
        self.assertTrue(result["preprobe_ready"] and result["replay_passed"], result)
        self.assertEqual(result["mtu_policy"], recording["ipv4_mtu_policy"])
        self.assertFalse(any('"mtu"' in command or "CGCONTRDP" in command for command in commands(transport)))
        self.assertNotIn("arm_probe", [call["operation"] for call in transport.calls])

    def test_ipv4_netagent_mtu_is_not_overwritten_by_host_default(self):
        recording = ipv4_recording()
        recording["ipv4_mtu_policy"] = {"mtu": 1440, "origin": "netagent-eif", "network_reported": True}
        transport = CELLULAR.ReplayBackend(recording)
        result = CELLULAR.Session(transport, SUCCESS["target"]).run(probe=False)
        self.assertTrue(result["replay_passed"], result)
        configuration = next(call for call in transport.calls if call["operation"] == "configure")
        self.assertEqual(configuration["commands"][0][-1], "1440")

    def test_ipv4_policy_failure_preserves_cleanup_without_binding_or_probe(self):
        for policy in ({}, {"mtu": 1500, "origin": "guessed", "network_reported": False},
                       {"mtu": 1500, "origin": "official-ccmni-host-default", "network_reported": True},
                       {"mtu": 1440, "origin": "official-ccmni-host-default", "network_reported": False},
                       {"mtu": 1501, "origin": "netagent-eif", "network_reported": True},
                       {"mtu": 1500, "origin": "epdn-mtu", "network_reported": True}):
            recording = ipv4_recording()
            recording["ipv4_mtu_policy"] = policy
            transport = CELLULAR.ReplayBackend(recording)
            result = CELLULAR.Session(transport, SUCCESS["target"]).run(probe=False)
            with self.subTest(policy=policy):
                self.assertFalse(result["replay_passed"])
                self.assertEqual(commands(transport)[-1], "AT+EAPNACT=0,5,1")
                self.assertFalse(result["pending_aids"] or result["retain_isolation"])
                self.assertFalse({"bind_source", "arm_probe", "probe"}.intersection(call["operation"] for call in transport.calls))

    def test_nonzero_modem_mtu_still_requires_consistent_report(self):
        recording = ipv4_recording()
        recording["at"][9]["response"] = recording["at"][9]["response"].replace(",100,0,1,", ",100,1440,1,")
        recording["at"].insert(11, {"command": 'AT+EPDN=5,"mtu"', "response": '+EPDN: 5,"mtu",1,1500\r\nOK\r\n'})
        transport = CELLULAR.ReplayBackend(recording)
        result = CELLULAR.Session(transport, SUCCESS["target"]).run(probe=False)
        self.assertFalse(result["replay_passed"])
        self.assertNotIn("resolve_ipv4_mtu", [call["operation"] for call in transport.calls])

    def test_success_is_explicitly_only_offline(self):
        result, backend, session = run_replay(copy.deepcopy(SUCCESS))
        self.assertTrue(result["replay_passed"], result)
        self.assertFalse(result["hardware_verified"])
        self.assertFalse(result["real_ip_tested"])
        names = [call["operation"] for call in backend.calls]
        self.assertLess(names.index("isolate"), names.index("start_dma"))
        self.assertLess(names.index("bind_source"), names.index("configure"))
        self.assertLess(names.index("configure"), names.index("arm_probe"))
        self.assertLess(names.index("verify_preprobe"), names.index("arm_probe"))
        self.assertLess(names.index("close_gate"), names.index("stop_dma"))
        deactivation = next(index for index, call in enumerate(backend.calls)
                            if call.get("command") == "AT+EAPNACT=0,5,1")
        self.assertLess(names.index("close_gate"), deactivation)
        self.assertLess(deactivation, names.index("stop_dma"))
        self.assertLess(names.index("stop_dma"), names.index("release_isolation"))
        self.assertEqual(commands(backend)[-1], "AT+EAPNACT=0,5,1")
        previous_calls = len(backend.calls)
        session.cleanup()
        self.assertEqual(previous_calls, len(backend.calls))
        with self.assertRaisesRegex(CELLULAR.PreparationError, "single-use"):
            session.run()

    def test_vendor_pdp_deadline_does_not_extend_probe_window(self):
        recording = copy.deepcopy(SUCCESS)
        for step in recording["at"]:
            if step["command"].startswith(("AT+EAPNACT=", "AT+EPDN=")):
                step["elapsed"] = 899
        result, backend, _ = run_replay(recording)
        self.assertTrue(result["replay_passed"], result)
        activation = next(index for index, call in enumerate(backend.calls)
                          if call.get("command") == CELLULAR.activation_command())
        stopping = next(index for index, call in enumerate(backend.calls) if call["operation"] == "stop_dma")
        self.assertLess(activation, stopping)
        self.assertEqual(commands(backend).count(CELLULAR.activation_command()), 1)
        for call in backend.calls:
            if call["operation"] == "at":
                expected = 900 if call["command"].startswith(("AT+EAPNACT=", "AT+EPDN=")) else 8
                self.assertEqual(call["timeout"], expected)
            if call["operation"] == "arm_probe":
                self.assertEqual((call["seconds"], call["byte_budget"]), (10, 65536))

    def test_identity_and_preflight_fail_before_effects(self):
        failures = {"cmdline": "androidboot.serialno=another-device", "hs2": False,
                    "home_registered": False, "attached": False, "exclusive_at": False,
                    "unmanaged": False, "fresh_driver": False, "source_binding_supported": False,
                    "icmp_only_guard": False, "exceptions": 1, "tx_bytes": 1, "rx_bytes": 1,
                    "driver_run": True, "probe_armed": True, "faulted": True, "netif": 1,
                    "probe_target": "203.0.113.1", "probe_source": "192.0.2.5"}
        for field, value in failures.items():
            recording = copy.deepcopy(SUCCESS)
            recording["preflight"][field] = value
            with self.subTest(field=field):
                result, backend, _ = run_replay(recording)
                self.assertFalse(result["replay_passed"])
                self.assertEqual([call["operation"] for call in backend.calls], ["preflight"])
        for cmdline in ("", "androidboot.serialno=" + CELLULAR.SERIAL + "-extra",
                        "androidboot.serialno=" + CELLULAR.SERIAL + " oplusboot.serialno=unrelated"):
            recording = copy.deepcopy(SUCCESS)
            recording["preflight"]["cmdline"] = cmdline
            self.assertFalse(run_replay(recording)[0]["replay_passed"])

    def test_cme_5841_stops_once_without_ip_or_guessed_deactivation(self):
        recording = copy.deepcopy(SUCCESS)
        replace_step(recording, 8, "\r\n+CME ERROR: 5841\r\n")
        recording["at"] = recording["at"][:9]
        result, backend, _ = run_replay(recording)
        self.assertIn("5841", result["error"])
        self.assertEqual(commands(backend).count(CELLULAR.activation_command()), 1)
        self.assertFalse(any(command.startswith("AT+EPDN=") or command.startswith("AT+EAPNACT=0")
                             for command in commands(backend)))
        self.assertFalse(any(call["operation"] in ("configure", "arm_probe", "probe") for call in backend.calls))
        self.assertFalse(result["retain_dma_owner"] or result["retain_isolation"])

    def test_partial_activation_timeout_never_uses_unsynchronized_at(self):
        for response, elapsed, pending in (("", 901, []), ("+CGEV: ME PDN ACT 5\r\n", 0, [5])):
            recording = copy.deepcopy(SUCCESS)
            replace_step(recording, 8, response)
            recording["at"][8]["elapsed"] = elapsed
            result, backend, _ = run_replay(recording)
            self.assertTrue(result["channel_resync_required"])
            self.assertTrue(result["activation_uncertain"])
            self.assertTrue(result["retain_isolation"])
            self.assertFalse(result["retain_dma_owner"])
            self.assertEqual(result["pending_aids"], pending)
            self.assertEqual(commands(backend)[-1], CELLULAR.activation_command())

    def test_timeout_while_apn_locked_does_not_send_another_at(self):
        recording = copy.deepcopy(SUCCESS)
        replace_step(recording, 5, "")
        result, backend, _ = run_replay(recording)
        self.assertTrue(result["apn_locked"] and result["channel_resync_required"])
        self.assertEqual(commands(backend)[-1], CELLULAR.prepare_commands()[5])

    def test_setup_error_unlocks_with_bounded_cleanup(self):
        recording = copy.deepcopy(SUCCESS)
        replace_step(recording, 5, "ERROR\r\n")
        recording["at"][-1] = {"command": "AT+EAPNLOCK=0", "response": "OK\r\n"}
        result, backend, _ = run_replay(recording)
        self.assertFalse(result["apn_locked"] or result["retain_isolation"])
        self.assertEqual(commands(backend)[-1], "AT+EAPNLOCK=0")

    def test_invalid_binding_address_mtu_clean_known_aid(self):
        failures = {9: '+EPDN: 5,"new",1,101,1500,1,"192.0.2.5"\r\nOK\r\n',
                    10: '+EPDN: 5,"addr",1,"0.0.0.0"\r\nOK\r\n',
                    11: '+EPDN: 5,"mtu",1,1501\r\nOK\r\n'}
        for index, response in failures.items():
            recording = copy.deepcopy(SUCCESS)
            replace_step(recording, index, response)
            with self.subTest(index=index):
                result, backend, _ = run_replay(recording)
                self.assertFalse(result["replay_passed"])
                self.assertEqual(commands(backend)[-1], "AT+EAPNACT=0,5,1")
                self.assertFalse(result["retain_isolation"] or result["pending_aids"])
                self.assertFalse(any(call["operation"] == "arm_probe" for call in backend.calls))

    def test_multiple_or_partial_success_cleanup_all_proven_aids(self):
        for terminal in ("OK", "ERROR"):
            recording = copy.deepcopy(SUCCESS)
            replace_step(recording, 8, f"+CGEV: ME PDN ACT 5\r\n+CGEV: ME PDN ACT 6\r\n{terminal}\r\n")
            recording["at"] = recording["at"][:9] + [
                {"command": "AT+EAPNACT=0,6,1", "response": "+CGEV: ME PDN DEACT 6\r\nOK\r\n"},
                copy.deepcopy(SUCCESS["at"][-1])]
            result, backend, _ = run_replay(recording)
            self.assertFalse(result["replay_passed"])
            self.assertEqual(commands(backend)[-2:], ["AT+EAPNACT=0,6,1", "AT+EAPNACT=0,5,1"])
            self.assertFalse(result["pending_aids"])
            if terminal == "ERROR":
                self.assertTrue(result["activation_uncertain"])

    def test_failures_never_skip_stop_or_destroy_active_dma_owner(self):
        for operation in ("isolate", "start_dma", "bind_source", "configure", "arm_probe", "probe",
                          "close_gate", "link_down", "stop_dma", "release_isolation"):
            recording = copy.deepcopy(SUCCESS)
            recording["fail_operation"] = operation
            if operation in ("isolate", "start_dma"):
                recording["at"] = []
            with self.subTest(operation=operation):
                result, backend, _ = run_replay(recording)
                self.assertFalse(result["replay_passed"])
                names = [call["operation"] for call in backend.calls]
                if "start_dma" in names:
                    self.assertIn("stop_dma", names)
                if operation == "stop_dma":
                    self.assertTrue(result["retain_dma_owner"] and result["retain_isolation"])
                    self.assertNotIn("release_isolation", names)
                self.assertLessEqual(names.count("probe"), 1)

    def test_deactivation_failure_preserves_pending_state_without_retry(self):
        for response in ("ERROR\r\n", "OK\r\n", "+CGEV: ME PDN DEACT 6\r\nOK\r\n", ""):
            recording = copy.deepcopy(SUCCESS)
            recording["at"][-1]["response"] = response
            result, backend, _ = run_replay(recording)
            self.assertFalse(result["replay_passed"])
            self.assertEqual(result["pending_aids"], [5])
            self.assertTrue(result["retain_isolation"])
            self.assertEqual(commands(backend).count("AT+EAPNACT=0,5,1"), 1)

    def test_stop_success_without_idle_is_not_safe_to_release(self):
        class UnconfirmedIdle(CELLULAR.ReplayBackend):
            def perform(self, operation, timeout, **arguments):
                result = super().perform(operation, timeout, **arguments)
                if operation == "stop_dma":
                    result["idle"] = False
                return result

        backend = UnconfirmedIdle(copy.deepcopy(SUCCESS))
        result = CELLULAR.Session(backend, SUCCESS["target"]).run()
        self.assertFalse(result["replay_passed"])
        self.assertTrue(result["retain_dma_owner"] and result["retain_isolation"])
        self.assertNotIn("release_isolation", [call["operation"] for call in backend.calls])

    def test_binding_timeout_preserves_aid_without_unsynchronized_cleanup(self):
        for index in (9, 10, 11):
            recording = copy.deepcopy(SUCCESS)
            replace_step(recording, index, "")
            result, backend, _ = run_replay(recording)
            self.assertFalse(result["replay_passed"])
            self.assertEqual(result["pending_aids"], [5])
            self.assertTrue(result["channel_resync_required"] and result["retain_isolation"])
            self.assertFalse(result["retain_dma_owner"])
            self.assertEqual(commands(backend)[-1], recording["at"][index]["command"])

    def test_counters_must_prove_replies_and_dma_completion(self):
        for field, value in (("tx_packets", 4), ("tx_bytes", 131), ("tx_reclaimed", 2),
                             ("net_rx_packets", 0), ("net_rx_bytes", 0), ("ping_replies", 0),
                             ("rx_bytes", 65536), ("rx_bytes", 0), ("exceptions", 1),
                             ("faulted", True), ("tx_packets", True), ("interrupts", -1)):
            recording = copy.deepcopy(SUCCESS)
            recording["probe"][field] = value
            with self.subTest(field=field, value=value):
                result, backend, _ = run_replay(recording)
                self.assertFalse(result["replay_passed"])
                self.assertIn("AT+EAPNACT=0,5,1", commands(backend))
        recording = copy.deepcopy(SUCCESS)
        recording["probe"]["interrupts"] = 0
        result, _, _ = run_replay(recording)
        self.assertTrue(result["replay_passed"])
        self.assertFalse(result["simulated_probe"]["irq_observed"])

    def test_probe_plan_has_only_host_route_and_fixed_icmp(self):
        result, backend, _ = run_replay(copy.deepcopy(SUCCESS))
        self.assertTrue(result["replay_passed"])
        configure = next(call for call in backend.calls if call["operation"] == "configure")
        planned = configure["commands"]
        self.assertEqual(planned[1][-3:], ["192.0.2.5/32", "dev", "ccmni0"])
        self.assertIn("up", planned[2])
        self.assertEqual(planned[3][-5:], ["198.51.100.1/32", "dev", "ccmni0", "src", "192.0.2.5"])
        encoded = json.dumps(planned)
        for forbidden in ("default", "gateway", "resolv", "http", "dhcp"):
            self.assertNotIn(forbidden, encoded)
        probe = next(call for call in backend.calls if call["operation"] == "probe")
        self.assertEqual(probe["timeout"], 6)
        self.assertEqual(probe["command"][6:], ["-n", "-c", "3", "-s", "16", "-e", "6853", "-W", "1",
                                                "-I", "ccmni0", "198.51.100.1"])

    def test_no_implicit_backend_or_extra_transcript(self):
        with self.assertRaises(CELLULAR.PreparationError):
            CELLULAR.ReplayBackend({"synthetic": False})
        recording = copy.deepcopy(SUCCESS)
        recording["at"].append({"command": "AT", "response": "OK\r\n"})
        self.assertFalse(run_replay(recording)[0]["replay_passed"])

    def test_prepare_only_never_arms_gate_or_calls_probe(self):
        backend = CELLULAR.ReplayBackend(copy.deepcopy(SUCCESS))
        result = CELLULAR.Session(backend, SUCCESS["target"]).run(probe=False)
        self.assertTrue(result["replay_passed"] and result["preprobe_ready"], result)
        operations = [call["operation"] for call in backend.calls]
        self.assertIn("verify_preprobe", operations)
        self.assertNotIn("arm_probe", operations)
        self.assertNotIn("probe", operations)
        self.assertNotIn("simulated_probe", result)
        self.assertIn("AT+EAPNACT=0,5,1", commands(backend))

    def test_prepare_only_verification_failure_is_not_ready(self):
        recording = copy.deepcopy(SUCCESS)
        recording["fail_operation"] = "verify_preprobe"
        backend = CELLULAR.ReplayBackend(recording)
        result = CELLULAR.Session(backend, SUCCESS["target"]).run(probe=False)
        self.assertFalse(result["replay_passed"])
        self.assertNotIn("preprobe_ready", result)
        self.assertNotIn("arm_probe", [call["operation"] for call in backend.calls])

    def test_cli_never_calls_hardware_or_exposes_raw_identifiers(self):
        plan = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, check=True)
        self.assertFalse(json.loads(plan.stdout)["live_backend"])
        replay = subprocess.run([sys.executable, str(SCRIPT), "--replay", str(FIXTURE)],
                                capture_output=True, text=True, check=True)
        report = json.loads(replay.stdout)
        self.assertTrue(report["replay_passed"])
        self.assertFalse(report["hardware_verified"] or report["real_ip_tested"])
        source = SCRIPT.read_text()
        for forbidden in ("import socket", "import subprocess", "os.open(", "/dev/ccci", "ssh "):
            self.assertNotIn(forbidden, source)

    def test_raw_urcs_are_not_in_report(self):
        recording = copy.deepcopy(SUCCESS)
        recording["at"][8]["response"] = ('+CEREG: 1,"123456789012345"\r\n' +
                                            recording["at"][8]["response"])
        result, backend, _ = run_replay(recording)
        self.assertTrue(result["replay_passed"])
        self.assertNotIn("123456789012345", json.dumps({"result": result, "actions": backend.calls}))

    def test_missing_fields_and_nonfinite_deadlines_fail_closed(self):
        for value in (float("nan"), float("inf"), -1, "8"):
            recording = copy.deepcopy(SUCCESS)
            recording["at"][8]["elapsed"] = value
            result, backend, _ = run_replay(recording)
            self.assertFalse(result["replay_passed"])
            self.assertTrue(result["activation_uncertain"] and result["channel_resync_required"])
            self.assertEqual(commands(backend)[-1], CELLULAR.activation_command())
        for field in ("cmdline", "hs2", "exceptions", "probe_target", "probe_source", "driver_run"):
            recording = copy.deepcopy(SUCCESS)
            del recording["preflight"][field]
            result, backend, _ = run_replay(recording)
            self.assertFalse(result["replay_passed"])
            self.assertEqual([call["operation"] for call in backend.calls], ["preflight"])


if __name__ == "__main__":
    unittest.main()
