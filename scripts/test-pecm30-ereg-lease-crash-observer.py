#!/usr/bin/env python3
"""Check actual read-only post-crash capture without faking the frozen zero-restart PM reader."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ereg_crash_observer', ROOT / 'scripts/pecm30-ereg-lease-crash-observe-once.py')
OBSERVER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(OBSERVER)


class ObserverTests(unittest.TestCase):
    def capture(self, restarts='1', mux_restarts='0'):
        core, device, pm, reader = (MagicMock() for unused in range(4))
        pm.EXPECTED = {'fault': '0'}
        reader.parameters.return_value = {'fault': '0', 'at_tty_tx_sent_bytes': '200'}
        device.owner.return_value = {'generation': '2'}
        device.records.return_value = {'record': 'unchanged'}
        device.modem.return_value = {'generic': {'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none',
                                               'access-technologies': ['5gnr']}}

        def command(arguments):
            unit = arguments[2]
            count = restarts if unit == 'ModemManager' else mux_restarts if unit == 'pecm30-gsm-mux' else '0'
            pid = OBSERVER.RECOVERED_PID if unit == 'ModemManager' else '21362'
            return f'ActiveState=active\nSubState=running\nMainPID={pid}\nNRestarts={count}'

        device.command.side_effect = command
        before = {'invariants': {'persistent_owner': {'instance': 'sealed-instance'}}}
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'success').touch()
            (directory / 'fail').touch()
            reader.read.side_effect = lambda path: '10' if path.name == 'success' else '0'
            result = OBSERVER.snapshot(core, device, pm, reader, before, directory)
        reader.snapshot.assert_not_called()
        reader.guard.assert_called_once()
        return result

    def test_actual_one_restart_is_reported_not_rewritten_to_zero(self):
        result = self.capture()
        self.assertEqual(result['invariants']['owners']['ModemManager']['NRestarts'], '1')
        self.assertEqual(result['invariants']['persistent_owner']['generation'], '2')

    def test_zero_two_and_foreign_service_restarts_are_rejected(self):
        for restarts, mux in (('0', '0'), ('2', '0'), ('1', '1')):
            with self.subTest(restarts=restarts, mux=mux), self.assertRaises(ValueError):
                self.capture(restarts, mux)

    def test_default_and_wrong_boot_do_not_initialize_hardware(self):
        with patch('sys.argv', ['observe']), patch.object(OBSERVER, 'run') as run, patch('builtins.print'):
            OBSERVER.main()
            run.assert_not_called()

    def test_recovered_accessor_default_and_wrong_boot_do_not_initialize_hardware(self):
        specification = importlib.util.spec_from_file_location('ereg_recovered_default', ROOT / 'scripts/pecm30-ereg-lease-recovered-live.py')
        recovered = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(recovered)
        with patch('sys.argv', ['live']), patch.object(recovered, 'hardware') as hardware, patch('builtins.print'):
            recovered.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['live', '--execute']), patch.object(recovered, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                recovered.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['observe', '--execute']), patch.object(OBSERVER, 'run') as run:
            with self.assertRaises(SystemExit):
                OBSERVER.main()
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
