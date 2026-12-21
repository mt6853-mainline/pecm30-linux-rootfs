#!/usr/bin/env python3
"""Exercise mode changes and release failures without a modem or system bus."""

from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


TOOL = runpy.run_path(str(Path(__file__).with_name('pecm30-ims-lte-window.py')))
Window, AUTO, LTE = (TOOL[key] for key in ('Window', 'AUTO', 'LTE'))


class WindowTests(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        root = Path(base.name)
        window = self.window = Window.__new__(Window)
        self.actions = []
        self.current = AUTO
        window.context = dict(boot='sample')
        window.boot = 'sample'
        window.directory = root / 'window'
        window.attempt = root / 'attempt'
        window.release = root / 'release'
        window.activation_proof = None
        window.owner = ':1.50'
        window.reader = dict(MODEM='/modem', MANAGER='test.MM')
        window.client = dict(sync_directory=Mock(), private=Mock(return_value=(3, 8)))
        window.activation = dict(operate=self.register, MASKED='isolation')
        self.active = SimpleNamespace(access=16384, check=Mock(return_value=dict(mapping=(100, 1, True),
                                      reported_access='lte', receipt_age_s=95)))
        window.monitor = dict(Registered=Mock(return_value=self.active))
        window.mode = lambda: self.current
        window.wait_radio = Mock()
        window.no_dma = Mock()
        window.camped = Mock(return_value=True)
        window.require_quiet = Mock()
        window.cold_session = Mock()
        window.same_owner = Mock()
        self.release = Mock(side_effect=self.release_once)
        self.enterContext(patch.dict(TOOL['RELEASE'], operate=self.release))
        self.enterContext(patch.object(TOOL['subprocess'], 'run', side_effect=self.radio))
        self.enterContext(patch.object(TOOL['time'], 'sleep'))
        self.enterContext(patch('builtins.print'))

    def register(self, client, monitor, boot, attempt, ensure):
        self.assertTrue(ensure)
        self.assertEqual(self.current, LTE)
        self.actions.append('register')
        attempt.mkdir()
        (attempt / 'registered').touch()
        return dict(started=True, registered=True, services=5, access=16384, reported_access='lte', mapping=(100, 1, True))

    def release_once(self, client, session, path, modes, execute):
        self.assertTrue(execute)
        self.assertEqual(self.current, LTE)
        self.actions.append('stop')
        return dict(released=True)

    def radio(self, arguments, **kwargs):
        self.assertEqual(arguments[0], 'busctl')
        self.assertEqual(arguments[-4:-2], ['SetCurrentModes', '(uu)'])
        self.assertIn('--auto-start=no', arguments)
        self.assertIn(self.window.owner, arguments)
        self.current = list(map(int, arguments[-2:]))
        self.actions.append(self.current)

    def test_complete(self):
        self.window.run(True)
        self.assertEqual(self.actions, [LTE, 'register', 'stop', AUTO])
        self.assertTrue((self.window.directory / 'restored.json').exists())
        with self.assertRaisesRegex(ValueError, 'used boot'):
            self.window.run(True)

    def test_preflight_only(self):
        self.window.run(False)
        self.assertFalse(self.actions)
        self.assertFalse(self.window.directory.exists())

    def test_timeout_before_ims(self):
        self.window.wait_radio.side_effect = [TimeoutError, None]
        with self.assertRaises(TimeoutError):
            self.window.run(True)
        self.assertEqual(self.actions, [LTE, AUTO])

    def test_failed_stop(self):
        self.release.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.window.run(True)
        self.release.assert_called_once()
        self.assertEqual(self.actions, [LTE, 'register'])

    def test_unconfirmed_or_competing(self):
        def competitor(*args):
            return dict(self.register(*args), started=False)

        self.window.activation['operate'] = competitor
        with self.assertRaisesRegex(ValueError, 'unverified activation'):
            self.window.run(True)
        self.release.assert_not_called()
        self.assertEqual(self.actions, [LTE, 'register'])

    def test_mapping_replaced(self):
        self.active.check.return_value['mapping'] = (900, 2, True)
        with self.assertRaisesRegex(ValueError, 'LTE session replaced'):
            self.window.run(True)
        self.release.assert_not_called()
        self.assertEqual(self.actions, [LTE, 'register'])

    def test_lost_directory(self):
        self.window.client['private'].side_effect = [(3, 8), (3, 9)]
        with self.assertRaisesRegex(ValueError, 'LTE session replaced'):
            self.window.run(True)
        self.release.assert_not_called()
        self.assertEqual(self.actions, [LTE, 'register'])

    def test_degraded_before_lease(self):
        self.window.camped.side_effect = [True, False]
        with self.assertRaisesRegex(ValueError, 'LTE changed'):
            self.window.run(True)
        self.assertEqual(self.actions, [LTE, AUTO])

    def test_guarded_radio(self):
        self.window.no_dma.side_effect = ValueError('DMA')
        with self.assertRaisesRegex(ValueError, 'DMA'):
            self.window.run(True)
        self.assertFalse(self.actions)

    def test_unconfirmed_release(self):
        self.release.side_effect = None
        self.release.return_value = dict(released=False)
        with self.assertRaisesRegex(ValueError, 'release unproved'):
            self.window.run(True)
        self.assertEqual(self.actions, [LTE, 'register'])


if __name__ == '__main__':
    unittest.main()
