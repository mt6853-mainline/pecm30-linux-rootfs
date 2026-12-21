#!/usr/bin/env python3

import importlib.util
from pathlib import Path
import struct
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts/pecm30-scp-readonly-snapshot.py"
SPEC = importlib.util.spec_from_file_location("snapshot", SOURCE)
SNAPSHOT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SNAPSHOT)


class ReadonlySnapshotTests(unittest.TestCase):
    def mailbox(self, fields=(0x4C4F4701, 0xB9C08, 0xB9008, 0xB9004, 0xB9000, 0xC00)):
        data = bytearray(4096)
        struct.pack_into("<6I", data, 96, *fields)
        return data

    def test_actual_vendor_metadata_is_bounded(self):
        self.assertEqual(SNAPSHOT.logger_layout(self.mailbox()),
                         (0xB9C08, 0xB9008, 0xB9004, 0xB9000, 0xC00))

    def test_device_memory_is_copied_only_on_aligned_boundaries(self):
        class DeviceMemory:
            def __len__(self):
                return 0xC0000

            def __getitem__(self, selection):
                if selection.start % 64 or selection.stop % 64:
                    raise AssertionError("unaligned device-memory memcpy would SIGBUS")
                return bytes(selection.stop - selection.start)

        frame = SNAPSHOT.logger_frame(DeviceMemory(), (0xB9C08, 0xB9008, 0xB9004, 0xB9000, 0xC00))
        self.assertEqual(frame["data_hex"], "")
        for offset, length in ((-1, 1), (0, 0), (0xC0000, 1)):
            with self.assertRaises(ValueError):
                SNAPSHOT.read_io(DeviceMemory(), offset, length)

    def test_malformed_metadata_is_rejected(self):
        original = (0x4C4F4701, 0xB9C08, 0xB9008, 0xB9004, 0xB9000, 0xC00)
        for index, values in ((0, (0, 0x4C4F4702)), (1, (0, 0xC0000, 0xB9008, 0xB9001)),
                              (2, (0, 0xBFFFF)), (3, (0xB9000, 0xC0000)),
                              (4, (0xB9004, 0xC0000)), (5, (0, 0x10001, 0x100000))):
            for value in values:
                with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                    fields = list(original)
                    fields[index] = value
                    SNAPSHOT.logger_layout(self.mailbox(fields))

    def test_ring_uses_published_cursors_not_stale_tail(self):
        memory = bytearray(0xC0000)
        memory[0xB9008:0xB9010] = b"NEWstale"
        layout = (0xB9C08, 0xB9008, 0xB9004, 0xB9000, 8)
        struct.pack_into("<II", memory, 0xB9000, 3, 0)
        self.assertEqual(bytes.fromhex(SNAPSHOT.logger_frame(memory, layout)["data_hex"]), b"NEW")
        struct.pack_into("<II", memory, 0xB9000, 3, 6)
        self.assertEqual(bytes.fromhex(SNAPSHOT.logger_frame(memory, layout)["data_hex"]), b"leNEW")
        struct.pack_into("<II", memory, 0xB9000, 8, 0)
        with self.assertRaises(ValueError):
            SNAPSHOT.logger_frame(memory, layout)

    def test_invalid_identity_cannot_open_memory(self):
        with patch.object(SNAPSHOT.os, "geteuid", return_value=0), \
                patch.object(SNAPSHOT, "validate_identity", side_effect=ValueError("wrong target")), \
                patch.object(SNAPSHOT.os, "open") as memory:
            with self.assertRaises(ValueError):
                SNAPSHOT.stream_log("0115ba4e-c004-4005-b9f4-7735a4c0608b", 1)
            memory.assert_not_called()

    def test_nonroot_and_unbounded_sampling_rejected(self):
        with patch.object(SNAPSHOT.os, "geteuid", return_value=1000), self.assertRaises(ValueError):
            SNAPSHOT.capture("boot")
        for duration in (0, -1, 241):
            with patch.object(SNAPSHOT.os, "geteuid", return_value=0), self.assertRaises(ValueError):
                SNAPSHOT.stream_log("boot", duration)

    def test_all_memory_access_is_readonly_and_fixed(self):
        source = SOURCE.read_text()
        self.assertNotIn("O_RDWR", source)
        self.assertNotIn("ACCESS_WRITE", source)
        self.assertNotIn("PROT_WRITE", source)
        self.assertEqual(source.count("mmap.mmap("), source.count("access=mmap.ACCESS_READ"))
        self.assertNotIn("subprocess", source)
        self.assertEqual(SNAPSHOT.WINDOWS[0][1:3], (0x10500000, 0xC0000))


if __name__ == "__main__":
    unittest.main()
