#!/usr/bin/env python3
"""Test the registration window in isolation. No real service or device access."""

from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__' and '--inside' not in sys.argv:
    raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
        '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--ro-bind', ROOT, '/workspace', '--tmpfs', '/run',
        '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--unshare-pid', '--die-with-parent', '--chdir', '/workspace',
        '--clearenv', '--setenv', 'PATH', '/usr/bin:/usr/sbin', '--setenv', 'LC_ALL', 'C', '--', sys.executable, '-IB',
        '/workspace/scripts/test-pecm30-ims-admission.py', '--inside', *sys.argv[1:]], timeout=45).returncode)
if '--inside' in sys.argv:
    sys.argv.remove('--inside')

spec = importlib.util.spec_from_file_location('admission', ROOT / 'scripts/pecm30-ims-admission.py')
CLIENT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CLIENT)
STAGE = ROOT / 'out/pecm30-ims-alive-20261213/stage-v1'


def statuses():
    responses = {}
    with tarfile.open(ROOT / 'artifacts/pecm30-ims-lhif-live-20261213/registration.tar') as archive:
        for entry in archive:
            if entry.name.endswith('-result.json'):
                name = Path(entry.name).name.removesuffix('-result.json')
                responses[name] = json.loads(json.load(archive.extractfile(entry))['stdout'])['data'][0]
    states = [responses[method] for method in CLIENT.METHODS]
    for status in states:
        control = status['configuration-control']['data']
        for name in ('private-interface-generation', 'private-interface-mtu', 'requested-services', 'active-services'):
            control.setdefault(name, dict(type='u', data=0))
        for name in ('private-interface-rejected', 'private-network-detached', 'private-rsra-accepted', 'private-eif-accepted', 'private-global-confirmed',
                     'private-prefix-waiting', 'registration-recheck-deferred', 'speech-stop-pending', 'speech-start-inhibited'):
            control.setdefault(name, dict(type='b', data=False))
    fresh = deepcopy(states[0])
    fresh['transport-observation']['data']['known']['data'] = False
    del fresh['transport-observation']['data']['feature-version']
    registered = deepcopy(states[-1])
    for name in ('registered', 'capabilities-known', 'voice-available', 'sms-available'):
        registered[name]['data'] = True
    registered['capabilities']['data'] = 5
    registered['vops-query-indication-revision'] = dict(type='t', data=0)
    bearer = registered['bearer-control']['data']
    for name, value in (('mode', 2), ('epoch', 1), ('notification-mode-uncertain', False),
                        ('subscription-attempted', True), ('durable-intent', True)):
        bearer[name]['data'] = value
    control = registered['configuration-control']['data']
    for name in ('private-rsra-accepted', 'private-eif-accepted', 'configuration-accepted', 'durable-intent', 'private-global-confirmed'):
        control[name]['data'] = True
    for name, value in (('mode', 'registered'), ('private-interface-confirmed', 100), ('private-interface-generation', 1),
                        ('requested-services', 5), ('active-services', 5)):
        control[name] = dict(type='s' if isinstance(value, str) else 'u', data=value)
    return [fresh, *states, registered]


class Session(unittest.TestCase):
    def setUp(self):
        self.states = statuses()
        self.epoch = CLIENT.generations(self.states[0])
        self.record = []
        self.calls = []
        self.index = 0
        self.guard = Mock()
        self.helper = Mock(return_value=(1, 2))
        self.admission = CLIENT.Admission(self, 32768, self.epoch, Mock(), self.guard, self.record.append)

    def call(self, method, profile=None, *, deadline=None):
        self.calls.append(method)
        if deadline is not None:
            self.assertEqual(method, 'GetStatus')
            self.assertIsNone(profile)
        if method == 'Start':
            self.assertEqual(profile, 'volte-vonr-sms')
            self.index += 1
        elif method != 'GetStatus':
            self.assertEqual(method, CLIENT.METHODS[self.index])
            self.index += 1
        return self.states[self.index]

    def test_proof_and_attempt_once(self):
        self.assertEqual(self.admission.inspect(), 'volte-vonr-sms')
        self.assertNotIn('Start', self.calls)
        result = self.admission.register(self.helper)
        self.assertTrue(result['registered'] and result['prefix_confirmed'])
        self.assertFalse(result['business_verified'])
        self.assertEqual(tuple(self.record), CLIENT.Attempt.sequence)
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.assertEqual(self.calls.count('Start'), 1)

    def test_no_registration_without_observations(self):
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.helper.assert_not_called()
        self.assertFalse(self.calls)

    def radio_cache(self):
        for position in (0, 1):
            transport = self.states[position]['transport-observation']
            self.states[position] = deepcopy(self.states[2])
            self.states[position]['transport-observation'] = transport

    def test_inspect_after_radio_query(self):
        self.radio_cache()
        for status in self.states[2:]:
            status['revision']['data'] += 2
        self.assertEqual(self.admission.inspect(), 'volte-vonr-sms')
        self.assertEqual(self.record, [*CLIENT.METHODS, 'ready'])
        self.assertEqual(self.calls.count('Refresh'), 1)
        self.helper.assert_not_called()

    def test_cached_reply_not_current(self):
        self.radio_cache()
        with self.assertRaisesRegex(ValueError, 'fresh radio query'):
            self.admission.inspect()
        self.assertEqual(self.record, ['InspectTransport', 'Refresh'])

    def test_radio_only(self):
        fresh = deepcopy(self.states[2])
        fresh['vops-query-indication-revision'] = deepcopy(fresh['vops-indication-revision'])
        fresh['transport-observation'] = deepcopy(self.states[0]['transport-observation'])
        self.admission.bus = Mock()
        self.admission.bus.call.side_effect = [self.states[0], fresh, fresh]
        result = self.admission.refresh_only()
        self.assertEqual(result['profile'], 'volte-vonr-sms')
        self.assertFalse(result['registered'] or result['registration_attempted'])
        self.assertEqual([item.args for item in self.admission.bus.call.call_args_list],
                         [('GetStatus',), ('Refresh',), ('GetStatus',)])
        self.assertFalse(self.record)
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.helper.assert_not_called()

    def test_radio_only_rejects_changed_or_consumed(self):
        baseline = deepcopy(self.states[2])
        baseline['transport-observation'] = deepcopy(self.states[0]['transport-observation'])
        for field, value in [('revision', 3), ('registration-known', False), ('registered', True),
                             ('api-generation', 2), ('prerequisites-known', False), ('reporting-mode', 2)]:
            changed = deepcopy(baseline)
            changed[field]['data'] = value
            bus = Mock()
            bus.call.side_effect = [self.states[0], baseline, changed]
            admission = CLIENT.Admission(bus, 32768, self.epoch, Mock(), self.guard, self.record.append)
            with self.subTest(field=field), self.assertRaises(ValueError):
                admission.refresh_only()
            self.assertFalse(self.record)
        self.admission.bus = Mock()
        self.admission.bus.call.return_value = self.states[3]
        with self.assertRaises(ValueError):
            self.admission.refresh_only()
        self.admission.bus.call.assert_called_once_with('GetStatus')

    def test_access_must_be_unambiguous(self):
        for access in (0, 49152, 4):
            with self.assertRaises(ValueError):
                CLIENT.Admission(self, access, self.epoch, Mock(), self.guard, self.record.append)

    def test_prerequisite_loss(self):
        for position, group, key, value in ((1, 'transport-observation', 'feature-version', 2), (2, None, 'vops-supported', False),
                (2, None, 'vops-last-indication', False), (2, None, 'api-generation', 2), (2, None, 'reporting-mode', 2),
                (3, 'provisioning', 'sms-over-ip', False), (4, 'configuration-observation', 'report-eimsreginfo-urc', False),
                (4, 'configuration-control', 'registration-recheck-deferred', True), (4, None, 'sms-submit-quiet', 1)):
            status = deepcopy(self.states[position])
            (status[group]['data'] if group else status)[key]['data'] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.admission.verify(status, position)

    def test_positive_query_after_old_voice_withdrawal(self):
        for status in self.states[2:]:
            status['vops-last-indication']['data'] = False
            status['vops-query-indication-revision'] = deepcopy(status['vops-indication-revision'])
        self.assertEqual(self.admission.inspect(), 'volte-vonr-sms')
        self.assertTrue(self.admission.register(self.helper)['registered'])
        self.assertEqual(self.calls.count('Start'), 1)

    def test_voice_observation_requires_valid_order(self):
        for at_query, latest, indication, supported in ((2, 3, False, True), (4, 3, True, True),
                                                       (2, 2, True, False), (2, 2, False, False),
                                                       (True, 1, False, True), (1, 1, 0, True)):
            status = deepcopy(self.states[5])
            status['vops-last-indication']['data'] = indication
            status['vops-indication-revision']['data'] = latest
            status['vops-query-indication-revision'] = dict(type='t', data=at_query)
            status['vops-supported']['data'] = supported
            with self.subTest(at_query=at_query, latest=latest, indication=indication), self.assertRaises(ValueError):
                CLIENT.registered_status(status, self.epoch)

    def test_later_withdrawal_overrides_superseded_one(self):
        self.admission.inspect()
        status = self.states[5]
        status['vops-last-indication']['data'] = False
        status['vops-query-indication-revision'] = deepcopy(status['vops-indication-revision'])
        def withdraw(listener, active=False):
            if active:
                status['vops-indication-revision']['data'] += 1
        self.guard.side_effect = withdraw
        with self.assertRaisesRegex(ValueError, 'vops-last-indication'):
            self.admission.register(self.helper)
        self.assertEqual(self.calls[-1], 'GetStatus')
        self.assertNotIn('registered', self.record)

    def test_failed_inspection_is_not_replayed(self):
        self.states[3]['provisioning']['data']['accepted']['data'] = False
        with self.assertRaises(ValueError):
            self.admission.inspect()
        with self.assertRaises(ValueError):
            self.admission.inspect()
        self.assertNotIn('InspectConfiguration', self.calls)
        self.assertNotIn('Start', self.calls)

    def test_lost_owner_before_helper(self):
        self.admission.inspect()
        self.guard.side_effect = ValueError('MM replaced')
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.helper.assert_not_called()

    def test_changed_owner_after_listener(self):
        self.admission.inspect()
        self.guard.side_effect = [None, None, None, None, ValueError('wrong helper')]
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.assertNotIn('Start', self.calls)
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.helper.assert_called_once()

    def test_stale_start_result_cannot_succeed(self):
        self.admission.inspect()
        self.states[5]['registered']['data'] = False
        with self.assertRaisesRegex(ValueError, 'registered'):
            self.admission.register(self.helper)
        self.assertNotIn('registered', self.record)

    def test_voice_withdrawal_in_start_reply(self):
        self.admission.inspect()
        self.states[5]['vops-supported']['data'] = False
        with self.assertRaisesRegex(ValueError, 'vops-supported'):
            self.admission.register(self.helper)
        self.assertNotIn('registered', self.record)
        self.assertEqual(self.calls.count('Start'), 1)

    def test_voice_withdrawal_on_readback(self):
        self.admission.inspect()
        def withdraw(listener, active=False):
            if active:
                self.states[5]['vops-last-indication']['data'] = False
        self.guard.side_effect = withdraw
        with self.assertRaisesRegex(ValueError, 'vops-last-indication'):
            self.admission.register(self.helper)
        self.assertNotIn('registered', self.record)
        self.assertEqual(self.calls.count('Start'), 1)

    def voice(self, revision, supported, available):
        status = deepcopy(self.states[5])
        status['vops-indication-revision']['data'] = revision
        status['vops-last-indication']['data'] = supported
        status['vops-supported']['data'] = supported
        status['voice-available']['data'] = available
        status['configuration-control']['data']['active-services']['data'] = 5 if available else 4
        return status

    def replay(self, *samples):
        self.admission.inspect()
        self.states[5] = samples[0]
        self.checked = []

        def advance(listener, active=False):
            if active:
                self.assertEqual(listener, self.helper.return_value)
                self.checked.append(active)
                self.states[5] = samples[min(len(self.checked), len(samples) - 1)]

        self.guard.side_effect = advance
        with patch.object(CLIENT.time, 'sleep'):
            try:
                return self.admission.register(self.helper)
            finally:
                self.helper.assert_called_once()
                self.assertEqual(self.calls.count('Start'), 1)
                self.assertEqual([name for name in self.calls if name not in ('Start', 'GetStatus')], list(CLIENT.METHODS))
                self.assertTrue(all(name == 'GetStatus' for name in self.calls[self.calls.index('Start') + 1:]))

    def test_recheck_waits_for_two_fresh_samples(self):
        result = self.replay(self.voice(2, False, False), self.voice(3, True, False), self.voice(3, True, True))
        self.assertTrue(result['registered'])
        self.assertEqual(self.checked, [(100, 1, True)] * 4)
        self.assertEqual(tuple(self.record), CLIENT.Attempt.sequence)

    def test_recheck_loss_during_readback_and_recovery(self):
        result = self.replay(self.states[5], self.voice(2, False, False), self.voice(3, True, True),
                             self.voice(4, False, False), self.voice(5, True, True))
        self.assertTrue(result['registered'])
        self.assertEqual(len(self.checked), 6)

    def test_recheck_never_replays_on_permanent_withdrawal(self):
        with self.assertRaisesRegex(ValueError, 'voice recovery'):
            self.replay(self.voice(2, False, False))
        self.assertGreater(len(self.checked), 1)
        self.assertLessEqual(len(self.checked), 12)
        self.assertEqual(len(self.checked), len(self.calls) - self.calls.index('Start'))
        self.assertEqual(self.record[-1], 'start')
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)

    def test_recheck_does_not_wait_on_unproven_sms_only(self):
        for supported, revision in ((True, 2), (False, 0), (False, 1)):
            with self.subTest(supported=supported):
                self.setUp()
                with self.assertRaises(ValueError):
                    self.replay(self.voice(revision, supported, False))
                self.assertEqual(self.calls[-1], 'Start')
                self.assertNotIn('registered', self.record)

    def test_recheck_stale_negative_does_not_explain_second_loss(self):
        with self.assertRaisesRegex(ValueError, 'unproven voice withdrawal'):
            self.replay(self.voice(2, False, False), self.voice(3, True, True), self.voice(3, True, False),
                        self.voice(3, True, True))
        self.assertEqual(self.record[-1], 'start')

    def test_recheck_cannot_rearm_deadline(self):
        clock = [0.0]
        def advance(audio, field):
            if 'Start' in self.calls:
                clock[0] += 3
        self.admission.idle_audio.side_effect = advance
        with patch.object(CLIENT.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'voice recovery timed out'):
                self.replay(self.voice(2, False, False), self.voice(3, True, True), self.voice(4, False, False),
                            self.voice(5, True, True))
        self.assertEqual(len(self.checked), 3)
        self.assertNotIn('registered', self.record)

    def test_recheck_status_timeout_bounded_by_remaining_time(self):
        bus = CLIENT.Bus(':1.17')
        with patch.object(CLIENT.time, 'monotonic', return_value=10.0), patch.object(CLIENT.subprocess, 'run') as run:
            for name, profile, deadline in (('Start', 'volte-sms', 15), ('Refresh', None, 15), ('GetStatus', None, 10)):
                with self.assertRaises(ValueError):
                    bus.call(name, profile, deadline=deadline)
            run.assert_not_called()
            run.return_value.stdout = json.dumps(dict(type='a{sv}', data=[{}]))
            self.assertEqual(bus.call('GetStatus', deadline=10.25), {})
            self.assertEqual(run.call_args.kwargs['timeout'], 0.25)
            self.assertEqual(run.call_args.args[0][-1], 'GetStatus')

    def test_recheck_rejects_changed_or_uncertain_session(self):
        for group, key, value in ((None, 'generation', 44), (None, 'capabilities', 4), (None, 'sms-available', False),
                                  (None, 'vops-indication-revision', 2), (None, 'vops-query-indication-revision', 2),
                                  ('configuration-control', 'private-interface-generation', 2),
                                  ('configuration-control', 'private-global-confirmed', False),
                                  ('configuration-control', 'private-interface-pending', True),
                                  ('configuration-control', 'command-pending', True),
                                  ('bearer-control', 'epoch', 2), ('bearer-control', 'mode', 4),
                                  ('bearer-control', 'write-pending', True), ('bearer-control', 'queued', 1),
                                  ('bearer-control', 'notification-mode-uncertain', True)):
            with self.subTest(key=key):
                self.setUp()
                changed = self.voice(3, True, True)
                (changed[group]['data'] if group else changed)[key]['data'] = value
                with self.assertRaises(ValueError):
                    self.replay(self.voice(2, False, False), changed)
                self.assertEqual(self.calls[-2:], ['Start', 'GetStatus'])
                self.assertNotIn('registered', self.record)

    def test_recheck_rejects_late_success_without_rearming(self):
        clock = [0.0]
        def idle(audio, field):
            if self.calls[-1] == 'Start':
                clock[0] = 30.0
        self.admission.idle_audio.side_effect = idle
        with patch.object(CLIENT.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'voice recovery'):
                self.replay(self.voice(2, False, False), self.voice(3, True, True))
        self.assertEqual(self.calls[-1], 'Start')
        self.assertNotIn('registered', self.record)

    def test_registered_services_need_current_observations(self):
        for group, key, value in ((None, 'prerequisites-known', False), (None, 'prerequisites-pending', True),
                                  (None, 'sms-submit-quiet', False), ('provisioning', 'sms-over-ip', False),
                                  ('configuration-control', 'speech-stop-pending', True),
                                  ('configuration-control', 'speech-start-inhibited', True)):
            status = deepcopy(self.states[5])
            (status[group]['data'] if group else status)[key]['data'] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                CLIENT.registered_status(status, self.epoch)

    def test_idle_speech_revalidated_on_readback(self):
        self.admission.inspect()
        def revoke(listener, active=False):
            if active:
                self.admission.idle_audio.side_effect = ValueError('speech claim withdrawn')
        self.guard.side_effect = revoke
        with self.assertRaisesRegex(ValueError, 'speech claim withdrawn'):
            self.admission.register(self.helper)
        self.assertNotIn('registered', self.record)
        with self.assertRaises(ValueError):
            self.admission.register(self.helper)
        self.assertEqual(self.calls.count('Start'), 1)

    def test_interface_rebound_on_readback(self):
        self.admission.inspect()
        def replace(listener, active=False):
            if active:
                self.states[5]['configuration-control']['data']['private-interface-generation']['data'] = 2
        self.guard.side_effect = replace
        with self.assertRaisesRegex(ValueError, 'interface changed'):
            self.admission.register(self.helper)

    def test_early_registration_not_prefix_proof(self):
        self.admission.inspect()
        self.states[5]['configuration-control']['data']['private-global-confirmed']['data'] = False
        self.assertFalse(self.admission.register(self.helper)['prefix_confirmed'])

    def test_durable_one_attempt_per_boot(self):
        with tempfile.TemporaryDirectory(dir='/run') as scratch:
            path = Path(scratch)
            record = CLIENT.Attempt(path, 'fixture', {})
            with self.assertRaises(ValueError):
                record('start')
            record('InspectTransport')
            with self.assertRaises(FileExistsError):
                CLIENT.Attempt(path, 'fixture', {})
            record.path.rename(path / 'old')
            record.path.mkdir(mode=0o700)
            with self.assertRaises(ValueError):
                record('Refresh')

    def test_pinned_pair(self):
        self.assertEqual(hashlib.sha256((STAGE / 'pecm30-ims-speech-check.py').read_bytes()).hexdigest(), CLIENT.READER)
        self.assertEqual(hashlib.sha256((STAGE / 'delta-v1/delta.json').read_bytes()).hexdigest(), CLIENT.DELTA)
        self.assertIn(CLIENT.DELTA[:8], CLIENT.STAGE.name)

    def test_no_arbitrary_bus_calls(self):
        with self.assertRaises(ValueError):
            CLIENT.Bus(CLIENT.MANAGER)
        bus = CLIENT.Bus(':1.17')
        with patch.object(CLIENT.subprocess, 'run') as execute:
            for method, profile in (('Stop', None), ('Start', 'sms'), ('Start', None), ('Refresh', 'volte-sms')):
                with self.assertRaises(ValueError):
                    bus.call(method, profile)
            execute.assert_not_called()


class ColdBinding(unittest.TestCase):
    def setUp(self):
        self.manager = (7001, 7002)
        self.helper = dict(check_manager=Mock(), nv_read_only=Mock(), driver_absent=Mock(), HANDLE=Path('/run/absent'))
        self.reader = dict(STAGE=CLIENT.STAGE, DELTA=CLIENT.DELTA)
        self.reader['check'] = Mock(return_value=dict(original_nv_verified=5, registration_attempted=False,
                                                     ims_registered=False, access=16384))
        manifest = json.loads((STAGE / 'delta-v1/delta.json').read_bytes())
        self.reader['published'] = Mock(return_value=(None, None, manifest))
        self.reader['pinned'] = Mock(return_value=self.helper)
        self.reader['snapshot'] = Mock(return_value=({'loader': 1234}, self.manager, (41, 42), ':1.52',
                                                    (':1.34', 199), 16384, (1, 1, 1), ('initial',)))
        self.reader.update(identity=Mock(), process=lambda name: self.manager if name == 'ModemManager' else (41, 42),
                           owner=Mock(return_value=(':1.52', self.manager[0])), providers=Mock(return_value={'loader': 1234}),
                           ereg=Mock(), check_channel=Mock(return_value=('initial',)), network=Mock(return_value=(':1.34', 199)),
                           BUS=('busctl', '--system', '--auto-start=no'), command=Mock(side_effect=self.command))
        self.properties = dict(Bearers=[], Calls=[], RegistrationState=1, AccessTechnologies=16384)

    def command(self, *args):
        self.assertEqual(args[3:6], ('get-property', ':1.52', CLIENT.MODEM))
        return json.dumps(dict(data=self.properties[args[-1]]))

    def window(self):
        return CLIENT.ColdSession(self.reader, 'normal', 'masked')

    def test_fresh_identity_and_helper_pair(self):
        window = self.window()
        window.guard(None)
        self.helper['nv_read_only'].assert_called_once()
        self.helper['driver_absent'].assert_called_once()
        self.assertEqual(window.argv[3:7], ['--serve-speech-handoff-prefix-once', 'normal', '7001', '7002'])
        self.assertEqual(window.argv[-1], hashlib.sha256((STAGE / 'delta-v1/candidate/plugin').read_bytes()).hexdigest())
        self.assertIn(window.argv[3], (STAGE / 'delta-v1/isolated/pecm30-ims-private.py').read_text())

    def test_mismatched_cold_installation(self):
        self.reader['DELTA'] = 'old'
        with self.assertRaises(ValueError):
            self.window()
        self.reader['check'].assert_not_called()

    def test_wrong_profile_fails_before_creating_attempt(self):
        with patch.object(CLIENT, 'Attempt') as attempt, self.assertRaises(ValueError):
            self.window().run('volte-vonr-sms')
        attempt.assert_not_called()

    def test_data_or_call_in_progress(self):
        for key, value in (('Bearers', ['/busy']), ('Calls', ['/busy']), ('RegistrationState', 5),
                           ('AccessTechnologies', 32768)):
            with self.subTest(key=key), patch.dict(self.properties, {key: value}), self.assertRaises(ValueError):
                self.window().guard(None)

    def test_replaced_mm_or_network_or_speech(self):
        for key in ('owner', 'network', 'check_channel', 'providers'):
            with self.subTest(key=key), patch.dict(self.reader, {key: Mock(return_value=None)}), self.assertRaises(ValueError):
                self.window().guard(None)

    def test_recheck_publication_before_launch(self):
        session = self.window()
        self.reader['published'].side_effect = ValueError('changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            session.start_helper()
        self.assertTrue(all(call.args[0] == 'busctl' for call in self.reader['command'].call_args_list))


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
