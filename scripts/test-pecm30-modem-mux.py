#!/usr/bin/env python3
"""MUX lifecycle and Unix-socket modem simulation; no real device or IP traffic."""

import importlib.util
from pathlib import Path
import socket
import subprocess
import sys
import threading
import unittest
from unittest import mock


SCRIPT = Path(__file__).with_name("pecm30-modem-mux.py")
SPEC = importlib.util.spec_from_file_location("pecm30_mux_runtime", SCRIPT)
MUX = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MUX
SPEC.loader.exec_module(MUX)
CODEC = MUX.CODEC


def opened_core():
    sent = []
    core = MUX.MuxCore(sent.append)
    for channel in MUX.CHANNELS:
        core.open_channel(channel)
        core.feed(CODEC.encode_frame(channel, control=0x73, command=False))
    return core, sent


class StreamTests(unittest.TestCase):
    def test_fragmented_coalesced_and_shared_flags(self):
        expected = [CODEC.decode_frame(CODEC.encode_frame(1, bytes(range(256)) * 2)),
                    CODEC.decode_frame(CODEC.encode_frame(44, b"+EIF: 100,ifup,1,10.0.0.2,0\r\n"))]
        first = CODEC.encode_frame(1, expected[0].payload)
        second = CODEC.encode_frame(44, expected[1].payload)
        for wire in (first + second, first + second[1:], b"\xf9\xf9" + first + second):
            for chunk_size in (1, 2, 3, 4, 17, 519, len(wire)):
                stream = CODEC.FrameStream()
                actual = []
                for offset in range(0, len(wire), chunk_size):
                    actual.extend(stream.feed(wire[offset:offset + chunk_size]))
                self.assertEqual(actual, expected)
                self.assertEqual(stream.buffer, b"\xf9")

    def test_stream_errors_do_not_skip_corruption(self):
        for wire in (b"garbage", b"x" + CODEC.encode_frame(1), b"\xf9\x03\xef\xfe\xff",
                     b"\xf9" * 32769, CODEC.encode_frame(1)[:-2] + b"\x00\xf9"):
            with self.subTest(wire=wire[:8]), self.assertRaises(CODEC.ProtocolError):
                CODEC.FrameStream().feed(wire)


class CoreTests(unittest.TestCase):
    def test_raw_transition_guard_waits_without_transmitting_or_accepting_passive_ok(self):
        transport = MUX.MuxTransport(-1)
        transport.health_check = mock.Mock()
        with mock.patch.object(MUX.time, "monotonic", side_effect=(100, 100, 100, 120)), \
                mock.patch.object(MUX.select, "select", return_value=([-1], [], [])), \
                mock.patch.object(MUX.os, "read", return_value=b"OK\r\n"), \
                mock.patch.object(MUX.os, "write") as write:
            transport.guard_raw_transition(20)
        write.assert_not_called()
        self.assertEqual(transport.post_close_data, b"OK\r\n")
        self.assertEqual(transport.restore_response, b"")
        transport.health_check.assert_called_once()

    def test_raw_transition_guard_rejects_unbounded_or_injected_settings(self):
        for seconds in (-1, 1, 21, True, "20"):
            with self.assertRaises(CODEC.ProtocolError):
                MUX.MuxTransport(-1).close(raw_guard_seconds=seconds)

    def test_requires_acknowledged_control_before_data(self):
        core = MUX.MuxCore(lambda wire: None)
        core.open_channel(0)
        self.assertEqual(core.states[0], "opening")
        with self.assertRaises(CODEC.ProtocolError):
            core.open_channel(1)

    def test_independent_at_transactions_and_urcs(self):
        core, sent = opened_core()
        first = core.begin(1, 'AT+EPDN=1,"ifst",20', 900)
        second = core.begin(45, 'AT+EIF=100,"ifst","up",1', 8)
        core.feed(CODEC.encode_frame(44, b"+EIF: 100,ifup,1,10.0.0.2,0\r\n"))
        core.feed(CODEC.encode_frame(45, b"\r\nO"))
        core.feed(CODEC.encode_frame(1, b'+EPDN: 1,"new",1,100,1500,1,"10.0.0.2"\r\n'))
        self.assertIsNone(first.terminal)
        self.assertIsNone(second.terminal)
        core.feed(CODEC.encode_frame(45, b"K\r\n"))
        self.assertEqual(core.result(45), (b"OK\r\n", "OK"))
        self.assertIsNone(first.terminal)
        core.feed(CODEC.encode_frame(1, b"OK\r\n"))
        self.assertIn(b'+EPDN: 1,"new"', core.result(1)[0])
        self.assertEqual(list(core.events), [(44, "+EIF: 100,ifup,1,10.0.0.2,0")])
        self.assertEqual([CODEC.decode_frame(wire).channel for wire in sent[-2:]], [1, 45])

    def test_no_second_command_on_busy_or_uncertain_channel(self):
        core, sent = opened_core()
        core.begin(1, "AT", 8)
        before = len(sent)
        with self.assertRaises(CODEC.ProtocolError):
            core.begin(1, "AT+CFUN?", 8)
        self.assertEqual(len(sent), before)
        with self.assertRaises(CODEC.ProtocolError):
            core.begin(45, "AT", 8)

    def test_expected_prefix_separates_captured_diagnostic_urc_from_epdn(self):
        core, sent = opened_core()
        core.begin(1, 'AT+EPDN=1,"ifst",20', 900)
        core.feed(CODEC.encode_frame(1, b'+EAPNINFO: EPDN,"at",1,4,"IPv4v6",100,20,16,21,0\r\n'))
        core.feed(CODEC.encode_frame(1, b'+EPDN: 1,"new",1,100,0,1,"10.0.0.2"\r\nOK\r\n'))
        response, terminal = core.result(1)
        self.assertEqual(terminal, "OK")
        self.assertNotIn(b"EAPNINFO", response)
        self.assertEqual(len(core.events), 1)
        self.assertTrue(core.events[0][1].startswith("+EAPNINFO:"))

    def test_echo_carriage_return_and_line_ending_do_not_merge_commands(self):
        core, sent = opened_core()
        core.begin(1, "AT", 8)
        core.feed(CODEC.encode_frame(1, b"AT\r"))
        core.feed(CODEC.encode_frame(1, b"\r\nOK\r\n"))
        self.assertEqual(core.result(1), (b"AT\r\nOK\r\n", "OK"))
        core.begin(1, "AT", 8)
        with self.assertRaises(CODEC.ProtocolError):
            core.feed(CODEC.encode_frame(1, b"AT\rOK\r\n"))

    def test_timeout_is_latched_without_retry(self):
        core, sent = opened_core()
        now = [100]
        core.clock = lambda: now[0]
        core.begin(1, "AT", 8)
        now[0] = 108
        before = len(sent)
        with self.assertRaises(CODEC.ProtocolError):
            core.healthy()
        self.assertEqual(len(sent), before)
        with self.assertRaises(CODEC.ProtocolError):
            core.feed(CODEC.encode_frame(1, b"OK\r\n"))

    def test_msc_flow_control_and_response(self):
        core, sent = opened_core()
        core.feed(CODEC.encode_frame(0, b"\xe3\x05\x07\x8f"))
        self.assertIn(1, core.flow_stopped)
        self.assertEqual(CODEC.decode_frame(sent[-1]).payload, b"\xe1\x05\x07\x8f")
        core.feed(CODEC.encode_frame(0, b"\xe3\x05\x07\x8d"))
        self.assertNotIn(1, core.flow_stopped)
        core.begin(1, "AT", 8)

    def test_unknown_mcc_is_rejected_not_acknowledged(self):
        core, sent = opened_core()
        core.feed(CODEC.encode_frame(0, b"\x93\x01"))
        self.assertEqual(CODEC.decode_frame(sent[-1]).payload, b"\x11\x03\x93")

    def test_pn_credit_mode_or_oversized_frame_is_not_enabled(self):
        for kind, size in ((0xF0, 512), (0, 513)):
            core, sent = opened_core()
            body = bytes([1, kind, 0, 0]) + size.to_bytes(2, "little") + b"\x00\x00"
            core.feed(CODEC.encode_frame(0, b"\x83\x11" + body))
            self.assertEqual(CODEC.decode_frame(sent[-1]).payload, b"\x11\x03\x83")

    def test_peer_disconnect_does_not_allow_next_command(self):
        for control in (0x53, 0x1F):
            core, sent = opened_core()
            with self.assertRaises(CODEC.ProtocolError):
                core.feed(CODEC.encode_frame(1, control=control))
            self.assertEqual(core.states[1], "closed")
            with self.assertRaises(CODEC.ProtocolError):
                core.begin(45, "AT", 8)

    def test_unowned_duplicate_and_invalid_at_lines(self):
        for payload in (b"OK\r\n", b"\xff\r\n", b"x\x00\r\n", b"x" * 2049 + b"\n"):
            core, sent = opened_core()
            with self.assertRaises(CODEC.ProtocolError):
                for offset in range(0, len(payload), 512):
                    core.feed(CODEC.encode_frame(1, payload[offset:offset + 512]))
        core, sent = opened_core()
        core.begin(1, "AT", 8)
        with self.assertRaises(CODEC.ProtocolError):
            core.feed(CODEC.encode_frame(1, b"OK\r\nOK\r\n"))

    def test_busy_cleanup_does_not_switch_back_to_raw(self):
        transport = MUX.MuxTransport(-1)
        transport.mode = "mux"
        transport.core, sent = opened_core()
        transport.core.begin(1, "AT", 8)
        self.assertFalse(transport.close())
        self.assertTrue(transport.needs_reset)

    def test_default_cli_is_offline(self):
        output = subprocess.check_output([sys.executable, str(SCRIPT)], text=True)
        self.assertIn('"hardware_access": false', output)
        self.assertIn('"activation": false', output)


class TransportTests(unittest.TestCase):
    def test_control_disconnect_then_raw_verification(self):
        self.close_style = "control-disc"
        self.test_real_io_handshake_transactions_and_raw_restore_on_socketpair()

    def test_captured_bare_readyok_and_optional_echo(self):
        self.bare_reply = True
        self.test_real_io_handshake_transactions_and_raw_restore_on_socketpair()
        for response in (b"AT+CMUX=0,0,5,512\r+CMUX: READYOK", b"+CMUX: READYOK",
                         b"\r\nOK\r\n", b"\r\n+CMUX: READY\r\nOK\r\n"):
            end = MUX.transition_end(response)
            self.assertIsNotNone(end)
            self.assertTrue(all(value in (10, 13) for value in response[end:]))
        for response in (b"+CMUX: READY", b"+CMUX: READYERROR", b"garbageOK", b"ERROR", b"O"):
            self.assertIsNone(MUX.transition_end(response))

    def test_ready_without_ok_is_a_mode_transition_not_a_command_timeout(self):
        self.ready_only = True
        self.test_real_io_handshake_transactions_and_raw_restore_on_socketpair()

    def test_real_io_handshake_transactions_and_raw_restore_on_socketpair(self):
        client, peer = socket.socketpair()
        client.setblocking(False)
        peer.settimeout(3)
        errors = []

        def modem():
            try:
                raw = bytearray()
                while b"AT\r\n" not in raw:
                    raw.extend(peer.recv(1024))
                peer.sendall(b"\r\nOK\r\n")
                raw.clear()
                while b"ATE0\r\n" not in raw:
                    raw.extend(peer.recv(1024))
                peer.sendall(b"\r\nOK\r\n")
                raw.clear()
                while b"AT+CMUX=0,0,5,512\r" not in raw:
                    raw.extend(peer.recv(1024))
                if getattr(self, "bare_reply", False):
                    peer.sendall(b"AT+CMUX=0,0,5,512\r+CMUX: READYOK")
                else:
                    peer.sendall(b"\r\n+CMUX: READY\r\n" + (b"" if getattr(self, "ready_only", False) else b"\r\nOK\r\n"))
                stream = CODEC.FrameStream()
                closed = False
                while not closed:
                    for frame in stream.feed(peer.recv(16384)):
                        if frame.control == 0x3F or frame.control == 0x53:
                            peer.sendall(CODEC.encode_frame(frame.channel, control=0x73, command=False))
                            if frame.channel == 0 and frame.control == 0x53:
                                closed = True
                        elif frame.channel == 0 and frame.payload == b"\xc3\x01":
                            peer.sendall(CODEC.encode_frame(0, b"\xc1\x01", command=False))
                            closed = True
                        elif frame.payload == b"AT\r":
                            peer.sendall(CODEC.encode_frame(frame.channel, b"\r\nOK\r\n", command=False))
                        else:
                            raise AssertionError("unexpected simulator request")
                raw.clear()
                while b"AT\r\n" not in raw:
                    raw.extend(peer.recv(1024))
                peer.sendall(b"\r\nOK\r\n")
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=modem)
        worker.start()
        try:
            transport = MUX.MuxTransport(client.fileno())
            transport.enter()
            self.assertTrue(all(value == "open" for value in transport.core.states.values()))
            for channel in (1, 45):
                self.assertEqual(transport.transact(channel, "AT", 2), (b"OK\r\n", "OK"))
            self.assertTrue(transport.close(getattr(self, "close_style", "cld")))
            self.assertEqual(transport.mode, "raw")
            self.assertFalse(transport.needs_reset)
        finally:
            worker.join(4)
            client.close()
            peer.close()
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
