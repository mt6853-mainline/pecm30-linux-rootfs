#!/usr/bin/env python3
"""Check the actual failed-lease cleanup order, refusal gates and failure handling."""

from contextlib import contextmanager
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('fault2_cleanup', ROOT / 'scripts/pecm30-md-fault2-cleanup.py')
CLEANUP = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(CLEANUP)
CORE = CLEANUP.core_module()


class Hardware:
    def __init__(self):
        self.radio = MagicMock()
        self.radio.identity.return_value = CLEANUP.BOOT_ID
        self.status = dict(CLEANUP.FAULT2)
        self.modules = {'pecm30_md_resource_owner', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'}
        self.trace = []
        self.md_cold = self.scp_reset = self.locked = False
        self.fail = None
        self.release_writes = 0
        self.partial_reset = False

    def preflight(self):
        CLEANUP.validate_owner(self.status)
        return {'owner': dict(self.status), 'records': self.records()}

    @contextmanager
    def lock(self):
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def owner(self):
        return dict(self.status)

    def records(self):
        return {'original': 'untouched'}

    def snapshot(self):
        return {'owner': self.owner(), 'registers': self.registers(), 'modules': sorted(self.modules)}

    def registers(self):
        return {'0x1000616c': 0, '0x10006300': 0, '0x10006398': 3,
                '0x10001228': 0x80 if self.md_cold else 0, '0x10001b90': 0x101004 if self.md_cold else 0,
                '0x10006430': 0, '0x10730000': 0 if self.scp_reset else 1,
                '0x10730004': 0 if self.scp_reset else 1,
                '0x10740000': int(not self.scp_reset or self.partial_reset),
                '0x10740004': int(not self.scp_reset or self.partial_reset)}

    def absent(self, *names):
        if self.modules.intersection(names):
            raise ValueError('live module remains')

    def quiescent(self):
        self.absent('n_gsm', 'pecm30_dpmaif')

    def read(self, path):
        assert str(path).startswith('/sys/module/pecm30_scp_stop/parameters/')
        return 'Y'

    def command(self, arguments):
        if arguments == ['dmesg']:
            return 'terminal cleanup evidence'
        assert self.locked
        action = arguments[0] + ':' + Path(arguments[1]).name
        self.trace.append(action)
        if action == self.fail:
            raise OSError('injected failure')
        if arguments[0] == 'rmmod':
            name = arguments[1]
            if name == 'scp_pwr2':
                assert self.md_cold and self.scp_reset
            if name == 'pecm30_md_loader':
                self.status['refcnt'] = '1'
            self.modules.remove(name)
        elif arguments[0] == 'insmod':
            name = Path(arguments[1]).stem.replace('-', '_')
            self.absent('pecm30_scp_sensor_event', 'pecm30_scp_logger')
            if name == 'pecm30_md_loader':
                assert arguments[2:] == ['inspect=1', 'power_off_only=1']
                self.md_cold = True
                self.status['refcnt'] = '2'
            else:
                assert name == 'pecm30_scp_stop' and self.md_cold
                self.scp_reset = True
            self.modules.add(name)
        else:
            raise AssertionError(arguments)
        return ''

    def write(self, path, value):
        assert self.locked and value == 2 and str(path).endswith('/release_generation')
        assert self.modules == {'pecm30_md_resource_owner'}
        CORE.verify_cold(self.registers())
        CORE.verify_scp_reset(self.registers())
        self.release_writes += 1
        self.trace.append('release:2')
        if self.fail == 'release:2':
            raise OSError('injected release failure')
        self.status = dict(CLEANUP.RELEASED2)


class CleanupTests(unittest.TestCase):
    def test_offline_default_never_loads_hardware(self):
        with patch('sys.argv', ['cleanup']), patch.object(CLEANUP, 'core_module') as loader, patch('builtins.print'):
            CLEANUP.main()
            loader.assert_not_called()

    def test_every_sealed_owner_field_is_required(self):
        for released, expected in ((False, CLEANUP.FAULT2), (True, CLEANUP.RELEASED2)):
            CLEANUP.validate_owner(dict(expected), released)
            for name, value in expected.items():
                changed = {**expected, name: '0' if value != '0' else '1'}
                with self.subTest(released=released, field=name), self.assertRaises(ValueError):
                    CLEANUP.validate_owner(changed, released)

    def run_fake(self, hardware, execute=True, directory=None):
        with patch.object(CLEANUP, 'preflight', side_effect=lambda core, device: device.preflight()):
            return CLEANUP.run(CORE, hardware, execute, Path(directory) if directory else None)

    def test_exact_drain_cold_reset_unmap_release_order(self):
        hardware = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result = self.run_fake(hardware, directory=directory)
            self.assertEqual(result['state'], 'failed-generation-2-released-owner-retained-idle')
            self.assertEqual(hardware.trace, ['rmmod:pecm30_scp_sensor_event', 'rmmod:pecm30_scp_logger',
                'insmod:pecm30-md-loader.ko', 'rmmod:pecm30_md_loader', 'insmod:pecm30-scp-stop.ko',
                'rmmod:scp_pwr2', 'rmmod:pecm30_scp_stop', 'release:2'])
            self.assertEqual(hardware.release_writes, 1)
            self.assertEqual(hardware.status, CLEANUP.RELEASED2)
            for name in ('new_generation_started', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed'):
                self.assertIs(result[name], False)
            with self.assertRaises(ValueError):
                self.run_fake(hardware, directory=directory)

    def test_each_failed_action_is_terminal_and_never_retried(self):
        reference = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            self.run_fake(reference, directory=directory)
        for index, action in enumerate(reference.trace):
            hardware = Hardware()
            hardware.fail = action
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.run_fake(hardware, directory=directory)
                self.assertEqual(hardware.trace, reference.trace[:index + 1])
                self.assertEqual(hardware.release_writes, int(action == 'release:2'))
                self.assertTrue((Path(directory) / ('fault2-cleanup-' + CLEANUP.BOOT_ID) / 'result.json').is_file())

    def test_partial_reset_refuses_unmap_and_release(self):
        hardware = Hardware()
        hardware.partial_reset = True
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, self.assertRaises(ValueError):
            self.run_fake(hardware, directory=directory)
        self.assertEqual(hardware.release_writes, 0)
        self.assertIn('scp_pwr2', hardware.modules)

    def test_preflight_does_not_change_hardware(self):
        hardware = Hardware()
        self.assertFalse(self.run_fake(hardware, execute=False)['hardware_changed'])
        self.assertFalse(hardware.trace)


if __name__ == '__main__':
    unittest.main()
