#!/usr/bin/env python3
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location("reference_check", Path(__file__).with_name("pecm30-lte-reference-check.py"))
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


def row(command, response):
    return {"command": command, "terminal": "OK", "response": command + "\r\n" + response + "\r\nOK\r\n"}


def radio(mode=22):
    return {command: row(command, response) for command, response in (
        ("AT+EFUN?", "+EFUN: 1"), ("AT+ERAT?", f"+ERAT: 11,0,{mode},0,0"))}


def network(technology=11, mode=0, format_value=2):
    operator = "46000" if format_value == 2 else "China Mobile"
    return {command: row(command, response) for command, response in (
        ("AT+E5GOPT?", "+E5GOPT: 7"), ("AT+EREG?", "+EREG: 0,6"),
        ("AT+COPS?", f'+COPS: {mode},{format_value},"{operator}",{technology}'),
        ("AT+CEREG?", f'+CEREG: 2,1,"1234","5678",{technology}'),
        ("AT+CGATT?", "+CGATT: 1"))}


class ReferenceTests(unittest.TestCase):
    def test_original_rat_uses_configuration_not_current_access_technology(self):
        result = CHECK.baseline(radio(), network())
        self.assertEqual(result["rat_mode"], 22)
        self.assertEqual(result["nr_option"], 7)

    def test_original_auto_manual_and_display_format_preserved(self):
        for mode in (0, 1):
            for format_value in (0, 2):
                with self.subTest(mode=mode, format_value=format_value):
                    result = CHECK.baseline(radio(), network(mode=mode, format_value=format_value))
                    self.assertEqual(result["operator_mode"], mode)
                    self.assertEqual(result["operator_format"], format_value)

    def test_selected_preference_does_not_claim_lte_registration(self):
        result = CHECK.selected(radio(3), network())
        self.assertTrue(result["lte_preference_selected"])
        self.assertFalse(result["actual_lte_confirmed"])

    def test_wrong_rat_or_preference_rejected(self):
        for response in ("+ERAT: 3,0,22,0,0", "+ERAT: 11,0,3,1,0"):
            snapshot = radio(3)
            snapshot["AT+ERAT?"] = row("AT+ERAT?", response)
            with self.subTest(response=response), self.assertRaises(ValueError):
                CHECK.selected(snapshot, network())

    def test_lte_requires_both_operator_and_home_packet_registration(self):
        for command, response in (("AT+COPS?", '+COPS: 0,2,"46000",11'),
                                  ("AT+CEREG?", '+CEREG: 2,0,"1234","5678",7'),
                                  ("AT+CEREG?", '+CEREG: 2,2,"1234","5678",7'),
                                  ("AT+CEREG?", '+CEREG: 2,1,"1234","5678",11'),
                                  ("AT+CGATT?", "+CGATT: 0")):
            snapshot = network(7)
            snapshot[command] = row(command, response)
            with self.subTest(response=response), self.assertRaises(ValueError):
                CHECK.lte(snapshot)

    def test_unknown_cell_roaming_other_operator_or_manual_selection_rejected(self):
        for command, response in (("AT+CEREG?", '+CEREG: 2,1,"","",7'),
                                  ("AT+CEREG?", '+CEREG: 2,5,"1234","5678",7'),
                                  ("AT+COPS?", '+COPS: 0,2,"46001",7'),
                                  ("AT+COPS?", '+COPS: 1,2,"46000",7')):
            snapshot = network(7)
            snapshot[command] = row(command, response)
            with self.subTest(response=response), self.assertRaises(ValueError):
                CHECK.lte(snapshot)

    def test_nr_option_reporting_and_rf_power_must_remain_unchanged(self):
        for command, response in (("AT+E5GOPT?", "+E5GOPT: 1"), ("AT+EREG?", "+EREG: 3,1")):
            snapshot = network(7)
            snapshot[command] = row(command, response)
            with self.subTest(response=response), self.assertRaises(ValueError):
                CHECK.lte(snapshot)
        snapshot = radio(3)
        snapshot["AT+EFUN?"] = row("AT+EFUN?", "+EFUN: 0")
        with self.assertRaises(ValueError):
            CHECK.selected(snapshot, network())

    def test_real_lte_is_not_sms_acceptance(self):
        result = CHECK.lte(network(7))
        self.assertTrue(result["actual_lte_confirmed"])
        self.assertFalse(result["sms_verified"])

    def test_restore_requires_original_operator_mode_and_format(self):
        original = CHECK.baseline(radio(), network(mode=1, format_value=0))
        self.assertTrue(CHECK.restored(radio(), network(mode=1, format_value=0), original)["original_mode_restored"])
        with self.assertRaises(ValueError):
            CHECK.restored(radio(), network(mode=0, format_value=0), original)
        with self.assertRaises(ValueError):
            CHECK.restored(radio(), network(mode=1, format_value=2), original)

    def test_multiple_matching_response_lines_are_ambiguous(self):
        snapshot = network(7)
        snapshot["AT+CGATT?"] = row("AT+CGATT?", "+CGATT: 0\r\n+CGATT: 1")
        with self.assertRaises(ValueError):
            CHECK.lte(snapshot)

    def test_snapshot_reader_rejects_duplicate_failed_and_incomplete_results(self):
        good = row("AT+CGATT?", "+CGATT: 1")
        failed = copy.deepcopy(good)
        failed["terminal"] = "ERROR"
        incomplete = copy.deepcopy(good)
        incomplete["terminal"] = None
        for contents in ([good, good], [failed], [incomplete], [{"unknown": "record"}]):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory(dir=Path(SPEC.origin).parent.parent / "out") as directory:
                path = Path(directory) / "snapshot.jsonl"
                path.write_text("".join(json.dumps(record) + "\n" for record in contents))
                with self.assertRaises(ValueError):
                    CHECK.records(path)


if __name__ == "__main__":
    unittest.main()
