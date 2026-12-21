#!/usr/bin/env python3
"""Verify the real CRC-checked passive capture and rejection of incomplete evidence."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('passive_creg_analysis', ROOT / 'scripts/analyze-pecm30-gen2-rx.py')
ANALYSIS = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(ANALYSIS)


class AnalysisTests(unittest.TestCase):
    def test_real_capture_has_repeated_CS_location_updates_without_deregistering(self):
        result = ANALYSIS.analyze(ROOT / 'artifacts/pecm30-md-recovery-20261210/device-gen2-passive-rx-v1.tar.gz')
        notifications = result['CS_location_notifications']
        self.assertGreaterEqual(len(notifications), 4)
        self.assertEqual({event['state'] for event in notifications}, {1})
        self.assertEqual({event['physical_bytes'] for event in notifications}, {44})
        self.assertEqual(len({event['cell'] for event in notifications}), 2)
        self.assertFalse(result['active_commands_sent'])
        self.assertFalse(result['raw_TTY_opened'])

    def test_missing_header_is_not_guessed(self):
        with self.assertRaises(ValueError):
            ANALYSIS.decode('[ 1.0] pecm30-md-loader: at payload f9 01 ef 01 00 f9 |sample|', 0, 2, ANALYSIS.codec())

    def test_truncated_physical_packets_are_not_stitched_into_fake_complete_frames(self):
        text = ('[ 1.0] pecm30-md-loader: at rx ch=10 seq=1 len=80\n'
                '[ 1.0] pecm30-md-loader: at payload' + ' 00' * 64 + ' |sample|')
        result = ANALYSIS.decode(text, 0, 2, ANALYSIS.codec())
        self.assertFalse(result['frames'])
        self.assertEqual(len(result['truncated_packets_not_decoded']), 1)


if __name__ == '__main__':
    unittest.main()
