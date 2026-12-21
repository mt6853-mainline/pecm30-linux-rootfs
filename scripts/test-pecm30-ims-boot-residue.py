import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/pecm30-ims-boot-residue.py'
specification = importlib.util.spec_from_file_location('ims_boot_residue', SOURCE)
RESIDUE = importlib.util.module_from_spec(specification)
specification.loader.exec_module(RESIDUE)


def snapshot(first_payload=b'\x07\0\0\0', second_payload=b'\x03' + bytes(11)):
    frames = []
    for channel, payload in ((57, first_payload), (59, second_payload)):
        total = 16 + len(payload)
        packet = struct.pack('<6I', 0xaabbaabb, total, 0, total, channel | 0x80000000, 0) + payload
        packet += bytes((-total) % 8)
        packet += struct.pack('<2I', 0xccddeeff, 0xccddeeff)
        frames.append(packet)
    packets = b''.join(frames)
    control = struct.pack('<8I', 0xee0000ee, 0xee0000ee, len(packets), len(packets), 65536, 0, 0, 65536)
    return (control + packets).ljust(128, b'\0')


class ResidueTests(unittest.TestCase):
    def test_real_handset_snapshot_matches_bounded_parser(self):
        path = ROOT / 'artifacts/pecm30-ims-init-gates-20261211/ims-boot-residue-final.json'
        captured = json.loads(path.read_bytes())
        raw = bytes.fromhex(captured['raw_snapshot'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         'c848a725e2b8b0125d1d44a473f41eed04841da8451ebd862fb499689224c083')
        self.assertEqual(captured['boot'], RESIDUE.BOOT)
        self.assertEqual(raw, snapshot())
        report = RESIDUE.parse_residue(raw)
        self.assertEqual(report['frames'], captured['frames'])
        self.assertFalse(captured['read_pointer_updated'])

    def test_real_shape_and_different_packet_lengths(self):
        report = RESIDUE.parse_residue(snapshot())
        self.assertEqual(report['control_words'][2:4], [88, 88])
        self.assertEqual([frame['channel'] for frame in report['frames']], [57, 59])
        self.assertEqual(report['frames'][0]['payload'], '07000000')
        self.assertEqual(report['frames'][1]['payload'], '030000000000000000000000')

    def test_alignment_does_not_assume_two_eight_byte_payloads(self):
        report = RESIDUE.parse_residue(snapshot(bytes(8), bytes(8)))
        self.assertEqual(report['control_words'][2:4], [80, 80])

    def test_size_and_control_guard_indices_lengths_are_exact(self):
        for length in (0, 31, 127, 129):
            with self.subTest(length=length), self.assertRaises(ValueError):
                RESIDUE.parse_residue(snapshot()[:length] if length <= 128 else snapshot() + b'\0')
        for index, value in ((0, 0), (1, 0), (2, 0), (2, 89), (3, 96),
                             (4, 32768), (5, 8), (6, 8), (7, 32768)):
            raw = bytearray(snapshot())
            struct.pack_into('<I', raw, index * 4, value)
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                RESIDUE.parse_residue(raw)

    def test_unknown_channel_header_and_both_tail_guards_reject(self):
        for offset, value in ((32, 0), (36, 15), (36, 33), (44, 21), (48, 56),
                              (64, 0), (68, 0), (112, 0), (116, 0)):
            raw = bytearray(snapshot())
            struct.pack_into('<I', raw, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                RESIDUE.parse_residue(raw)

    def test_exact_packet_and_payload_counters_required(self):
        for raw in (snapshot(bytes(4), bytes(4)), snapshot(bytes(12), bytes(12))):
            with self.assertRaises(ValueError):
                RESIDUE.parse_residue(raw)
        raw = bytearray(snapshot())
        struct.pack_into('<I', raw, 88, 57 | 0x80000000)
        with self.assertRaises(ValueError):
            RESIDUE.parse_residue(raw)

    def test_unstable_sample_or_provider_never_publishes(self):
        class Mapping:
            def __init__(self, unstable):
                self.unstable = unstable
                self.reads = 0

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def __getitem__(self, selected):
                self.reads += 1
                return snapshot() if not self.unstable or self.reads == 1 else bytes(128)

        for unstable in (True, False):
            identities = [1, 1] if unstable else [1, 2]
            with patch.object(RESIDUE, 'identity', side_effect=identities), \
                    patch('builtins.open', unittest.mock.mock_open()) as opened, \
                    patch.object(RESIDUE.mmap, 'mmap', return_value=Mapping(unstable)) as mapped:
                with self.assertRaises(ValueError):
                    RESIDUE.capture()
                opened.assert_called_once_with('/dev/mem', 'rb', buffering=0)
                self.assertEqual(mapped.call_args.kwargs['access'], RESIDUE.mmap.ACCESS_READ)

    def test_default_and_wrong_boot_cli_have_no_hardware_access(self):
        completed = subprocess.run([sys.executable, '-B', str(SOURCE)], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(completed.stdout), {'hardware_access': False, 'AT_sent': False})
        completed = subprocess.run([sys.executable, '-B', str(SOURCE), '--inspect', '--expect-boot-id', 'wrong'],
                                   capture_output=True, text=True)
        self.assertEqual(completed.returncode, 2)


if __name__ == '__main__':
    unittest.main()
