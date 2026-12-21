#!/usr/bin/env python3
"""Replay an MM registration result overtaken by a complete prefix receipt, without a modem."""

from copy import deepcopy
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve()
if __name__ == '__main__' and '--inside' not in sys.argv:
    raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
        '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--ro-bind', HERE.parents[1], '/workspace',
        '--tmpfs', '/run', '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--unshare-pid', '--die-with-parent',
        '--clearenv', '--setenv', 'PATH', '/usr/bin:/usr/sbin', '--setenv', 'LC_ALL', 'C', '--', sys.executable, '-IB',
        '/workspace/scripts/' + HERE.name, '--inside', *sys.argv[1:]], timeout=30).returncode)


BASELINE = '--baseline' in sys.argv
if BASELINE:
    sys.argv.remove('--baseline')
assert __debug__ and '--inside' in sys.argv and not Path('/sys').exists() and not Path('/run/dbus').exists()
FIXTURE = runpy.run_path(str(HERE.with_name('test-pecm30-ims-admission.py')))
RELEASE = 'ra-client' if BASELINE else 'prefix-sync'
WORK = HERE.parents[1] / f'out/pecm30-ims-{RELEASE}-20261214'
CLIENT = runpy.run_path(str(next(WORK.glob('pecm30-ims-ra-*/pecm30-ims-admission.py'))))


def events(phases, generation=1, transport=100):
    return [dict(phase=phase, netns=77, index=2, generation=generation, transport=transport, up=True)
            for phase in phases.split()]


class PrefixRace(unittest.TestCase):
    def setUp(self):
        self.assigned = FIXTURE['statuses']()[-1]
        self.start = deepcopy(self.assigned)
        control = self.start['configuration-control']['data']
        control['private-global-confirmed']['data'] = False
        control['private-prefix-waiting']['data'] = True
        self.steps = events('listening accepted creating loading starting running')
        self.steps.append(dict(phase='ready', netns=77, index=2, generation=0, transport=0, up=None))
        self.steps.extend(events('applying configured sending confirmed prefix-absent'))
        self.delivery = events('prefix-derived sending confirmed')
        self.bus = Mock()
        self.bus.call.side_effect = [self.assigned, self.assigned]
        self.guards = []
        self.admission = CLIENT['Admission'](self.bus, 32768, CLIENT['generations'](self.start), Mock(), self.guard, Mock())

    def guard(self, listener, active):
        self.assertEqual(listener, 'same')
        self.guards.append(active)
        self.assertEqual(CLIENT['confirmed_mapping'](self.steps + self.delivery, active, 77), 2)

    def confirm(self):
        return self.admission.confirm_registration('same', self.start, 0)

    def test_prefix_passes_start(self):
        self.assertEqual(self.confirm(), (100, 1, True))
        self.assertEqual(self.guards, [(100, 1, False)] + [(100, 1, True)] * 3)
        self.assertEqual([item.args for item in self.bus.call.call_args_list], [('GetStatus',)] * 2)

    def test_prefix_passes_second_read(self):
        self.bus.call.side_effect = [self.start, self.assigned, self.assigned]
        self.admission.guard = lambda listener, active: self.guard(listener, active) if self.bus.call.called else None
        self.assertEqual(self.confirm(), (100, 1, True))
        self.assertEqual([item.args for item in self.bus.call.call_args_list], [('GetStatus',)] * 3)

    def test_no_advance_before_wait(self):
        self.start['configuration-control']['data']['private-prefix-waiting']['data'] = False
        with self.assertRaises(ValueError):
            self.confirm()
        self.bus.call.assert_not_called()

    def test_must_be_same_complete_receipt(self):
        for rows in [events('prefix-derived'), events('prefix-derived sending'), events('prefix-derived sending rejected'),
                     events('prefix-derived sending confirmed', generation=2), events('prefix-derived sending confirmed', transport=900),
                     events('prefix-derived sending confirmed uncertain')]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.delivery = rows
                self.confirm()
        self.bus.call.assert_not_called()

    def test_no_promotion_on_stale_read(self):
        self.bus.call.side_effect = [self.start]
        with self.assertRaises(ValueError):
            self.confirm()
        self.assertLessEqual(self.bus.call.call_count, 1)

    def test_fresh_pair_required(self):
        for key, value in [('private-interface-generation', 2), ('private-interface-confirmed', 900),
                           ('private-global-confirmed', False), ('private-interface-pending', True),
                           ('private-network-detached', True), ('active-services', 4)]:
            changed = deepcopy(self.assigned)
            changed['configuration-control']['data'][key]['data'] = value
            for answers in ([changed], [self.assigned, changed]):
                self.bus.call.side_effect = answers
                with self.subTest(key=key, position=len(answers)), self.assertRaises(ValueError):
                    self.confirm()

    def test_lost_guard_not_retried(self):
        self.admission.guard = Mock(side_effect=ValueError('owner changed'))
        with self.assertRaisesRegex(ValueError, 'owner changed'):
            self.confirm()
        self.bus.call.assert_not_called()

    def test_changed_voice_revision_or_instance(self):
        for key in ('generation', 'vops-indication-revision', 'api-generation'):
            changed = deepcopy(self.assigned)
            changed[key]['data'] += 1
            self.bus.call.side_effect = [self.assigned, changed]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.confirm()

    def test_slow_guard_cannot_extend_confirmation(self):
        with patch.object(CLIENT['time'], 'monotonic', side_effect=[1, 2, 3, 6]), self.assertRaisesRegex(ValueError, 'timed out'):
            self.confirm()
        self.assertEqual([item.kwargs['deadline'] for item in self.bus.call.call_args_list], [6, 6])

    def test_original_sequence_still_uses_one_start(self):
        fixture = FIXTURE['Session']()
        fixture.setUp()
        fixture.admission = CLIENT['Admission'](fixture, 32768, fixture.epoch, Mock(), fixture.guard, fixture.record.append)
        fixture.test_proof_and_attempt_once()

    def test_no_retry_when_current_owner_fails(self):
        def changed(listener, active):
            if active[2]:
                raise ValueError('lost current owner')
            self.guard(listener, active)

        self.admission.guard = changed
        with self.assertRaisesRegex(ValueError, 'lost current owner'):
            self.confirm()
        self.bus.call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
