#!/usr/bin/env python3
"""Exercise the actual restore controller without a modem or hardware access."""

from contextlib import contextmanager
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('voltage_restore', ROOT / 'scripts/pecm30-md-voltage-sync-restore.py')
RESTORE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RESTORE)
CORE, CLEANUP, PACKAGE, EXCHANGE = RESTORE.tools()


class Hardware:
    def __init__(self):
        self.radio, self.startup = MagicMock(), MagicMock()
        self.radio.identity.return_value = RESTORE.BOOT_ID
        self.status = dict(CLEANUP.RELEASED2)
        self.modules = {'pecm30_md_resource_owner'}
        self.trace = []
        self.locked = False
        self.fail = None

    def action(self, name):
        assert self.locked
        self.trace.append(name)
        if name == self.fail:
            raise OSError('injected failure at ' + name)

    def owner(self):
        return dict(self.status)

    def records(self):
        return {'historical': 'preserved'}

    def snapshot(self):
        return {'owner': self.owner(), 'modules': sorted(self.modules)}

    def registers(self):
        return {'0x1000616c': 0, '0x10006300': 0, '0x10006398': 3, '0x10001228': 0x80,
                '0x10001b90': 0x101004, '0x10006430': 0, '0x10730000': 0,
                '0x10730004': 0, '0x10740000': 0, '0x10740004': 0}

    def absent(self, *names):
        if self.modules.intersection(names):
            raise ValueError('live module remains')

    @contextmanager
    def lock(self):
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def command(self, arguments, timeout=30):
        if arguments == ['dmesg']:
            return 'captured terminal status'
        action = arguments[0] + ':' + Path(arguments[1]).name
        self.action(action)
        if arguments[0] == 'rmmod':
            assert arguments[1] == 'pecm30_md_resource_owner'
            CLEANUP.validate_owner(self.status, released=True)
            self.modules.remove('pecm30_md_resource_owner')
        elif arguments[0] == 'insmod':
            assert Path(arguments[1]).name == 'n_gsm.ko' and self.status['generation'] == '1'
            self.modules.add('n_gsm')
        elif arguments[0] == 'systemctl':
            assert self.status['generation'] == '1'
        else:
            raise AssertionError(arguments)
        return ''

    def read(self, path):
        assert str(path).startswith(str(CORE.PARAMETERS))
        return '0'

    def modem(self):
        return {'generic': {'state': 'registered', 'bearers': [], 'access-technologies': ['5gnr']}}


def preflight(core, cleanup, package, hardware):
    CLEANUP.validate_owner(hardware.status, released=True)
    return {'owner': hardware.owner(), 'records': hardware.records()}


def install(core, package, exchange, hardware, evidence):
    hardware.action('install')


def start_runtime(core, hardware, evidence):
    hardware.action('runtime')
    hardware.absent(*CORE.MODULES)
    hardware.modules = {'pecm30_md_resource_owner', 'pecm30_md_loader', 'scp_pwr2'}
    hardware.status = {**CLEANUP.FAULT2, 'fault_events': '0', 'generation': '1', 'released_generation': '0',
                       'last_error': '0', 'rail_enables': '3', 'stage': '6', 'source_awake': 'N',
                       'client_ready': 'Y', 'refcnt': '2'}
    CORE.validate_owner(hardware.status, 'online1')


def retire_marker(core, hardware, evidence):
    CORE.validate_owner(hardware.status, 'online1')
    hardware.action('retire-after-HS2')


class RestoreTests(unittest.TestCase):
    def test_storage_exhaustion_is_rejected_before_any_copy_or_module_change(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'asset').write_bytes(b'1234')
            with patch.object(RESTORE.shutil, 'disk_usage', return_value=SimpleNamespace(free=64 * 1024 * 1024)):
                with self.assertRaises(ValueError):
                    RESTORE.storage_guard(directory, directory)
            with patch.object(RESTORE.shutil, 'disk_usage', return_value=SimpleNamespace(free=128 * 1024 * 1024)):
                RESTORE.storage_guard(directory, directory)

    def run_fake(self, hardware, directory):
        with patch.object(RESTORE, 'preflight', side_effect=preflight), \
                patch.object(RESTORE, 'install', side_effect=install), \
                patch.object(RESTORE, 'start_runtime', side_effect=start_runtime), \
                patch.object(RESTORE, 'retire_marker', side_effect=retire_marker), \
                patch.object(RESTORE, 'wait_registered', side_effect=lambda core, device: device.modem()):
            return RESTORE.run(CORE, CLEANUP, PACKAGE, EXCHANGE, hardware, True, Path(directory))

    def test_default_and_wrong_boot_do_not_load_hardware(self):
        with patch('sys.argv', ['restore']), patch.object(RESTORE, 'tools') as loader, patch('builtins.print'):
            RESTORE.main()
            loader.assert_not_called()
        with patch('sys.argv', ['restore', '--execute']), patch.object(RESTORE, 'tools') as loader:
            with self.assertRaises(SystemExit):
                RESTORE.main()
            loader.assert_not_called()

    def test_new_instance_is_explicit_and_native_owners_wait_for_HS2(self):
        hardware = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result = self.run_fake(hardware, directory)
            self.assertEqual(result['state'], 'new-owner-instance-first-generation-registered-no-data')
            self.assertEqual((result['previous_owner_last_generation'], result['new_owner_first_generation']), (2, 1))
            self.assertFalse(result['same_owner_second_generation_verified'])
            self.assertEqual(hardware.trace, ['install', 'rmmod:pecm30_md_resource_owner', 'runtime',
                'retire-after-HS2', 'insmod:n_gsm.ko', 'systemctl:unmask', 'systemctl:start', 'systemctl:start'])
            self.assertEqual(hardware.records(), {'historical': 'preserved'})
            for name in ('system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed'):
                self.assertIs(result[name], False)

    def test_failure_never_retries_or_runs_later_phases(self):
        reference = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            self.run_fake(reference, directory)
        for action in dict.fromkeys(reference.trace):
            hardware = Hardware()
            hardware.fail = action
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.run_fake(hardware, directory)
                self.assertEqual(hardware.trace, reference.trace[:reference.trace.index(action) + 1])

    def test_registration_wait_checks_transport_fault_before_MM(self):
        hardware = Hardware()
        hardware.locked = True
        hardware.modules.clear()
        start_runtime(CORE, hardware, None)
        hardware.command = MagicMock(return_value='active')
        self.assertEqual(RESTORE.wait_registered(CORE, hardware), hardware.modem())
        hardware.read = MagicMock(return_value='1')
        with self.assertRaises(ValueError):
            RESTORE.wait_registered(CORE, hardware)


if __name__ == '__main__':
    unittest.main()
