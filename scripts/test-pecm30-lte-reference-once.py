#!/usr/bin/env python3

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('comparison', Path(__file__).with_name('pecm30-lte-reference-once.py'))
RADIO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RADIO)
FIXTURES = importlib.util.spec_from_file_location('fixtures', Path(__file__).with_name('test-pecm30-lte-reference.py'))
FIXTURE = importlib.util.module_from_spec(FIXTURES)
FIXTURES.loader.exec_module(FIXTURE)


class FakeComparison(RADIO.Comparison):
    def __init__(self, evidence, original_mode=1, fail_lte=False):
        super().__init__(evidence, 'fixed-boot')
        self.original_mode = original_mode
        self.fail_lte = fail_lte
        self.commands = []
        self.mode = 22
        self.automatic = original_mode == 0
        self.restored = False

    def snapshot(self):
        return FIXTURE.radio(self.mode), FIXTURE.network(mode=0 if self.automatic else 1, format_value=0)

    def query(self, port, commands, timeout=12):
        self.commands.extend((port, value) for value in commands)
        if commands == ('AT+EOPS=0',):
            self.automatic = True
        if commands == ('AT+ERAT=3,0',):
            self.mode = 3

    def wait_registration(self, technology, seconds):
        if technology == 7 and self.fail_lte:
            raise TimeoutError('no LTE')
        return FIXTURE.network(technology, mode=0, format_value=0)

    def start_observer(self):
        self.commands.append(('observer', 'start'))

    def stop_observer(self):
        pass

    def restore(self):
        self.restored = True


class RadioTests(unittest.TestCase):
    def temporary(self):
        return tempfile.TemporaryDirectory(dir=ROOT / 'out')

    def test_default_never_opens_hardware(self):
        for name in ('pecm30-lte-reference-once.py', 'pecm30-radio-observe.py'):
            result = subprocess.check_output(['python3', str(ROOT / 'scripts' / name)], text=True)
            self.assertFalse(json.loads(result)['hardware_access'])

    def test_manual_nr_is_made_automatic_before_only_rat_switch(self):
        with self.temporary() as directory, patch.object(RADIO, 'command', return_value='0'):
            comparison = FakeComparison(Path(directory))
            comparison.run()
            self.assertEqual(comparison.commands, [('observer', 'start'), (3, 'AT+EOPS=0'), (59, 'AT+ERAT=3,0')])
            self.assertTrue(comparison.restored)
            self.assertEqual(json.loads((Path(directory) / 'result.json').read_text())['state'],
                             'actual-LTE-home-attached-verified')

    def test_original_auto_mode_is_not_rewritten(self):
        with self.temporary() as directory, patch.object(RADIO, 'command', return_value='0'):
            comparison = FakeComparison(Path(directory), original_mode=0)
            comparison.run()
            self.assertEqual(comparison.commands, [('observer', 'start'), (59, 'AT+ERAT=3,0')])

    def test_lte_timeout_is_failed_and_always_restored(self):
        with self.temporary() as directory, patch.object(RADIO, 'command', return_value='0'):
            comparison = FakeComparison(Path(directory), fail_lte=True)
            with self.assertRaises(TimeoutError):
                comparison.run()
            self.assertTrue(comparison.restored)
            self.assertFalse((Path(directory) / 'lte.json').exists())
            self.assertEqual(json.loads((Path(directory) / 'result.json').read_text())['state'], 'failed-no-automatic-retry')

    def test_restoration_preserves_original_mode_and_operator_format(self):
        for mode in (0, 1):
            for format_value in (0, 2):
                original = RADIO.CHECK.baseline(FIXTURE.radio(), FIXTURE.network(mode=mode, format_value=format_value))
                commands = RADIO.restore_commands(original)
                self.assertEqual(commands[0], (59, 'AT+ERAT=22,0'))
                self.assertEqual(len(commands), 1 if mode == 0 else 2)
                if mode == 1:
                    operator = '46000' if format_value == 2 else 'China Mobile'
                    self.assertEqual(commands[1], (3, f'AT+COPS=1,{format_value},"{operator}",11'))

    def test_command_whitelist_rejects_data_sms_calls_and_resets(self):
        with self.temporary() as directory:
            comparison = RADIO.Comparison(Path(directory), 'fixed-boot')
            for value in ('AT+CGACT=1,1', 'AT+CMGS=1', 'ATD12345;', 'AT+CFUN=0',
                          'AT+EFUN=0', 'AT+E5GOPT=1', 'AT+ERAT=22,0'):
                with self.subTest(command=value), self.assertRaises(ValueError):
                    comparison.query(59, (value,))

    def test_helper_timeout_marks_uncertain_and_blocks_all_future_commands(self):
        with self.temporary() as directory, patch.object(RADIO, 'transport_guard'), \
                patch.object(RADIO.subprocess, 'run', side_effect=subprocess.TimeoutExpired('helper', 20)):
            comparison = RADIO.Comparison(Path(directory), 'fixed-boot')
            with self.assertRaises(subprocess.TimeoutExpired):
                comparison.query(59, ('AT+ERAT?',))
            self.assertTrue((Path(directory) / 'uncertain-port-59').exists())
            with self.assertRaises(ValueError):
                comparison.query(3, ('AT+COPS?',))

    def test_incomplete_at_transaction_is_not_retried(self):
        output = subprocess.CompletedProcess('helper', 1, json.dumps({
            'command': 'AT+ERAT?', 'terminal': None, 'response': 'partial'}) + '\n', 'timeout')
        with self.temporary() as directory, patch.object(RADIO, 'transport_guard'), \
                patch.object(RADIO.subprocess, 'run', return_value=output) as helper:
            comparison = RADIO.Comparison(Path(directory), 'fixed-boot')
            with self.assertRaises(ValueError):
                comparison.query(59, ('AT+ERAT?',))
            self.assertTrue((Path(directory) / 'uncertain-port-59').exists())
            self.assertEqual(helper.call_count, 1)

    def test_completed_error_is_not_mislabelled_as_timeout(self):
        output = subprocess.CompletedProcess('helper', 1, json.dumps({
            'command': 'AT+ERAT?', 'terminal': 'ERROR', 'response': 'ERROR\r\n'}) + '\n', '')
        with self.temporary() as directory, patch.object(RADIO, 'transport_guard'), \
                patch.object(RADIO.subprocess, 'run', return_value=output):
            comparison = RADIO.Comparison(Path(directory), 'fixed-boot')
            with self.assertRaises(ValueError):
                comparison.query(59, ('AT+ERAT?',))
            self.assertFalse(list(Path(directory).glob('uncertain-port-*')))

    def test_malformed_or_duplicate_transaction_is_uncertain(self):
        complete = json.dumps({'command': 'AT+ERAT?', 'terminal': 'OK', 'response': 'OK\r\n'}) + '\n'
        for contents in ('broken JSON\n', complete + complete):
            with self.subTest(contents=contents), self.temporary() as directory, \
                    patch.object(RADIO, 'transport_guard'), patch.object(RADIO.subprocess, 'run',
                    return_value=subprocess.CompletedProcess('helper', 0, contents, '')):
                with self.assertRaises(ValueError):
                    RADIO.Comparison(Path(directory), 'fixed-boot').query(59, ('AT+ERAT?',))
                self.assertTrue((Path(directory) / 'uncertain-port-59').exists())

    def test_restore_is_not_replayed_after_an_uncertain_attempt(self):
        with self.temporary() as directory, patch.object(RADIO, 'transport_guard'):
            evidence = Path(directory)
            (evidence / 'needs-restore').touch()
            (evidence / 'restore-started').touch()
            with self.assertRaises(ValueError):
                RADIO.Comparison(evidence, 'fixed-boot').restore()

    def test_completed_restore_is_idempotent_without_hardware_access(self):
        with self.temporary() as directory, patch.object(RADIO, 'transport_guard') as guard:
            (Path(directory) / 'restored.json').touch()
            RADIO.Comparison(Path(directory), 'fixed-boot').restore()
            guard.assert_not_called()


if __name__ == '__main__':
    unittest.main()
