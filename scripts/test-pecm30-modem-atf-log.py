#!/usr/bin/env python3
"""Test ATF log bounds without accessing a device or following crash pointers."""

import importlib.util
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "atf_log", Path(__file__).with_name("pecm30-modem-atf-log.py"))
LOG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LOG)


def sample(address=LOG.BASE + 512, size=8, write=4, read=0, total=4):
    raw = bytearray(LOG.SIZE)
    LOG.CONTROL.pack_into(raw, 0, address, size, write, read, 0xffffffffffffffff,
                         0xffffffffffffffff, total, 0xdead1abf)
    raw[512:520] = b"abcdEFGH"
    return bytes(raw)


class LogTests(unittest.TestCase):
    def test_partial_ring(self):
        result = LOG.decode(sample())
        self.assertEqual(result["text"], "abcd")
        self.assertFalse(result["log_freshness_verified"])
        self.assertEqual(result["crash_base_opaque"], "0xffffffffffffffff")

    def test_wrapped_ring(self):
        self.assertEqual(LOG.decode(sample(total=12))["text"], "EFGHabcd")

    def test_empty_ring(self):
        self.assertEqual(LOG.decode(sample(write=0, total=0))["text"], "")

    def test_ring_bounds(self):
        for arguments in ({"address": 0}, {"address": LOG.BASE}, {"address": LOG.BASE + LOG.SIZE},
                          {"size": LOG.SIZE}, {"size": 0}, {"write": 8}, {"read": 8}):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                LOG.decode(sample(**arguments))

    def test_wrong_snapshot_size(self):
        for raw in (b"", sample()[:-1], sample() + b"x"):
            with self.assertRaises(ValueError):
                LOG.decode(raw)

    def test_wrong_identity_never_opens_memory(self):
        with patch.object(LOG.BOOT, "verify_identity", side_effect=ValueError), \
                patch.object(LOG.os, "open") as opener, \
                patch.object(LOG.PINS, "verify_tee") as tee:
            with self.assertRaises(ValueError):
                LOG.capture("4d4eea5d-b026-405d-ba83-7df0da5a8083")
            opener.assert_not_called()
            tee.assert_not_called()

    def test_captured_log_confirms_single_kernel_stage_rejection(self):
        path = Path(__file__).resolve().parents[1] / (
            "artifacts/pecm30-modem-memory-gates-20261204/live-atf-log.json")
        if not path.exists():
            self.skipTest("private device evidence is unavailable")
        report = json.loads(path.read_text())
        self.assertTrue(report["copies_equal"])
        self.assertEqual(report["decoded"]["text"].count(
            "mediatek_plat_sip_handler_kernel: unknown 64B kernel SMC(0x82000261)"), 1)
        self.assertFalse(report["smc_sent"])
        self.assertFalse(report["read_offset_written"])


if __name__ == "__main__":
    unittest.main()
