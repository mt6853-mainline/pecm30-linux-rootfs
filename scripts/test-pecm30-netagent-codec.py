#!/usr/bin/env python3
"""Exercise original-device MUX/EIF codecs without opening a device."""

import importlib.util
import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pecm30_netagent", ROOT / "scripts/pecm30-netagent-codec.py")
CODEC = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CODEC
SPEC.loader.exec_module(CODEC)
EVIDENCE = ROOT / "artifacts/pecm30-cellular-lhif-20261208/mux-protocol-evidence.json"
ADDRESS6 = "FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01"


class BasicMuxTests(unittest.TestCase):
    def test_original_channel_tables(self):
        evidence = json.loads(EVIDENCE.read_text())
        for table in evidence["channel_tables"]:
            actual = {Path(row["path"]).name: row["dlci"] for row in table["rows"]}
            for name, channel in CODEC.CHANNELS.items():
                self.assertEqual(actual[name], channel)
            self.assertTrue(all(row["n1"] == CODEC.MAX_PAYLOAD for row in table["rows"]))
        self.assertIn("-f 512 -n 8 -m basic", evidence["init_rc"])

    def test_original_fcs_table(self):
        expected = bytes.fromhex(json.loads(EVIDENCE.read_text())["fcs_table_hex"])
        for value in range(256):
            self.assertEqual(CODEC.fcs(bytes([value ^ 255])) ^ 255, expected[value])

    def test_control_and_data_fixtures(self):
        self.assertEqual(CODEC.encode_frame(0, control=0x3F), bytes.fromhex("f9033f011cf9"))
        for channel in (0, 1, 44, 45, 63):
            for command in (False, True):
                for control in (0x2F, 0x3F, 0x63, 0x73, 0x43, 0x53, 0x0F, 0x1F, 0xEF, 0xFF):
                    payload = b"AT\r" if control & ~0x10 == CODEC.UIH else b""
                    frame = CODEC.decode_frame(CODEC.encode_frame(channel, payload, control, command))
                    self.assertEqual(frame, CODEC.Frame(channel, control, payload, command))

    def test_all_lengths_and_embedded_flags(self):
        for length in range(CODEC.MAX_PAYLOAD + 1):
            payload = (bytes(range(256)) * 2)[:length]
            wire = CODEC.encode_frame(45, payload)
            self.assertEqual(CODEC.decode_frame(wire).payload, payload)
            self.assertEqual(bool(wire[3] & 1), length < 128)

    def test_header_fcs_does_not_authenticate_uih_payload(self):
        wire = bytearray(CODEC.encode_frame(1, b"AT\r"))
        wire[4] ^= 1
        self.assertEqual(CODEC.decode_frame(bytes(wire)).payload, b"@T\r")
        wire[2] ^= 0x10
        with self.assertRaises(CODEC.ProtocolError):
            CODEC.decode_frame(bytes(wire))

    def test_reject_partial_concatenated_and_corrupt_frames(self):
        wire = CODEC.encode_frame(45, b"AT\r")
        for length in range(len(wire)):
            with self.assertRaises(CODEC.ProtocolError):
                CODEC.decode_frame(wire[:length])
        for changed in (wire + wire, b"\x7e" + wire[1:], wire[:-1] + b"\x00",
                        wire[:1] + bytes([wire[1] & ~1]) + wire[2:],
                        wire[:3] + b"\x00\x00" + wire[4:],
                        CODEC.encode_frame(1, b"a" * 128)[:4] + b"\xff" + wire[5:]):
            with self.subTest(changed=changed[:4]), self.assertRaises(CODEC.ProtocolError):
                CODEC.decode_frame(changed)

    def test_reject_invalid_encoder_arguments(self):
        for arguments in ((64,), (-1,), (True,), (1, b"a" * 513),
                          (1, "AT"), (1, b"", 0), (1, b"", 0x1EF),
                          (1, b"a", 0x3F), (1, b"", 0xEF, 1)):
            with self.subTest(arguments=arguments), self.assertRaises(CODEC.ProtocolError):
                CODEC.encode_frame(*arguments)


class InterfaceTests(unittest.TestCase):
    def test_real_dual_stack_shape(self):
        event = CODEC.parse_ifup(f"+EIF: 100, ifup, 3, 10.0.0.2, {ADDRESS6}, 0")
        self.assertEqual(event, CODEC.InterfaceUp(100, 0, 3, "10.0.0.2", "fe80::1", "0"))
        wire = CODEC.encode_frame(44, (f"+EIF: 100,ifup,3,10.0.0.2,{ADDRESS6},0\r\n").encode())
        frame = CODEC.decode_frame(wire)
        self.assertEqual(frame.channel, CODEC.CHANNELS["pttynwurc"])
        self.assertEqual(CODEC.parse_ifup(frame.payload.decode().strip()), event)

    def test_single_stack_and_transport_mapping(self):
        event = CODEC.parse_ifup("+EIF: 120,ifup,1,100.64.0.2,0")
        self.assertEqual((event.transport, event.interface, event.family), (120, 20, 1))
        self.assertIsNone(event.address6)
        event = CODEC.parse_ifup(f"+EIF: 100,ifup,2,{ADDRESS6},0")
        self.assertIsNone(event.address4)
        self.assertEqual(event.address6, "fe80::1")

    def test_epdn_ipv6_format_is_not_eif_format(self):
        for value in ("fe80::1", ".".join(["32"] * 16), ADDRESS6 + "/64", ADDRESS6 + ":00"):
            with self.subTest(value=value), self.assertRaises(CODEC.ProtocolError):
                CODEC.parse_ifup(f"+EIF: 100,ifup,2,{value},0")

    def test_reject_invalid_interface_and_family(self):
        for prefix in ("121,ifup,1", "-1,ifup,1", "01,ifup,1", "2147483648,ifup,1",
                       "100,ifchg,1", "100,ifup,4", "100,ifup,03", "100,ifup,0x1"):
            with self.subTest(prefix=prefix), self.assertRaises(CODEC.ProtocolError):
                CODEC.parse_ifup(f"+EIF: {prefix},10.0.0.2,0")

    def test_reject_missing_addresses_and_at_injection(self):
        for line in ("+EIF: 100,ifup,3,10.0.0.2,0", "+EIF: 100,ifup,1,0.0.0.0,0",
                     "+EIF: 100,ifup,1,127.0.0.1,0", "+EIF: 100,ifup,1,224.0.0.1,0",
                     "+EIF: 100,ifup,1,10.0.0.2,", "+EIF: 100,ifup,1,10.0.0.2,0\r\nAT",
                     "+EIF: 100,ifup,2," + ":".join(["00"] * 16) + ",0",
                     "+EIF: 100,ifup,1,10.0.0.2,中文", "+EIF:" + " " * 513):
            with self.subTest(line=line[:60]), self.assertRaises(CODEC.ProtocolError):
                CODEC.parse_ifup(line)


if __name__ == "__main__":
    unittest.main()
