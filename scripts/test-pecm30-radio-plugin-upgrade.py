#!/usr/bin/env python3
"""Offline tests for atomic plugin/bundle updates and bounded rollback."""

import copy
import fcntl
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('upgrade', ROOT / 'scripts/upgrade-pecm30-radio-plugin.py')
UPGRADE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPGRADE)
BOOT_ID = '69721769-246d-4ecb-8d2c-bf32c952054c'


class UpgradeTests(unittest.TestCase):
    def test_default_is_offline(self):
        with patch('sys.argv', ['upgrade']), patch.object(UPGRADE, 'load_radio') as load, \
                patch('builtins.print') as output:
            UPGRADE.main()
            load.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_access_needs_explicit_boot_id(self):
        with patch('sys.argv', ['upgrade', '--execute']), patch.object(UPGRADE, 'load_radio') as load:
            with self.assertRaises(SystemExit):
                UPGRADE.main()
            load.assert_not_called()

    def test_only_plugin_pin_can_change(self):
        current = {'version': 1, 'serial': 'fixed', 'kernel_release': 'same', 'files': {'asset': 'old'},
                   'installed_files': {str(UPGRADE.TARGET): 'old-plugin', '/etc/service': 'same'}}
        candidate = copy.deepcopy(current)
        candidate['installed_files'][str(UPGRADE.TARGET)] = 'new-plugin'
        UPGRADE.validate_change(current, candidate)
        for field in ('version', 'serial', 'kernel_release', 'files'):
            changed = copy.deepcopy(candidate)
            changed[field] = 'unexpected'
            with self.assertRaises(ValueError):
                UPGRADE.validate_change(current, changed)
        for installed in (current['installed_files'], {str(UPGRADE.TARGET): 'new-plugin'},
                          candidate['installed_files'] | {'/unexpected': 'new'},
                          candidate['installed_files'] | {'/etc/service': 'changed'}):
            changed = candidate | {'installed_files': installed}
            with self.assertRaises(ValueError):
                UPGRADE.validate_change(current, changed)

    def test_atomic_copy_failure_preserves_old_file_and_cleans_own_temporary(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source, target = directory / 'source', directory / 'target'
            source.write_bytes(b'new')
            target.write_bytes(b'old')
            with patch.object(UPGRADE.os, 'replace', side_effect=OSError('injected rename failure')):
                with self.assertRaises(OSError):
                    UPGRADE.atomic_copy(source, target)
            self.assertEqual(target.read_bytes(), b'old')
            self.assertEqual({path.name for path in directory.iterdir()}, {'source', 'target'})
            UPGRADE.atomic_copy(source, target)
            self.assertEqual(target.read_bytes(), b'new')

    def test_accepted_update_makes_watchdog_a_noop(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            evidence = directory / ('upgrade-' + BOOT_ID)
            evidence.mkdir()
            (evidence / 'accepted').touch()
            with patch.object(UPGRADE, 'SOURCE', directory), patch.object(UPGRADE, 'guard') as guard, \
                    patch.object(UPGRADE, 'command') as command:
                UPGRADE.rollback(MagicMock(), BOOT_ID)
                guard.assert_not_called()
                command.assert_not_called()

    def test_acceptance_and_watchdog_use_an_exclusive_transaction_lock(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            with UPGRADE.transaction_lock(directory):
                with (directory / 'transaction.lock').open('a+b') as competitor:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (directory / 'transaction.lock').open('a+b') as competitor:
                fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_real_atomic_rollback_restores_both_pins_once_without_stopping_mux(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            base = directory / 'bundle'
            base.mkdir()
            target = directory / 'plugin.so'
            target.write_bytes(b'new-plugin')
            (base / 'bundle.json').write_bytes(b'new-manifest')
            evidence = directory / ('upgrade-' + BOOT_ID)
            evidence.mkdir()
            (evidence / 'original-plugin.so').write_bytes(b'old-plugin')
            (evidence / 'original-bundle.json').write_bytes(b'old-manifest')
            metadata = {'old_plugin': UPGRADE.digest(evidence / 'original-plugin.so'),
                        'old_manifest': UPGRADE.digest(evidence / 'original-bundle.json'),
                        'new_plugin': UPGRADE.digest(target), 'new_manifest': UPGRADE.digest(base / 'bundle.json')}
            (evidence / 'before.json').write_text(json.dumps(metadata))
            with patch.object(UPGRADE, 'SOURCE', directory), patch.object(UPGRADE, 'BASE', base), \
                    patch.object(UPGRADE, 'TARGET', target), patch.object(UPGRADE, 'guard'), \
                    patch.object(UPGRADE, 'command') as command, \
                    patch.object(UPGRADE, 'wait_registered', return_value={'state': 'registered'}):
                UPGRADE.rollback(MagicMock(), BOOT_ID)
                self.assertEqual(target.read_bytes(), b'old-plugin')
                self.assertEqual((base / 'bundle.json').read_bytes(), b'old-manifest')
                self.assertEqual([call.args[0] for call in command.call_args_list], [
                    ['systemctl', 'mask', '--runtime', 'ModemManager'], ['systemctl', 'stop', 'ModemManager'],
                    ['systemctl', 'unmask', '--runtime', 'ModemManager'], ['systemctl', 'start', 'ModemManager']])
                command.reset_mock()
                with self.assertRaises(FileExistsError):
                    UPGRADE.rollback(MagicMock(), BOOT_ID)
                command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
