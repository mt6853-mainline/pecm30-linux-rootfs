#!/usr/bin/env python3
"""Exercise source ownership, every ordered-recovery failure and the actual deployed C state machine."""

from contextlib import nullcontext
import copy
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


SOURCE = load('source_clock_once_test', 'scripts/pecm30-source-clock-once.py')
BUILD = load('source_clock_package_test', 'scripts/build-pecm30-source-clock-once.py')
EXTRACT = load('source_clock_actual_extract', 'scripts/test-pecm30-md-ccif-irq.py')
OBSERVER = load('actual_source_success_observer', 'scripts/pecm30-source-clock-state.py')
MODES = load('source_clock_modes_test', 'scripts/pecm30-source-clock-modes-once.py')


def predecessor():
    path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-passive-full-MUX-v1.tar.gz'
    with tarfile.open(path) as archive:
        name = 'var/lib/pecm30-creg-state-20261210/passive-full-MUX-v1-' + SOURCE.BOOT_ID + '/after.json'
        return json.load(archive.extractfile(name))


class Hardware:
    def __init__(self, kind='get-timeout'):
        self.original = predecessor()
        self.baseline = dict(self.original['invariants']['persistent_owner'])
        self.baseline.pop('instance')
        self.current = {**self.baseline, 'refcnt': '3', 'source_requests_on': '1'}
        self.kind = kind
        self.current.update(source_requests_off='1' if kind in ('complete', 'put-timeout', 'late-put-timeout') else '0')
        self.request = kind not in ('complete', 'late-put-timeout', 'get-no-effect')
        if kind != 'complete':
            self.current.update(stage='7', last_error='-110', source_error='-110', fault_events='1',
                                source_pending='Y', source_awake='Y',
                                source_users='1' if kind in ('put-timeout', 'late-put-timeout') else '0')
        self.modules = dict.fromkeys(('pecm30_md_loader', 'pecm30_md_source_probe', 'scp_pwr2', 'pecm30_scp_logger',
                                      'pecm30_scp_sensor_event', 'n_gsm'), True)
        self.modules['pecm30_scp_stop'] = False
        self.cold = self.reset = self.masked = self.MM_stopped = self.mux_stopped = self.new_generation = False
        self.temporary = False
        self.radio = SimpleNamespace(identity=lambda: SOURCE.BOOT_ID)
        self.releases = self.runtime_starts = self.retirements = self.progress_samples = 0
        self.history = []

    def owner(self):
        return dict(self.current)

    def probe(self):
        return {'execute': 'Y', 'inspected': 'Y', 'attempted': 'Y', 'generation': '2', 'held_get': '1',
                'source_before': '64', 'source_held': '81' if self.kind != 'get-timeout' else '65',
                'source_after': '64', 'held_final': '0' if self.kind == 'complete' else '1',
                'operation_error': '0' if self.kind == 'complete' else '-110',
                'completed': 'Y' if self.kind == 'complete' else 'N'}

    def status(self):
        return {**self.current, 'source_status': str(64 | int(self.request))}

    def registers(self):
        return {'0x1000616c': 0 if self.cold else 1, '0x10006300': 0 if self.cold else 5,
                '0x10006398': 3 if self.cold else 0, '0x10001228': 0x80 if self.cold else 0,
                '0x10001b90': 0x101004 if self.cold else 0, '0x10006430': 64 | int(self.request),
                '0x10730000': 0 if self.reset else 1, '0x10730004': 0 if self.reset else 1,
                '0x10740000': 0 if self.reset else 1, '0x10740004': 0 if self.reset else 1}

    def command(self, arguments, timeout=30):
        self.history.append(tuple(arguments))
        if arguments[:2] == ['systemctl', 'mask']:
            self.masked = True
        elif arguments[:2] == ['systemctl', 'stop']:
            self.mux_stopped = True
        elif arguments[:2] == ['systemctl', 'unmask']:
            self.masked = False
        elif arguments[:2] == ['systemctl', 'start']:
            assert self.new_generation and not self.masked
        elif arguments[0] == 'rmmod':
            name = arguments[1]
            assert self.modules[name]
            if name == 'pecm30_md_source_probe':
                assert self.kind == 'complete' or self.cold and self.reset
                self.current['refcnt'] = str(int(self.current['refcnt']) - 1)
            elif name == 'pecm30_md_loader':
                self.current['refcnt'] = str(int(self.current['refcnt']) - 1)
                self.current['client_ready'] = 'N'
            elif name == 'scp_pwr2':
                assert self.cold and self.reset
            self.modules[name] = False
        elif arguments[0] == 'insmod':
            if 'power_off_only=1' in arguments:
                assert self.MM_stopped and self.mux_stopped and not self.modules['pecm30_md_loader']
                self.cold = True
                self.modules['pecm30_md_loader'] = True
                self.current['refcnt'] = str(int(self.current['refcnt']) + 1)
            elif arguments[1].endswith('pecm30-scp-stop.ko'):
                assert self.cold
                self.reset = self.modules['pecm30_scp_stop'] = True
            elif arguments[1].endswith('n_gsm.ko'):
                assert self.new_generation
                self.modules['n_gsm'] = True
            else:
                raise AssertionError(arguments)
        else:
            raise AssertionError(arguments)
        return ''

    def stop_MM(self, original):
        assert self.masked and original == self.original
        self.MM_stopped = True

    def quiescent(self):
        assert self.MM_stopped and self.mux_stopped

    def absent(self, *names):
        assert not any(self.modules.get(name, False) for name in names)

    def read(self, path):
        text = str(path)
        if text == '/sys/module/pecm30_md_loader/refcnt':
            return '0'
        if 'pecm30_scp_stop/parameters/' in text:
            return 'Y' if self.reset else 'N'
        if text.endswith('/resource_generation'):
            return '3' if self.new_generation else '2'
        if text.endswith('/ccism_hs2_seen'):
            return 'Y' if self.new_generation else 'N'
        raise AssertionError(path)

    def snapshot(self):
        return {'owner': self.owner(), 'registers': self.registers()}

    def write(self, path, value):
        assert path == SOURCE.OWNER / 'parameters/release_generation' and value == 2
        assert self.cold and self.reset and not any(self.modules.values())
        assert self.current['refcnt'] == '1'
        self.releases += 1
        if self.request:
            self.current['source_requests_off'] = '1'
            self.current['source_error'] = '0'
            self.request = False
        self.current.update(released_generation='2', stage='0', last_error='0', clock_enables='0',
                            rail_enables='0', source_touched='0', pinned='N', client_ready='N',
                            source_awake='N', source_pending='N', source_users='0', refcnt='0')

    def runtime(self, evidence):
        assert self.cold and self.reset and not self.request and self.releases == 1
        self.runtime_starts += 1
        self.current = {**self.baseline, 'generation': '3', 'released_generation': '2', 'fault_events': '1'}
        for name in ('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
            self.modules[name] = True
        self.new_generation = True

    def retire_marker(self):
        assert self.new_generation
        self.retirements += 1

    def online(self, original, loaded=None):
        if loaded is not None:
            SOURCE.verify_new_generation(self.owner(), loaded)
        return {'owner': self.owner(), 'state': 'model-only-not-device-evidence'}

    def progress(self):
        self.progress_samples += 1
        return dict.fromkeys(('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events'), self.progress_samples)


class RecoveryTests(unittest.TestCase):
    def run_recovery(self, device, directory, fail=None):
        steps = []

        def step(name, action):
            steps.append(name)
            if name == fail:
                raise OSError('injected ' + name)
            return action()

        loaded = device.owner()
        with patch.object(SOURCE, 'EVIDENCE', Path(directory)):
            result = SOURCE.recover(device, device.original, loaded, step)
        return result, steps

    def test_default_and_every_wrong_boot_action_are_hardware_free(self):
        with patch('sys.argv', ['source']), patch.object(SOURCE, 'hardware') as hardware, patch('builtins.print'):
            SOURCE.main()
            hardware.assert_not_called()
        for flag in ('--execute', '--preflight-only', '--recover-only', '--verify-released'):
            with self.subTest(flag=flag), patch('sys.argv', ['source', flag]), patch.object(SOURCE, 'hardware') as hardware:
                with self.assertRaises(SystemExit):
                    SOURCE.main()
                hardware.assert_not_called()

    def test_request_and_ACK_success_is_a_balanced_probe_without_cold_recovery(self):
        device = Hardware('complete')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(SOURCE, 'EVIDENCE', Path(directory)):
            result = SOURCE.finish(device, device.original)
            self.assertEqual(result['state'], 'real-source-REQ-ACK-release-and-original-native-owners-verified')
            self.assertEqual(result['completed'], ['drop-successful-balanced-probe'])
            self.assertEqual(device.releases, 0)
            self.assertTrue((Path(directory) / 'fresh-native-progress.json').is_file())

    def test_owned_get_timeouts_keep_REQ_until_cold_reset_and_return_same_owner_generation3(self):
        for kind in ('get-timeout', 'get-no-effect', 'late-put-timeout'):
            device = Hardware(kind)
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                result, steps = self.run_recovery(device, directory)
            self.assertEqual((device.releases, device.runtime_starts, device.retirements), (1, 1, 1))
            self.assertEqual(result['owner']['fault_events'], '1')
            self.assertLess(steps.index('detach-MD'), steps.index('power-off-MD'))
            self.assertLess(steps.index('assert-dual-SCP-reset'), steps.index('unmap-stopped-SCP'))
            self.assertLess(steps.index('unmap-stopped-SCP'), steps.index('drop-cold-probe-without-source-call'))
            self.assertLess(steps.index('drop-cold-probe-without-source-call'), steps.index('release-generation-2-and-drain-owned-source'))

    def test_put_timeout_with_REQ_asserted_is_not_released_or_retried(self):
        device = Hardware('put-timeout')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            with self.assertRaisesRegex(ValueError, 'another off'):
                self.run_recovery(device, directory)
        self.assertTrue(device.cold and device.reset and device.request)
        self.assertEqual((device.releases, device.runtime_starts), (0, 0))
        self.assertEqual(device.owner()['source_requests_off'], '1')

    def test_each_recovery_action_failure_stops_without_replay_or_later_start(self):
        device = Hardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result, steps = self.run_recovery(device, directory)
        for failure in steps:
            device = Hardware()
            with self.subTest(action=failure), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                with self.assertRaises(OSError):
                    self.run_recovery(device, directory, failure)
            self.assertLessEqual(device.releases, 1)
            self.assertLessEqual(device.runtime_starts, 1)
            self.assertFalse(any('pecm30_md_resource_owner' in argument for arguments in device.history for argument in arguments))

    def test_foreign_extra_request_reference_generation_or_unknown_fault_is_not_taken_over(self):
        for name, value in (('source_requests_on', '2'), ('refcnt', '4'), ('generation', '3'),
                            ('released_generation', '0'), ('source_error', '-5'), ('fault_events', '2')):
            device = Hardware()
            device.current[name] = value
            with self.subTest(field=name), self.assertRaises(ValueError):
                SOURCE.verify_probe(device.probe(), device.owner(), device.baseline)

    def test_each_physical_cold_gate_is_independent_of_the_owned_source_request(self):
        device = Hardware()
        device.cold = True
        registers = device.registers()
        SOURCE.verify_MD_off(registers)
        with self.assertRaises(ValueError):
            SOURCE.verify_source_idle(registers)
        for address, wrong in (('0x1000616c', 1), ('0x10006300', 1), ('0x10006300', 4),
                               ('0x10006398', 0), ('0x10001228', 0), ('0x10001b90', 0)):
            with self.subTest(address=address, value=wrong), self.assertRaises(ValueError):
                SOURCE.verify_MD_off({**registers, address: wrong})
        for address in ('0x10730000', '0x10730004', '0x10740000', '0x10740004'):
            reset = dict.fromkeys(registers, 0)
            reset[address] = 1
            with self.subTest(address=address), self.assertRaises(ValueError):
                SOURCE.verify_SCP_reset(reset)

    def test_frozen_runtime_delta_only_changes_release_verifier_and_actual_generation(self):
        original = BUILD.ORIGINAL.read_text()
        candidate = BUILD.runtime_text(original)
        self.assertEqual(SOURCE.RUNTIME_HASH, SOURCE.hashlib.sha256(candidate.encode()).hexdigest())
        self.assertIn('--verify-released', candidate)
        self.assertIn('resource_generation")" = 3', candidate)
        self.assertEqual(candidate[candidate.index('if [ "$cold_scp" = --cold-scp ]; then\n', candidate.index('--verify-released')):],
                         original[original.index('if [ "$cold_scp" = --cold-scp ]; then\n', original.index('owner_parameters=')):].replace(
                             'resource_generation")" = 2', 'resource_generation")" = 3'))
        subprocess.run(['sh', '-n'], input=candidate, text=True, check=True)

    def test_terminal_watchdog_does_not_replay_an_already_saved_result(self):
        device = SimpleNamespace(lock=lambda: nullcontext())
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(SOURCE, 'EVIDENCE', Path(directory)), \
                patch.object(SOURCE, 'hardware', return_value=device), patch.object(SOURCE, 'validate_assets'):
            (Path(directory) / 'result.json').write_text('{"state":"failed-no-retry"}')
            self.assertEqual(SOURCE.run(recovery_only=True)['state'], 'source-controller-already-terminal-no-replay')

    def test_mode_default_and_wrong_boot_do_not_load_the_live_observer(self):
        with patch('sys.argv', ['modes']), patch('builtins.print') as output:
            MODES.main()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])
        with patch('sys.argv', ['modes', '--execute']):
            with self.assertRaises(SystemExit):
                MODES.main()

    def test_mode_guard_keeps_actual_processes_PM_and_source_state(self):
        device, reader, acceptance = MagicMock(), MagicMock(), MagicMock()
        device.command.side_effect = ['68345', '1', '21362', '0']
        device.read.side_effect = ['17', '17', '14', '0', '0', '0']
        original_guard = acceptance.guard
        MODES.configure(device, reader, acceptance)
        acceptance.guard()
        reader.guard.assert_called_once_with()
        original_guard.assert_called_once_with()

    def test_mode_callback_and_all_modem_arguments_use_new_once_context_not_modem_zero(self):
        device, reader, acceptance = MagicMock(), MagicMock(), MagicMock()
        original = acceptance.command
        MODES.configure(device, reader, acceptance)
        acceptance.command(['mmcli', '-m', '0', '-J'])
        original.assert_called_with(['mmcli', '-m', '/org/freedesktop/ModemManager1/Modem/7', '-J'])
        old_timer = 'pecm30-voltage-modes-restore-' + MODES.BOOT_ID[:8]
        acceptance.command(['systemd-run', '--unit=' + old_timer,
                            str(MODES.SOURCE / 'pecm30-md-voltage-modes-once.py'), '--restore'])
        self.assertIn('--unit=' + MODES.TIMER, original.call_args.args[0])
        self.assertIn(str(ROOT / 'scripts/pecm30-source-clock-modes-once.py'), original.call_args.args[0])
        with self.assertRaises(ValueError):
            acceptance.command(['mmcli', '-m', '1', '-J'])

    def test_actual_deployed_voltage_owner_source_fault_cold_release_and_next_generation(self):
        module = ROOT / 'out/pecm30-md-voltage-sync-20261210/module'
        with tempfile.TemporaryDirectory(prefix='source-recovery-C-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            for source, destination in (('mt6853-md-power.h', 'md-power.inc'), ('mt6853-md-resources.h', 'md-resources.inc'),
                                        ('pecm30-md-resource-api.h', 'owner-api.inc'), ('pecm30-md-source-core.h', 'source-core.inc'),
                                        ('pecm30-md-owner-core.h', 'owner-core.inc')):
                (directory / destination).write_text(re.sub(r'^#include .*\n', '', (module / source).read_text(), flags=re.M))
            fixture = (ROOT / 'scripts/tests/pecm30-md-resource-owner.c').read_text()
            setter = EXTRACT.actual_function(fixture, 'regulator_set_voltage')
            fixture = fixture.replace(setter, (ROOT / 'scripts/tests/pecm30-md-voltage-stubs.inc').read_text())
            fixture = fixture.replace('#include "owner-api.inc"',
                                      '#include "pecm30-md-source-stubs.h"\n#include "owner-api.inc"\n#include "source-core.inc"')
            fixture = fixture.replace('int main(void)', 'int prior_owner_main(void)')
            (directory / 'owner-base.inc').write_text(fixture)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts/tests'),
                            str(ROOT / 'scripts/tests/pecm30-md-source-recovery.c'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


class ActualSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-source-clock-v1.tar.gz'
        if SOURCE.digest(path) != '2c8777db60097142d27615c6028926f4cfd33eb3d8d11428ffdfcf529c36cfde':
            raise ValueError('private actual source-clock archive changed')
        cls.archive = tarfile.open(path, 'r:gz')
        cls.addClassCleanup(cls.archive.close)
        cls.prefix = 'var/lib/pecm30-creg-state-20261210/source-request-v1/request-' + SOURCE.BOOT_ID + '/'
        modes = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-source-clock-LTE-v1.tar.gz'
        if SOURCE.digest(modes) != '1024f2f9bda1efee02e4247325b9cd61e738c960dd0493fd3439c054342ae3ae':
            raise ValueError('private actual post-source LTE archive changed')
        cls.mode_archive = tarfile.open(modes, 'r:gz')
        cls.addClassCleanup(cls.mode_archive.close)
        cls.mode_prefix = 'var/lib/pecm30-creg-state-20261210/LTE-NR-source-clock-v1-' + SOURCE.BOOT_ID + '/'

    def read(self, name):
        return self.archive.extractfile(self.prefix + name).read().decode()

    def document(self, name):
        return json.loads(self.read(name))

    def mode_document(self, name):
        return json.load(self.mode_archive.extractfile(self.mode_prefix + name))

    def test_real_hardware_REQ_ACK_and_release_not_just_readonly_placeholders(self):
        result = OBSERVER.classify(SOURCE, self.read)
        self.assertTrue(result['hardware_SMC_sent'])
        self.assertEqual((result['SPM_before'], result['SPM_held'], result['SPM_after']), (0x40, 0x51, 0x40))
        self.assertEqual((result['source_requests_on'], result['source_requests_off']), (1, 1))
        self.assertFalse(result['fault_recovery_executed'])
        self.assertFalse(result['lowest_power_or_battery_drain_verified'])

    def test_actual_owner_reference_roundtrip_and_original_MM_PM_epochs(self):
        before, loaded, after = self.document('before.json'), self.document('probe-result.json'), self.document('after.json')
        self.assertEqual((before['invariants']['persistent_owner']['refcnt'], loaded['owner']['refcnt'],
                          after['invariants']['persistent_owner']['refcnt']), ('2', '3', '2'))
        self.assertEqual(after['invariants']['owners'], before['invariants']['owners'])
        self.assertEqual((after['stats']['success'], after['stats']['fail'], after['parameters']['svc_pm_noirq_count']), ('17', '0', '14'))
        self.assertEqual(after['invariants']['persistent_owner']['generation'], '2')
        self.assertEqual(after['invariants']['persistent_owner']['fault_events'], '0')

    def test_actual_negative_raw_SMC_values_are_not_misclassified_as_hardware_failure(self):
        source = self.document('probe-result.json')['source']
        for name in ('source_raw_on', 'source_raw_off', 'source_raw_ack'):
            self.assertEqual(int(source[name]) - (1 << 64), -16)
        self.assertEqual(source['source_raw_settle'], '3')
        self.assertEqual(self.document('probe-result.json')['probe']['operation_error'], '0')

    def test_actual_native_traffic_occurs_after_release_with_no_injected_AT(self):
        result = OBSERVER.classify(SOURCE, self.read)
        self.assertEqual((result['native_TX_after_release_delta'], result['native_RX_after_release_delta']), (434, 279))
        self.assertFalse(result['new_sleep_requested'])

    def test_changed_real_records_cannot_be_reinterpreted_or_accepted(self):
        probe = self.document('probe-result.json')
        probe['probe']['completed'] = 'N'
        with self.assertRaisesRegex(ValueError, 'record changed'):
            OBSERVER.classify(SOURCE, lambda name: json.dumps(probe) if name == 'probe-result.json' else self.read(name))

    def test_current_observer_default_and_wrong_boot_never_load_hardware(self):
        with patch('sys.argv', ['state']), patch.object(OBSERVER, 'hardware') as hardware, patch('builtins.print'):
            OBSERVER.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['state', '--execute']), patch.object(OBSERVER, 'hardware') as hardware:
            with self.assertRaises(SystemExit):
                OBSERVER.main()
            hardware.assert_not_called()

    def test_actual_deployed_controller_and_runtime_are_the_reviewed_sources(self):
        prefix = 'var/lib/pecm30-creg-state-20261210/source-request-v1/'
        for name, expected in (('pecm30-source-clock-once.py', OBSERVER.CONTROLLER_HASH),
                               ('pecm30-md-generation3-start', SOURCE.RUNTIME_HASH)):
            content = self.archive.extractfile(prefix + name).read()
            self.assertEqual(SOURCE.hashlib.sha256(content).hexdigest(), expected)
        self.assertEqual(SOURCE.digest(ROOT / 'scripts/pecm30-source-clock-once.py'), OBSERVER.CONTROLLER_HASH)

    def test_actual_LTE_and_automatic_NR_after_source_roundtrip_not_just_preferred_mode(self):
        for name, technology, allowed in (('lte-modem.json', 'lte', '4g'),
                                           ('restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
            modem = self.mode_document(name)
            self.assertEqual(modem['dbus-path'], '/org/freedesktop/ModemManager1/Modem/7')
            self.assertEqual(modem['generic']['current-modes'], 'allowed: ' + allowed + '; preferred: none')
            self.assertIn(technology, modem['generic']['access-technologies'])
            self.assertEqual(modem['generic']['state'], 'registered')
            self.assertEqual(modem['generic']['bearers'], [])
            self.assertEqual(modem['3gpp']['registration-state'], 'home')
            self.assertEqual(modem['3gpp']['packet-service-state'], 'attached')
            self.assertEqual(modem['generic']['signal-quality']['recent'], 'yes')
            self.assertGreater(int(modem['generic']['signal-quality']['value']), 0)
        result = self.mode_document('result.json')
        self.assertTrue(result['LTE_MM_mode_and_registration_verified'])
        self.assertFalse(result['data_enabled'])
        self.mode_archive.getmember(self.mode_prefix + 'original-allowed-modes-restored')

    def test_actual_post_LTE_owner_PM_source_history_and_terminal_cleanup(self):
        context = self.mode_document('source-clock-context.json')
        self.assertFalse(context['automatic_boot_retested'])
        self.assertFalse(context['new_source_request'])
        self.assertEqual((context['source_requests_on'], context['source_requests_off']), (1, 1))
        before, after = self.document('after.json'), self.mode_document('source-health-after.json')
        self.assertEqual(before['invariants'], after['invariants'])
        self.assertEqual(before['source'], after['source'])
        self.assertEqual(before['stats'], after['stats'])
        for name, state in self.mode_document('units-terminal.json').items():
            if name.endswith('.target'):
                self.assertEqual(state['LoadState'], 'masked')
            else:
                self.assertEqual(state['ActiveState'], 'inactive')
                self.assertEqual(state.get('MainPID', '0'), '0')


if __name__ == '__main__':
    unittest.main()
