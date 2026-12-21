#!/usr/bin/env python3
"""Exercise only archived and synthetic IMS status; never access the system bus."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
TIMELINE = runpy.run_path(str(ROOT / 'scripts/pecm30-ims-timeline.py'))
CLIENT = runpy.run_path(str(ROOT / 'out/pecm30-ims-settle-20261214/stage-v1/pecm30-ims-admission.py'))
FIXTURES = runpy.run_path(str(ROOT / 'scripts/test-pecm30-ims-admission.py'))


class Timeline(unittest.TestCase):
    def setUp(self):
        self.idle, *_, self.registered = FIXTURES['statuses']()
        self.expected = CLIENT['generations'](self.idle)
        self.status = deepcopy(self.idle)
        self.control = self.status['configuration-control']['data']

    def read(self):
        return TIMELINE['snapshot'](CLIENT, self.status, self.expected)

    def test_registration_is_not_service_verification(self):
        self.assertEqual(self.read()['phase'], 'passive')
        self.status = self.registered
        self.assertEqual(self.read()['phase'], 'registration-reported')
        self.assertNotIn('success', self.read())

    def test_prefix_and_detach(self):
        self.control['mode']['data'] = 'waiting-registration'
        self.control['configuration-accepted']['data'] = True
        self.assertEqual(self.read()['phase'], 'no-confirmed-interface')
        self.control['private-interface-pending']['data'] = True
        self.assertEqual(self.read()['phase'], 'interface-pending')
        self.control['private-interface-pending']['data'] = False
        self.control['private-interface-confirmed']['data'] = 100
        self.assertEqual(self.read()['phase'], 'interface-without-confirmed-prefix')
        self.control['private-prefix-waiting']['data'] = True
        self.assertEqual(self.read()['phase'], 'waiting-prefix')
        self.control['private-prefix-waiting']['data'] = False
        self.control['private-global-confirmed']['data'] = True
        self.assertEqual(self.read()['phase'], 'prefix-confirmed-no-registration')
        self.control['private-interface-rejected']['data'] = True
        self.assertEqual(self.read()['phase'], 'interface-rejected')
        self.control['private-network-detached']['data'] = True
        self.assertEqual(self.read()['phase'], 'network-detached')

    def test_missing_historical_flags_are_not_negative_evidence(self):
        archive = ROOT / 'artifacts/pecm30-ims-lhif-live-20261213/registration.tar'
        with tarfile.open(archive) as stored:
            self.status = json.load(stored.extractfile(next(item for item in stored if item.name.endswith('/after.json'))))
        self.assertEqual(self.status['configuration-control']['data']['mode']['data'], 'faulted')
        self.expected = CLIENT['generations'](self.status)
        with self.assertRaises(KeyError):
            self.read()

    def test_no_raw_failures_or_addresses(self):
        self.control['failure'] = dict(type='s', data='PRIVATE cause')
        self.status['reject-known']['data'] = True
        self.status['reject-cause'] = dict(type='u', data=27)
        self.status['reject-type'] = dict(type='s', data='PRIVATE type')
        reports = self.status['registration-reports']['data']
        reports['EIMSREGURI'] = dict(type='s', data='PRIVATE URI')
        reports['EIREG']['data'].update(observed=dict(type='b', data=True), rat=dict(type='i', data=5))
        row = self.read()
        self.assertEqual((row['phase'], row['rat'], row['reject']), ('control-fault', 5, 27))
        self.assertNotIn('PRIVATE', json.dumps(row))

    def test_bad_modes_types_and_replacement(self):
        for record, name, value in ((self.status, 'api-generation', 100), (self.status, 'generation', 100),
                                    (self.control, 'generation', 100), (self.control, 'mode', 'PRIVATE'),
                                    (self.status, 'revision', True), (self.control, 'private-interface-confirmed', -1)):
            with self.subTest(name=name), patch.dict(record[name], data=value), self.assertRaises(ValueError):
                self.read()

    def test_failure_only_reads_status(self):
        observe = TIMELINE['observe']
        guard = Mock()
        window = SimpleNamespace(bus=Mock(), expected=self.expected, events=Path('/no-journal'),
                                 helper={'DRIVER': 'no-module'})
        window.bus.call.return_value = self.status
        self.control['mode']['data'] = 'faulted'
        with patch.dict(observe.__globals__, check_owner=guard, counters=Mock(return_value={})):
            self.assertEqual(list(observe(CLIENT, window, 0))[0]['phase'], 'control-fault')
            self.assertEqual(guard.call_count, 2)
            self.assertEqual(window.bus.call.call_count, 1)
            self.assertEqual(window.bus.call.call_args.args, ('GetStatus',))
            window.bus.reset_mock()
            window.bus.call.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                list(observe(CLIENT, window, 0))
            self.assertEqual(window.bus.call.call_count, 1)
            self.assertEqual(window.bus.call.call_args.args, ('GetStatus',))
            guard.side_effect = ValueError
            with self.assertRaises(ValueError):
                list(observe(CLIENT, window, 0))
            self.assertEqual(window.bus.call.call_count, 1)


if __name__ == '__main__':
    unittest.main()
