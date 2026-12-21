#!/usr/bin/env python3
"""Non-hardware tests for the one-way masked handoff."""

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location('masked_exit', Path(__file__).with_name('pecm30-ims-masked-exit.py'))
target = importlib.util.module_from_spec(spec)
spec.loader.exec_module(target)


class Handoff(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(dir=Path('out'))
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.handler = object.__new__(target.MaskedExit)
        self.handler.evidence = self.root / 'evidence'
        self.handler.boot = 'test-only'
        self.handler.window = SimpleNamespace(HANDOFF=Path('fake'), HANDOFF_HASH='match', digest=lambda path: 'match')
        self.handler.files = Mock()
        self.handler.files.position.return_value = (7, True)
        self.handler.api = dict(FILES=Mock(), MAINT=Mock(), execute=Mock())
        self.handler.radio = Mock()
        self.handler.commit = Mock()
        self.handler.check = Mock()
        self.watchdog = self.replace('watchdog', return_value=0)
        self.replace('marker_status', return_value={'marked': 'Y'})

    def replace(self, name, **options):
        replacement = patch.object(target, name, **options)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def test_default_issues_no_command(self):
        self.assertEqual(self.handler.run(False)['state'], 'preflight-passed-no-reset')
        self.assertFalse(self.handler.evidence.exists())
        self.handler.api['execute'].assert_not_called()
        self.handler.commit.commit_reset.assert_not_called()

    def test_partial_install(self):
        for position in [(0, False), (6, False), (7, False)]:
            self.handler.files.position.return_value = position
            with self.assertRaisesRegex(ValueError, 'published'):
                self.handler.run(True)
        self.handler.check.assert_not_called()

    def test_no_marker_on_changed_watchdog(self):
        self.watchdog.side_effect = [0, 1]
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.handler.run(True)
        self.handler.api['execute'].assert_not_called()
        self.handler.commit.commit_reset.assert_not_called()

    def test_post_marker_failure_not_retryable(self):
        self.handler.check.side_effect = [None, None, ValueError('off lost')]
        with self.assertRaisesRegex(ValueError, 'off lost'):
            self.handler.run(True)
        with self.assertRaisesRegex(ValueError, 'consumed'):
            self.handler.run(True)
        self.handler.api['execute'].assert_called_once()
        self.handler.commit.commit_reset.assert_not_called()

    def test_returned_commit_never_repeats(self):
        with self.assertRaisesRegex(RuntimeError, 'never retry'):
            self.handler.run(True)
        with self.assertRaisesRegex(ValueError, 'consumed'):
            self.handler.run(True)
        self.handler.commit.commit_reset.assert_called_once()
        self.handler.api['execute'].assert_called_once_with(['insmod', 'fake', 'prepare=1'])

    def test_wrong_image(self):
        with self.assertRaisesRegex(ValueError, 'image'):
            target.operate('test-only', 'wrong')

    def test_rtc_readback(self):
        parameters = self.root / 'parameters'
        parameters.mkdir()
        for key, value in [('marked', 'Y'), ('scp_stopped', 'Y'), ('pdn1_before', '16'), ('pdn1_after', '8208')]:
            (parameters / key).write_text(value)
        self.assertEqual(read_marker(self.root)['pdn1_after'], '8208')
        for key, value in [('marked', 'N'), ('scp_stopped', 'N'), ('pdn1_before', '8208'), ('pdn1_after', '8192')]:
            previous = (parameters / key).read_text()
            (parameters / key).write_text(value)
            with self.assertRaisesRegex(ValueError, 'acknowledgement'):
                read_marker(self.root)
            (parameters / key).write_text(previous)


read_marker = target.marker_status
if __name__ == '__main__':
    unittest.main()
