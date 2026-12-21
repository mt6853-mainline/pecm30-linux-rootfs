#!/usr/bin/env python3
"""Offline native-MM integration checks; synthetic transport/kernel, no radio access."""

from collections import deque
import configparser
from contextlib import ExitStack
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/pecm30-cellular-mm-worker.py"
SPEC = importlib.util.spec_from_file_location("pecm30_mm_worker_test", SCRIPT)
WORKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKER)
MUX_SPEC = importlib.util.spec_from_file_location("pecm30_gsm_attach_test", ROOT / "scripts/pecm30-gsm-mux.py")
ATTACH = importlib.util.module_from_spec(MUX_SPEC)
MUX_SPEC.loader.exec_module(ATTACH)
BINDING = 'f28fd3ef-a2e8-4bce-9f8d-015d362c09a0:PECM30TEST000001:43663:44372:1'
RECEIPT = f'APN_READY\tcmnet\t1\t{WORKER.encode(BINDING)}'


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.events = []
        self.transport = WORKER.MMTransport(lambda: None, lambda *event: self.events.append(event),
            emit=lambda line, **options: self.sent.append(line), clock=lambda: 10,
            binding_loader=lambda: BINDING)
        self.transport.feed(RECEIPT)

    def test_missing_receipt_blocks_at_and_cancellation_remains_local(self):
        transport = WORKER.MMTransport(lambda: None, lambda *event: None,
            emit=lambda line, **options: self.sent.append(line), binding_loader=lambda: BINDING)
        with self.assertRaises(ValueError):
            transport.begin(1, 'AT', 8)
        transport.feed('CANCEL')
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            transport.wait_apn()
        self.assertEqual(self.sent, [])

    def test_old_parent_receipt_timeout_has_no_at_or_identity_access(self):
        clock = [0]
        binding_loader = mock.Mock(return_value=BINDING)
        transport = WORKER.MMTransport(lambda: None, lambda *event: None,
            emit=lambda line, **options: self.sent.append(line), clock=lambda: clock[0],
            binding_loader=binding_loader)
        transport.pump = lambda: clock.__setitem__(0, clock[0] + 1)
        with self.assertRaises(TimeoutError):
            transport.wait_apn()
        self.assertEqual(self.sent, [])
        binding_loader.assert_not_called()

    def test_receipt_is_unique_strict_and_bound_to_original_incarnation(self):
        for receipt in (RECEIPT, RECEIPT.replace('cmnet', 'ims'), RECEIPT.replace('\t1\t', '\t2\t'),
                        'APN_READY\tcmnet\t1\t!!!!'):
            with self.subTest(receipt=receipt), self.assertRaises(ValueError):
                self.transport.feed(receipt)
        self.transport.binding_loader = lambda: BINDING[:-1] + '2'
        with self.assertRaises(ValueError):
            self.transport.begin(1, 'AT', 8)
        self.assertEqual(self.sent, [])

    def test_invalid_receipts_never_authorize_commands(self):
        invalid = (BINDING.upper(), BINDING.replace(':43663:', ':0:'), BINDING + ':1',
                   BINDING.replace(':1', ':01'), BINDING.replace('PECM30TEST000001', 'other'),
                   BINDING[:-1] + str(2**64), 'not-a-uuid:PECM30TEST000001:1:2:3')
        for binding in invalid:
            transport = WORKER.MMTransport(lambda: None, lambda *event: None,
                binding_loader=lambda: BINDING)
            with self.subTest(binding=binding), self.assertRaises(ValueError):
                transport.feed(f'APN_READY\tcmnet\t1\t{WORKER.encode(binding)}')
            self.assertIsNone(transport.apn_binding)

    def test_old_or_compound_apn_commands_cannot_clear_ims_profiles(self):
        for command in ('AT+EAPNSET', 'AT+EAPNLOCK=1', 'at+eapnset', 'AT+CGATT?;+EAPNSET',
                        'AT+CGATT?+EAPNSET', 'AT+CFUN=0', 'ATD10086;', 'AT+EAPNSET="cmnet",1,"",""'):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.transport.begin(1, command, 8)
        self.assertEqual(self.sent, [])

    def test_physical_receipt_loader_checks_serial_inodes_generation_and_exception(self):
        values = {'/proc/cmdline': 'androidboot.serialno=PECM30TEST000001',
                  '/proc/sys/kernel/random/boot_id': BINDING.split(':')[0],
                  '/sys/module/pecm30_md_resource_owner/parameters/generation': '1',
                  '/sys/module/pecm30_md_loader/parameters/md_exceptions': '0'}
        metadata = {'/sys/module/pecm30_md_resource_owner': mock.Mock(st_mode=stat.S_IFDIR, st_uid=0, st_ino=43663),
                    '/sys/module/pecm30_md_loader': mock.Mock(st_mode=stat.S_IFDIR, st_uid=0, st_ino=44372)}

        class FixturePath(PurePosixPath):
            def read_text(self):
                return values[str(self)]

            def lstat(self):
                return metadata[str(self)]

        with mock.patch.object(WORKER, 'Path', FixturePath):
            self.assertEqual(WORKER.physical_binding(), BINDING)
            for invalid in ('androidboot.serialno=other', values['/proc/cmdline'] + ' oplusboot.serialno=other',
                            values['/proc/cmdline'] + ' ' + values['/proc/cmdline']):
                original = values['/proc/cmdline']
                values['/proc/cmdline'] = invalid
                with self.assertRaises(ValueError):
                    WORKER.physical_binding()
                values['/proc/cmdline'] = original
            values['/sys/module/pecm30_md_resource_owner/parameters/generation'] = '2'
            self.assertEqual(WORKER.physical_binding(), BINDING[:-1] + '2')
            values['/sys/module/pecm30_md_loader/parameters/md_exceptions'] = '1'
            with self.assertRaises(ValueError):
                WORKER.physical_binding()
            values['/sys/module/pecm30_md_loader/parameters/md_exceptions'] = '0'
            metadata['/sys/module/pecm30_md_loader'].st_mode = stat.S_IFLNK
            with self.assertRaises(ValueError):
                WORKER.physical_binding()

    def test_primary_and_auxiliary_are_independently_owned(self):
        primary = self.transport.begin(1, 'AT+EPDN=1,"addr"', 900)
        auxiliary = self.transport.begin(45, 'AT+EIF=100,"ifst","up",1', 8)
        self.transport.feed("RESULT\t45\tOK\t")
        self.assertEqual(auxiliary.terminal, "OK")
        self.assertIsNone(primary.terminal)
        self.transport.feed(f"URC\t1\t{WORKER.encode('+EIF: 100,ifup,1,10.2.3.4,0')}")
        self.assertEqual(len(self.events), 1)
        self.transport.feed(f"RESULT\t1\tOK\t{WORKER.encode('+EPDN: 1, "addr", 1, "10.2.3.4"')}")
        self.assertIn(b'+EPDN:', self.transport.result(1)[0])

    def test_actual_pdn_urc_is_preserved_before_terminal(self):
        self.transport.begin(1, WORKER.PLAN.activation_command(), 900)
        self.transport.feed(f"URC\t1\t{WORKER.encode('+CGEV: ME PDN ACT 1,2')}")
        self.transport.feed("RESULT\t1\tOK\t")
        wire, terminal = self.transport.result(1)
        self.assertEqual(terminal, "OK")
        self.assertEqual(WORKER.PLAN.activated_aids(WORKER.PLAN.parse_reply(WORKER.PLAN.activation_command(), wire.decode())), [1])

    def test_transport_error_is_not_a_synchronized_error_terminal(self):
        self.transport.begin(1, "AT+CGATT?", 8)
        with self.assertRaises(TimeoutError):
            self.transport.feed("RESULT\t1\tTRANSPORT_ERROR\t")

    def test_unowned_duplicate_or_urc_command_channels_are_rejected(self):
        for channel in (0, 44, 2, 46):
            with self.assertRaises(ValueError):
                self.transport.begin(channel, "AT", 5)
        with self.assertRaises(ValueError):
            self.transport.feed("RESULT\t1\tOK\t")
        self.transport.begin(1, "AT", 5)
        with self.assertRaises(ValueError):
            self.transport.begin(1, "AT", 5)
        self.transport.feed("RESULT\t1\tOK\t")
        with self.assertRaises(ValueError):
            self.transport.feed("RESULT\t1\tOK\t")

    def test_pending_pdn_event_during_other_at_command_fails_closed(self):
        self.transport.begin(1, "AT+CGATT?", 8)
        with self.assertRaises(ValueError):
            self.transport.feed(f"URC\t1\t{WORKER.encode('+CGEV: ME PDN DEACT 1')}")

    def test_cancellation_does_not_abandon_pending_at_completion(self):
        transaction = self.transport.begin(1, WORKER.PLAN.activation_command(), 900)
        self.transport.feed("CANCEL")
        self.assertTrue(self.transport.cancelled)
        self.assertIsNone(transaction.terminal)
        self.transport.feed("RESULT\t1\tOK\t")
        self.assertEqual(self.transport.result(1)[1], "OK")

    def test_deadline_never_retries(self):
        self.transport.begin(1, "AT", 5)
        self.transport.clock = lambda: 21
        with self.assertRaises(TimeoutError):
            self.transport.healthy()
        self.assertEqual(len(self.sent), 1)

    def test_malformed_records_are_rejected(self):
        for line in ("", "RESULT\t45\tOK", "URC\t0\tQQ==", "URC\t44\t!!!!", "OTHER\t1\tOK\t"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.transport.feed(line)


class NativeLifecycleTests(unittest.TestCase):
    def test_missing_or_stale_receipt_cannot_start_or_teardown_dma(self):
        backend = WORKER.NativeBackend.__new__(WORKER.NativeBackend)
        backend.mux = WORKER.MMTransport(lambda: None, lambda *event: None, binding_loader=lambda: BINDING)
        backend.mux.feed('CANCEL')
        with mock.patch.object(WORKER.DEVICE, 'command') as command, \
                mock.patch.object(WORKER.DEVICE.DeviceBackend, 'perform') as perform:
            with self.assertRaises(ValueError):
                backend.connect_native()
            backend.mux.feed(RECEIPT)
            backend.mux.binding_loader = lambda: BINDING[:-1] + '2'
            backend.owns_interface = backend.dma_started = True
            backend.active_aid = 1
            with self.assertRaises(ValueError):
                backend.disconnect_native()
            with self.assertRaises(ValueError):
                backend.owned_command(['ip', 'link', 'set', 'ccmni0', 'down'])
            with self.assertRaises(ValueError):
                backend.owned_operation('stop_dma')
        command.assert_not_called()
        perform.assert_not_called()

    def test_preflight_requires_real_mux_owner_fresh_dma_and_home_sim(self):
        backend = WORKER.NativeBackend.__new__(WORKER.NativeBackend)
        marker = mock.Mock()
        marker.stat.return_value = mock.Mock(st_uid=0, st_mode=0o100600)
        marker.read_text.return_value = json.dumps({"serial": WORKER.PLAN.SERIAL, "base": 0,
            "ports": ["gsmtty1", "gsmtty45", "gsmtty44"], "pid": 123, "starttime": "456"})
        process = mock.Mock()
        process.read_text.return_value = " ".join(["0"] * 21 + ["456"])
        values = {"run": "N", "probe": "N", "probe_source": "0.0.0.0", "faulted": "N", "netif": "0",
                  "tx_bytes": "0", "rx_bytes": "0", "probe_target": "1.1.1.1", "md_exceptions": "0",
                  "ccism_hs2_seen": "Y", "at_char_active": "N", "at_tty_active": "Y",
                  "status": "run=0 touched=0 pinned=0 pit_sw=0 budget_rx=0 budget_tx=0 md_pit_init=4000008f"}
        replies = {"AT+CPIN?": "+CPIN: READY", "AT+CEREG?": '+CEREG: 3,1,"580032","221019002",11,0,0',
                   "AT+CGATT?": "+CGATT: 1"}
        backend.at = lambda command, timeout: replies[command] + "\r\nOK\r\n"
        backend.checkpoint = lambda: None
        with mock.patch.object(WORKER, "Path", side_effect=lambda value: marker if str(value).startswith('/run/') else process), \
                mock.patch.object(WORKER.DEVICE, "read_parameter", side_effect=lambda name, *parent: values[name]), \
                mock.patch.object(WORKER.DEVICE, "command", side_effect=lambda command: "" if "netns" in command else '[{"flags":[],"addr_info":[]}]'):
            backend.preflight_native()
            legacy_snapshot = json.loads(marker.read_text.return_value)
            complete_snapshot = dict(legacy_snapshot, ports=["gsmtty1", "gsmtty2", "gsmtty3", "gsmtty5", "gsmtty59", "gsmtty45", "gsmtty44"])
            marker.read_text.return_value = json.dumps(complete_snapshot)
            backend.preflight_native()
            for invalid_ports in (complete_snapshot["ports"][:-1], complete_snapshot["ports"] + ["gsmtty58"]):
                marker.read_text.return_value = json.dumps(dict(complete_snapshot, ports=invalid_ports))
                with self.subTest(ports=invalid_ports), self.assertRaises(ValueError):
                    backend.preflight_native()
            marker.read_text.return_value = json.dumps(legacy_snapshot)
            for name, value in (("probe", "Y"), ("probe_source", "10.2.3.4"), ("rx_bytes", "96"),
                                ("ccism_hs2_seen", "N"), ("at_char_active", "Y"), ("at_tty_active", "N"),
                                ("status", values['status'].replace('4000008f', '00000000'))):
                original = values[name]
                values[name] = value
                with self.subTest(name=name), self.assertRaises(ValueError):
                    backend.preflight_native()
                values[name] = original
            marker.stat.return_value.st_uid = 1000
            with self.assertRaises(ValueError):
                backend.preflight_native()

    def test_lost_md_receive_state_is_detected_before_activation(self):
        backend = WORKER.NativeBackend.__new__(WORKER.NativeBackend)
        backend.dma_started = True
        backend.mux = mock.Mock()
        with mock.patch.object(WORKER.DEVICE, "read_parameter", return_value="md_pit_init=00000000"), \
                self.assertRaisesRegex(ValueError, "initialization was lost"):
            backend.transport_health()

    def synthetic(self, *, fail_up=False, cancel_activation=False, wrong_binding=False, fail_idle=False,
                  link_local=False):
        temporary_root = ROOT / "out/pecm30-mm-tests"
        temporary_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temporary_root) as temporary:
            with mock.patch.object(WORKER.DEVICE.AT, "verify_identity"), \
                    mock.patch.object(WORKER.DEVICE.os, "geteuid", return_value=0):
                backend = WORKER.NativeBackend(Path(temporary) / "evidence")
            backend.mux.binding_loader = lambda: BINDING
            backend.mux.feed(RECEIPT)
            parameters = {"run": "N", "probe": "N", "faulted": "N", "lhif_mapping": "Y",
                          "md_exceptions": "0", "tx_bytes": "0", "probe_source": "0.0.0.0",
                          "status": "run=0 touched=0 pinned=0 budget_rx=0 budget_tx=0 md_pit_init=4000008f"}
            address = "10.2.3.4"
            interface = {"ifname": "ccmni0", "flags": [], "addr_info": [], "mtu": 1500,
                         "min_mtu": 68, "max_mtu": 1500}
            calls = []
            pending = deque()

            def command(arguments, **options):
                calls.append(arguments)
                if "address" in arguments and "replace" in arguments:
                    if "-6" in arguments:
                        interface["addr_info"].append({"family": "inet6", "local": "fe80::1", "prefixlen": 64})
                    else:
                        interface["addr_info"] = [{"family": "inet", "local": address, "prefixlen": 32}]
                if "address" in arguments and "del" in arguments:
                    interface["addr_info"] = []
                if "link" in arguments and "set" in arguments:
                    if arguments[-1] == "up":
                        interface["flags"] = ["UP"]
                    elif arguments[-1] == "down":
                        interface["flags"] = []
                return json.dumps([interface]) if "-j" in arguments else ""

            def perform(owner, operation, timeout, **arguments):
                calls.append([operation, arguments])
                if operation == "start_dma":
                    parameters["run"] = "Y"
                    owner.dma_started = True
                elif operation == "bind_source":
                    parameters["probe_source"] = arguments["address"]
                elif operation == "stop_dma":
                    parameters["run"] = "N"
                    owner.dma_started = fail_idle
                    return {"ok": True, "idle": not fail_idle}
                return {"ok": True}

            def emit(line, **options):
                fields = line.split("\t")
                channel = int(fields[1])
                text = WORKER.decode(fields[3])
                calls.append(["AT", channel, text])
                terminal, body = "OK", ""
                if text == WORKER.PLAN.activation_command():
                    if cancel_activation:
                        pending.append("CANCEL")
                    pending.append(f"URC\t1\t{WORKER.encode('+CGEV: ME PDN ACT 1,2')}")
                    event = (f'+EIF: 100,ifup,3,{address},FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01,0'
                             if link_local else f'+EIF: 100,ifup,1,{address},0')
                    pending.append(f"URC\t1\t{WORKER.encode(event)}")
                elif text == 'AT+EPDN=1,"ifst",20':
                    body = f'+EPDN: 1,"new",1,100,0,1,"{("10.2.3.5" if wrong_binding else address)}"'
                elif text == 'AT+EPDN=1,"addr"':
                    body = f'+EPDN: 1,"addr",1,"{address}"\r\n+EPDN: 1,"addr",5,"0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0/0"'
                elif text in ('AT+EIF=100,"ifst","up",1', 'AT+EIF=100,"ifst","up",3') and fail_up:
                    terminal = "+CME ERROR: 5636"
                elif text == "AT+EAPNACT=0,1,1":
                    pending.append(f"URC\t1\t{WORKER.encode('+CGEV: ME PDN DEACT 1')}")
                    pending.append(f"URC\t44\t{WORKER.encode('+EIF: 100,ifdown,0')}")
                elif text == 'AT+EIF=100,"ifst","down",0':
                    terminal = "+CME ERROR: 5636"
                pending.append(f"RESULT\t{channel}\t{terminal}\t{WORKER.encode(body)}")

            def pump(timeout=0.1):
                while pending:
                    backend.mux.feed(pending.popleft())
                backend.health()

            backend.mux.emit = emit
            backend.mux.pump = pump
            connected = False
            failure = None
            with mock.patch.object(backend, "preflight_native"), \
                    mock.patch.object(WORKER.DEVICE, "command", side_effect=command), \
                    mock.patch.object(WORKER.DEVICE, "read_parameter", side_effect=lambda name, *parent: parameters[name]), \
                    mock.patch.object(WORKER.DEVICE.DeviceBackend, "perform", autospec=True, side_effect=perform):
                try:
                    result = backend.connect_native()
                    self.assertEqual(result, (address, 1500))
                    connected = True
                except ValueError as error:
                    failure = str(error)
                clean = backend.disconnect_native()
            report = json.loads((backend.evidence / "result.json").read_text())
            backend.close()
            return connected, clean, failure, report, calls, parameters

    def test_synthetic_native_connect_and_proven_down_5636(self):
        connected, clean, failure, report, calls, parameters = self.synthetic()
        self.assertTrue(connected and clean)
        self.assertIsNone(failure)
        self.assertTrue(report["down_completed_by_deactivation"])
        self.assertFalse(report["down_acknowledged"] or report["ip_gate_opened"])
        self.assertTrue(report["native_mux_remains_attached"])
        self.assertEqual(parameters["probe"], "N")
        self.assertFalse(any("route" in call or "rmmod" in call or "ModemManager" in call for call in calls))
        self.assertEqual(sum(call[:2] == ["AT", 1] and call[-1] == WORKER.PLAN.activation_command() for call in calls), 1)
        self.assertFalse(any(call[:1] == ['AT'] and call[-1].startswith(('AT+EAPNSET', 'AT+EAPNLOCK')) for call in calls))

    def test_cancelled_activation_keeps_aid_and_cleans_up(self):
        connected, clean, failure, report, calls, _ = self.synthetic(cancel_activation=True)
        self.assertFalse(connected)
        self.assertTrue(clean)
        self.assertIn("cancelled", failure)
        self.assertIsNone(report["pending_aid"])
        self.assertTrue(any(call[-1:] == ["AT+EAPNACT=0,1,1"] for call in calls))

    def test_firmware_link_local_is_applied_without_offering_ipv6_to_nm(self):
        connected, clean, failure, report, calls, parameters = self.synthetic(link_local=True)
        self.assertTrue(connected and clean)
        self.assertIsNone(failure)
        self.assertEqual(parameters["probe"], "N")
        self.assertTrue(any(call[-1:] == ['AT+EIF=100,"ifst","up",3'] for call in calls))
        self.assertTrue(any('noprefixroute' in call and 'nodad' in call for call in calls))
        self.assertTrue(any('net.ipv6.conf.ccmni0.router_solicitations=0' in call for call in calls))
        self.assertFalse(report["ip_gate_opened"])

    def test_global_ipv6_ifup_is_rejected_before_changing_kernel_state(self):
        backend = WORKER.NativeBackend.__new__(WORKER.NativeBackend)
        backend.tearing_down = False
        backend.owns_interface = True
        backend.dma_started = True
        event = WORKER.PREPARE.CODEC.InterfaceUp(100, 0, 3, "10.2.3.4", "2001:db8::1", "0")
        with mock.patch.object(WORKER.DEVICE, "command") as command, self.assertRaises(ValueError):
            backend.configure_ifup(event)
        command.assert_not_called()

    def test_binding_disagreement_never_becomes_connected(self):
        connected, clean, failure, _, _, _ = self.synthetic(wrong_binding=True)
        self.assertFalse(connected)
        self.assertTrue(clean)
        self.assertIsNotNone(failure)

    def test_failed_idle_keeps_owner_and_reports_failure(self):
        connected, clean, _, report, _, _ = self.synthetic(fail_idle=True)
        self.assertTrue(connected)
        self.assertFalse(clean)
        self.assertTrue(report["dma_owner_retained"])

    def test_failed_up_ack_never_becomes_connected(self):
        connected, clean, failure, report, _, _ = self.synthetic(fail_up=True)
        self.assertFalse(connected)
        self.assertIsNotNone(failure)
        self.assertFalse(report["ip_gate_opened"])

    def test_unowned_preflight_failure_cannot_close_a_foreign_gate(self):
        backend = WORKER.NativeBackend.__new__(WORKER.NativeBackend)
        backend.owns_interface = False
        backend.dma_started = False
        backend.active_aid = None
        backend.apn_locked = False
        backend.activation_uncertain = False
        backend.ifup = None
        backend.down_acknowledged = False
        backend.down_completed_by_deactivation = False
        backend.evidence = mock.MagicMock()
        with mock.patch.object(WORKER.DEVICE.DeviceBackend, "perform") as perform, \
                mock.patch.object(WORKER.DEVICE, "command") as command:
            self.assertTrue(backend.disconnect_native())
        perform.assert_not_called()
        command.assert_not_called()


class IntegrationTests(unittest.TestCase):
    def test_attachment_holds_dlci_lifetimes_without_reading_or_writing_at(self):
        with ExitStack() as stack:
            runtime = stack.enter_context(mock.patch.object(ATTACH, "RUNTIME"))
            runtime.__truediv__.return_value.exists.return_value = False
            path = stack.enter_context(mock.patch.object(ATTACH, "Path"))
            path.return_value.read_text.side_effect = [
                "androidboot.serialno=PECM30TEST000001", " ".join(["0"] * 21 + ["456"])]
            path.return_value.__truediv__.return_value.read_text.side_effect = ["Y", "0", "N", "N"]
            stack.enter_context(mock.patch.object(ATTACH.os, "geteuid", return_value=0))
            opened = stack.enter_context(mock.patch.object(ATTACH.os, "open", side_effect=[10, 11, 12, 13, 14, 15, 16, 17]))
            closed = stack.enter_context(mock.patch.object(ATTACH.os, "close"))
            written = stack.enter_context(mock.patch.object(ATTACH.os, "write"))
            stack.enter_context(mock.patch.object(ATTACH.os, "chmod"))
            raw = stack.enter_context(mock.patch.object(ATTACH.tty, "setraw"))
            stack.enter_context(mock.patch.object(ATTACH.fcntl, "flock"))

            def ioctl(descriptor, request, buffer=None, mutate=True):
                if request == ATTACH.GSM_GETCONF:
                    buffer[:] = ATTACH.configuration(bytes(76))
                elif request == ATTACH.GSM_GETFIRST:
                    buffer[:] = ATTACH.struct.pack("=I", 1)

            stack.enter_context(mock.patch.object(ATTACH.fcntl, "ioctl", side_effect=ioctl))
            stack.enter_context(mock.patch.object(ATTACH.MUX.AT, "transact", return_value=(b"OK", "OK")))
            stack.enter_context(mock.patch.object(ATTACH.MUX, "transition_end", return_value=0))
            stack.enter_context(mock.patch.object(ATTACH.subprocess, "run", return_value=mock.Mock(stdout="inactive")))
            stack.enter_context(mock.patch.object(ATTACH.signal, "signal"))
            stack.enter_context(mock.patch.dict(ATTACH.os.environ, {}, clear=True))
            stack.enter_context(mock.patch("builtins.print"))

            def pause():
                closed.assert_not_called()
                self.assertEqual(opened.call_count, 8)
                self.assertEqual(raw.call_count, 8)
                self.assertEqual([call.args[0] for call in opened.call_args_list],
                                 ["/dev/ttyCCCI0", "/dev/gsmtty1", "/dev/gsmtty2", "/dev/gsmtty3", "/dev/gsmtty5", "/dev/gsmtty59", "/dev/gsmtty45", "/dev/gsmtty44"])
                written.assert_called_once_with(10, ATTACH.MUX.CMUX_COMMAND + b"\r")
                raise SystemExit(0)

            stack.enter_context(mock.patch.object(ATTACH.signal, "pause", side_effect=pause))
            with self.assertRaises(SystemExit):
                ATTACH.attach()
            self.assertEqual(closed.call_args_list, [mock.call(17), mock.call(16), mock.call(15), mock.call(14), mock.call(13), mock.call(12), mock.call(11), mock.call(10)])

    def test_default_entrypoints_never_touch_hardware(self):
        for script in (SCRIPT, ROOT / "scripts/pecm30-gsm-mux.py"):
            result = json.loads(subprocess.check_output([sys.executable, str(script)], text=True))
            self.assertFalse(result["hardware_access"])

    def test_native_gsm_configuration_matches_original_basic_channels(self):
        values = ATTACH.struct.unpack("=19I", ATTACH.configuration(bytes(76)))
        self.assertEqual(values[:3], (1, 0, 1))
        self.assertEqual(values[7:9], (512, 512))
        self.assertEqual(values[10], 1)
        ATTACH.verify_first_port(ATTACH.struct.pack("=I", 1))
        for first_port in (0, 65, 129):
            with self.assertRaises(ValueError):
                ATTACH.verify_first_port(ATTACH.struct.pack("=I", first_port))
        source = (ROOT / "linux/drivers/tty/n_gsm.c").read_text()
        self.assertIn('return put_user(base + 1, (__u32 __user *)arg)', source)
        self.assertIn('gsm_tty_driver->name\t\t= "gsmtty"', source)
        table = re.search(r"gsm_fcs8\[256\]\s*=\s*\{(.*?)\};", source, re.S).group(1)
        crc = [int(value, 16) for value in re.findall(r"0x([0-9a-fA-F]{2})", table)]
        self.assertEqual(len(crc), 256)
        for value in range(256):
            self.assertEqual(WORKER.PREPARE.CODEC.fcs(bytes([value])), crc[0xff ^ value] ^ 0xff)

    def test_urc_only_channel_is_not_at_probed_or_selected_as_secondary(self):
        plugin = (ROOT / "out/pecm30-modemmanager/mm-plugin-pecm30.c").read_text()
        probe = plugin[plugin.index('native_probe_init ('):plugin.index('MM_PLUGIN_NAMED_CREATOR_SCOPE')]
        self.assertIn('"gsmtty44"', probe)
        self.assertIn('mm_port_probe_set_result_at (probe, TRUE)', probe)
        self.assertNotIn('mm_base_modem_at_command', probe)
        self.assertIn('MM_PORT_SERIAL_AT_INIT_SEQUENCE_ENABLED, FALSE', probe)
        self.assertIn('MM_PORT_SERIAL_AT_FLAG_NONE_NO_GENERIC', plugin)
        self.assertIn('flags = MM_PORT_SERIAL_AT_FLAG_PRIMARY;', plugin)
        self.assertIn('flags = MM_PORT_SERIAL_AT_FLAG_SECONDARY;', plugin)
        self.assertNotIn('flags |= MM_PORT_SERIAL_AT_FLAG_', plugin)
        urcs = plugin[plugin.index('static const gchar *urcs[]'):plugin.index('MMPortSerialAt *port;', plugin.index('static const gchar *urcs[]'))]
        self.assertIn('"EAPNINFO"', urcs)
        self.assertNotIn('"EPDN"', urcs)

    def test_installer_default_does_not_touch_services_or_files(self):
        result = subprocess.check_output(['sh', str(ROOT / 'scripts/install-pecm30-mm-nm-bundle.sh')], text=True)
        self.assertIn('Dry-run', result)

    def test_installer_does_not_preserve_untrusted_staging_ownership(self):
        source = (ROOT / "scripts/install-pecm30-mm-nm-bundle.sh").read_text()
        self.assertIn('install -m "$(stat -c %a "$relative")" -o root -g root', source)
        self.assertNotIn('cp -a usr/.', source)
        self.assertNotIn('cp -a etc/.', source)

    def test_nm_profile_is_manual_home_only_and_has_no_default_or_dns(self):
        profile = configparser.ConfigParser()
        profile.read(ROOT / "scripts/pecm30-cmnet-guarded.nmconnection")
        self.assertEqual(profile["connection"]["interface-name"], "gsmtty1")
        self.assertFalse(profile.getboolean("connection", "autoconnect"))
        self.assertEqual(profile.getint("connection", "metered"), 1)
        self.assertEqual(profile["connection"]["permissions"], "user:root:;")
        self.assertTrue(profile.getboolean("gsm", "home-only"))
        for key in ("never-default", "ignore-auto-routes", "ignore-auto-dns"):
            self.assertTrue(profile.getboolean("ipv4", key))
        self.assertEqual(profile["ipv6"]["method"], "disabled")

    def test_worker_has_no_raw_transport_or_automatic_recovery(self):
        source = SCRIPT.read_text()
        for forbidden in ("/dev/ccci_at", "os.open(", "rmmod", "insmod", "cold-scp", "systemctl", 'write_text("1\\n")'):
            self.assertNotIn(forbidden, source)
        broker = (ROOT / "out/pecm30-modemmanager/mm-bearer-pecm30.c").read_text()
        self.assertIn("mm_base_modem_at_command_full", broker)
        self.assertIn("MM_PORT_TYPE_NET", broker)
        self.assertNotIn("g_subprocess_force_exit", broker)

    def test_native_mm_protocol_compiles_and_runs_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(["pkg-config", "--cflags", "--libs", "gio-2.0"], text=True))
        output = ROOT / "out/pecm30-modemmanager/test-bearer-protocol"
        source = (ROOT / "out/pecm30-modemmanager/mm-bearer-pecm30.c").read_text()
        start = source.index("static gboolean\nnative_response_parser")
        parser = source[start:source.index("\n}", start) + 2]
        with tempfile.TemporaryDirectory(dir=ROOT / "out/pecm30-modemmanager") as directory:
            (Path(directory) / "native-parser.inc").write_text(parser)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", directory, "-I", str(ROOT / "out/pecm30-modemmanager"),
                            str(ROOT / "scripts/tests/pecm30-bearer-protocol.c"), "-o", str(output), *flags], check=True)
        subprocess.run([str(output)], check=True)


if __name__ == "__main__":
    unittest.main()
