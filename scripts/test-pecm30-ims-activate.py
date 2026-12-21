#!/usr/bin/env python3
"""Simulated cold and already-admitted boots using the deployed client's request sequence."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
ACTIVATE = runpy.run_path(str(ROOT / 'scripts/pecm30-ims-activate.py'))
CLIENT = runpy.run_path(str(ROOT / 'out/pecm30-ims-prefix-sync-20261214' / ACTIVATE['PEER'].name /
                           'pecm30-ims-admission.py'))
FIXTURES = runpy.run_path(str(ROOT / 'scripts/test-pecm30-ims-admission.py'))


class Activation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.attempt = Path(directory.name) / 'attempt'
        self.proof = Mock(return_value=dict(registered=True, services=5, business_verified=False))
        self.monitor = {'Registered': Mock(return_value=Mock(check=self.proof))}
        self.owner = Mock(access=32768, run=self.run_session)
        self.client = dict(CLIENT, load_reader=Mock(), ColdSession=Mock(return_value=self.owner))
        self.bus = Mock()
        self.states = deepcopy(FIXTURES['statuses']())
        self.calls = []
        self.phases = []
        self.helper = Mock(return_value=(1, 2))
        self.index = 0

    def request(self, method, profile=None, **kwargs):
        self.calls.append((method, profile))
        if method != 'GetStatus':
            self.index += 1
        return self.states[self.index]

    def record(self, phase):
        self.phases.append(phase)
        (self.attempt / phase).write_text(json.dumps(dict(phase=phase)))

    def run_session(self, profile):
        self.attempt.mkdir()
        self.bus.call.side_effect = self.request
        admission = CLIENT['Admission'](self.bus, self.owner.access, CLIENT['generations'](self.states[0]),
                                        Mock(), self.owner.guard, self.record)
        self.assertEqual(admission.inspect(), profile)
        return admission.register(self.helper)

    def run_entry(self, ensure=True):
        return ACTIVATE['operate'](self.client, self.monitor, 'boot', self.attempt, ensure)

    def test_no_action_by_default(self):
        self.assertEqual(self.run_entry(False), dict(state='ready', profile='volte-vonr-sms', started=False,
                                                    registered=False))
        self.assertFalse(self.attempt.exists())
        self.assertFalse(self.calls)

    def check_once(self, access, profile):
        self.owner.access = access
        self.assertTrue(self.run_entry()['started'])
        self.assertFalse(self.run_entry()['started'])
        self.assertFalse(self.run_entry(False)['started'])
        self.assertEqual([request for request in self.calls if request[0] != 'GetStatus'],
                         [(key, None) for key in CLIENT['METHODS']] + [('Start', profile)])
        self.assertEqual(tuple(self.phases), CLIENT['Attempt'].sequence)
        self.assertEqual(self.proof.call_count, 3)
        self.client['ColdSession'].assert_called_once()
        self.helper.assert_called_once()

    def test_lte(self):
        self.check_once(16384, 'volte-sms')

    def test_nr(self):
        self.check_once(32768, 'volte-vonr-sms')

    def test_interrupted(self):
        self.helper.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_entry()
        with self.assertRaisesRegex(ValueError, 'unconfirmed'):
            self.run_entry()
        self.assertNotIn('start', self.phases)
        self.helper.assert_called_once()

    def test_foreign_symlink(self):
        self.attempt.symlink_to('missing')
        with self.assertRaisesRegex(ValueError, 'unconfirmed'):
            self.run_entry()
        self.client['ColdSession'].assert_not_called()

    def test_racing_client(self):
        self.owner.guard.side_effect = lambda listener: self.attempt.mkdir()
        with self.assertRaisesRegex(ValueError, 'changed during preflight'):
            self.run_entry()
        self.assertFalse(self.calls)

    def test_declined(self):
        self.owner.guard.side_effect = ValueError('busy')
        with self.assertRaisesRegex(ValueError, 'busy'):
            self.run_entry()
        self.assertFalse(self.attempt.exists())

    def test_stale_success(self):
        self.attempt.mkdir()
        self.record('registered')
        self.proof.side_effect = ValueError('withdrawn')
        with self.assertRaisesRegex(ValueError, 'withdrawn'):
            self.run_entry()
        self.client['ColdSession'].assert_not_called()

    def test_manifests(self):
        manifests = [('settle', ROOT / 'out/pecm30-ims-settle-20261214/stage-v1', False),
                     ('prefix-sync', ROOT / 'out/pecm30-ims-prefix-sync-20261214' / ACTIVATE['PEER'].name, True)]
        for name, root, peer in manifests:
            listing = (ROOT / f'artifacts/pecm30-ims-{name}-20261214/files.sha256').read_bytes()
            with patch.dict(ACTIVATE['verify_files'].__globals__, pinned=Mock()) as scope:
                ACTIVATE['verify_files'](root, listing, peer)
                self.assertEqual(scope['pinned'].call_count, 5 if peer else 29)
                with self.assertRaises(ValueError):
                    ACTIVATE['verify_files'](root, listing.split(b'\n', 1)[1], peer)


if __name__ == '__main__':
    unittest.main()
