#!/usr/bin/env python3
"""Verify the distinct PM6 continuation and bounded full-frame trace ownership before hardware use."""

import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('cold_logind_long_builder', ROOT / 'scripts/build-pecm30-cold-logind-long.py')
FIXTURE = load('cold_logind_long_existing_cases', ROOT / 'scripts/test-pecm30-cold-logind-pm.py')
STATE = load('cold_logind_long_actual_state', ROOT / 'scripts/pecm30-cold-long-state.py')


class LongTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'out')
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.package = self.base / 'package'
        self.pins = BUILD.build(self.package)
        self.control = load('test_actual_cold_logind_long_derived', self.package / 'pecm30-cold-logind-long.py')

    def test_only_one_new_300_second_window_and_separate_cleanup_entrypoint(self):
        self.assertEqual(self.control.PLAN, ('rtc-300s',))
        current = self.control.context('rtc-300s')
        self.assertEqual((current['debug'], current['seconds']), ('none', 300))
        self.assertIn('logind-long-v1-', str(current['directory']))
        self.assertIn('logind-long-cleanup-v1', current['timer'])
        self.assertEqual(self.control.BOOT_ID, FIXTURE.CONTROL.BOOT_ID)
        source = (self.package / 'pecm30-cold-logind-long.py').read_text()
        self.assertIn("initial_reader = accepted.hardware()[3]", source)
        self.assertIn(BUILD.PM6_HASH, source)
        self.assertIn(BUILD.PM6_RESULT_HASH, source)
        self.assertIn("continuous(pm, json.loads(json.dumps(accepted)), json.loads(json.dumps(previous)))", source)
        self.assertIn('restore_trace(factory, device, pm, reader, current)', source)
        self.assertNotIn("'devices', 'platform', 'processors', 'core'", source)

    def test_default_and_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['long']), patch.object(self.control, 'dependencies') as dependencies, patch('builtins.print'):
            self.control.main()
            dependencies.assert_not_called()
        with patch('sys.argv', ['long', '--execute']), patch.object(self.control, 'dependencies') as dependencies:
            with self.assertRaises(SystemExit):
                self.control.main()
            dependencies.assert_not_called()

    def trace_fixture(self):
        current = {'directory': self.base / 'trace'}
        current['directory'].mkdir()
        factory, device, pm, reader = (MagicMock() for unused in range(4))
        factory.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
        pm.PARAMETERS = self.base / 'parameters'
        selected = {'value': '0'}
        reader.read.side_effect = lambda path: selected['value'] if path == self.control.TRACE_PARAMETER else '0'
        reader.write.side_effect = lambda path, value: selected.update(value=value)
        return factory, device, pm, reader, current, selected

    def test_trace_has_protected_ownership_and_restores_after_success_or_interruption(self):
        factory, device, pm, reader, current, selected = self.trace_fixture()
        self.control.start_trace(factory, device, pm, reader, current)
        self.assertEqual(selected['value'], '4')
        self.control.restore_trace(factory, device, pm, reader, current)
        self.control.restore_trace(factory, device, pm, reader, current)
        self.assertEqual(selected['value'], '0')
        self.assertEqual([call.args[1] for call in reader.write.call_args_list], ['4', '0'])
        self.assertEqual(json.loads((current['directory'] / 'trace-end.json').read_text())['debug'], '0')
        device.radio.protected.assert_called()

    def test_foreign_debug_and_modified_lease_are_not_overwritten(self):
        factory, device, pm, reader, current, selected = self.trace_fixture()
        self.control.start_trace(factory, device, pm, reader, current)
        selected['value'] = '2'
        with self.assertRaisesRegex(ValueError, 'another owner'):
            self.control.restore_trace(factory, device, pm, reader, current)
        self.assertEqual(selected['value'], '2')
        (current['directory'] / 'trace-ownership.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'ownership changed'):
            self.control.restore_trace(factory, device, pm, reader, current)

    def test_physical_trace_conflict_prevents_debug_write(self):
        factory, device, pm, reader, current, selected = self.trace_fixture()
        reader.read.side_effect = lambda path: '0' if path == self.control.TRACE_PARAMETER else '1'
        with self.assertRaises(ValueError):
            self.control.start_trace(factory, device, pm, reader, current)
        reader.write.assert_not_called()

    def test_long_window_requires_original_300_seconds_not_a_shorter_success(self):
        before, after = FIXTURE.snapshots()
        armed, returned = FIXTURE.observations()
        armed['remaining_seconds'] = 297
        with self.assertRaisesRegex(ValueError, 'ended early'):
            self.control.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before, after,
                                self.control.context('rtc-300s'), FIXTURE.MM_JOURNAL, FIXTURE.SLEEP_JOURNAL, returned, armed)
        returned['clock']['boottime_ns'] = 303_000_000_000
        report = self.control.verify(FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL, before, after,
                                     self.control.context('rtc-300s'), FIXTURE.MM_JOURNAL, FIXTURE.SLEEP_JOURNAL, returned, armed)
        self.assertTrue(report['RTC_full_window_verified'])

    def actual_files(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-cold-logind-long-v1.tar.gz'
        self.assertEqual(BUILD.digest(path), 'ee3f81a249dd840497951752c8aa49423e678c7fc5cb19104816183245fe3765')
        base = 'var/lib/pecm30-source-coldboot-20261210/'
        with tarfile.open(path) as archive:
            files = {entry.name.removeprefix(base): archive.extractfile(entry).read() for entry in archive if entry.isfile()}
        with tarfile.open(ROOT / 'artifacts/pecm30-md-recovery-20261210/device-cold-logind-PM-v1.tar.gz') as archive:
            previous = json.load(archive.extractfile(base + 'logind-pm-v1-' + self.control.BOOT_ID + '/after.json'))
        return files, previous

    def replay(self, files, previous):
        return STATE.replay(self.control, FIXTURE.COLD, FIXTURE.PM, FIXTURE.BACKEND, FIXTURE.JOURNAL,
                            FIXTURE.SOURCE, previous, files.__getitem__)

    def test_actual_new_300_second_window_and_quiet_transport_are_not_inferred_from_old_sleep(self):
        files, previous = self.actual_files()
        seal = {'boot_id': self.control.BOOT_ID, 'files': {name: STATE.digest(data) for name, data in files.items()}}
        self.assertEqual(STATE.digest((json.dumps(seal, indent=2, sort_keys=True) + '\n').encode()), STATE.SEAL_HASH)
        after, proof = self.replay(files, previous)
        self.assertEqual((after['stats']['success'], after['parameters']['svc_pm_noirq_count']), ('7', '6'))
        self.assertEqual(after['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/7')
        self.assertEqual(proof['observed_suspended_ns'], 295066498478)
        self.assertEqual((proof['RTC_child_IRQ_before'], proof['RTC_child_IRQ_after']), (2, 3))
        self.assertEqual(proof['wake_irq'], {'irq': '133', 'errno': None})
        self.assertTrue(all(value == 0 for value in proof['quiet_transport_delta'].values()))

    def test_modified_RTC_quiet_transport_or_claimed_history_is_rejected(self):
        for filename, update in (('rtc-300s/returned.json', lambda value: value.update(RTC_child_IRQ=2)),
                                 ('rtc-300s/trace-end.json', lambda value: value['physical'].update(at_rx_bytes=1)),
                                 ('result.json', lambda value: value.update(final_PM_success='22'))):
            with self.subTest(filename=filename):
                files, previous = self.actual_files()
                name = 'logind-long-v1-' + self.control.BOOT_ID + '/' + filename
                value = json.loads(files[name])
                update(value)
                files[name] = json.dumps(value).encode()
                with self.assertRaises(ValueError):
                    self.replay(files, previous)

    def test_new_observer_default_and_wrong_boot_do_not_access_hardware(self):
        with patch('sys.argv', ['state']), patch.object(STATE, 'hardware') as hardware, patch('builtins.print'):
            STATE.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute']), patch.object(STATE, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                STATE.main()
            hardware.assert_not_called()


if __name__ == '__main__':
    unittest.main()
