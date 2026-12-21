#!/usr/bin/env python3
"""Check generation5 cold ordering, every mutation failure, exact serial booting and fresh boot acceptance."""

from contextlib import nullcontext
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


COLD = load('cold_source_device_test', ROOT / 'scripts/pecm30-source-cold-handoff.py')
HOST = load('cold_source_host_test', ROOT / 'scripts/pecm30-source-coldboot-host.py')
FIXTURE = load('cold_source_release_fixture', ROOT / 'scripts/test-pecm30-managed-source.py')
CONTRACT = load('cold_source_actual_release_contract', ROOT / 'out/pecm30-managed-source-generation5-v1-20261210/pecm30-managed-source-once.py')


class Device(FIXTURE.Hardware):
    def __init__(self):
        super().__init__()
        self.baseline.update(generation='5', released_generation='4')
        self.current = {**self.current, 'generation': '5', 'released_generation': '4', 'source_requests_on': '7', 'source_requests_off': '7'}

    def command(self, arguments, timeout=30):
        if arguments[:2] == ['insmod', str(COLD.HANDOFF)]:
            assert self.cold and self.reset and self.current['refcnt'] == '0'
            self.history.append(tuple(arguments))
            return ''
        return super().command(arguments, timeout)


def ready_record():
    boot = '11111111-2222-4333-8444-555555555555'
    return {'boot_id': boot, 'manifest_sha256': HOST.MANIFEST_HASH, 'kernel_release': HOST.RELEASE,
            'services': {name: {'ActiveState': 'active', 'NRestarts': '0', 'ExecMainStatus': '0',
                                'MainPID': '0' if name in ('pecm30-radio-start', 'pecm30-radio-ready') else '1234'}
                         for name in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux')},
            'kernel': {'boot_id': boot, 'state': 'kernel-and-native-module-ready-not-registered',
                       'kernel': {'state': 'HS2-and-AT-verified-not-registered'}},
            'registered': {'boot_id': boot, 'state': 'automatic-boot-registered-no-data'},
            'brom': {'snapshot_valid': True, 'brom_ready': True},
            'source': {'owner': {'generation': '1', 'released_generation': '0', 'source_requests_on': '7043',
                                 'source_requests_off': '7043', 'fault_events': '0', 'source_error': '0', 'source_pending': 'N',
                                 'source_users': '0', 'source_awake': 'N', 'refcnt': '2', 'clock_enables': '4095', 'rail_enables': '3'},
                       'MD': {'md_src_lock_en': '1'}, 'SPM_source': 0x40},
            'modem': {'generic': {'state': 'registered', 'bearers': [], 'signal-quality': {'recent': 'yes', 'value': '80'},
                                  'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none', 'access-technologies': ['5gnr']},
                      '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}},
            'stats': {'success': '0', 'fail': '0'}, 'PM': {'svc_pm_attempts': '0', 'svc_pm_noirq_count': '0',
                                                        'ccism_scp_supported': 'N'},
            'routes': [{'dev': 'wlan0'}], 'CPUs': '0-7', 'RTC': '', 'pm_test': '[none] devices core'}


class DeviceTests(unittest.TestCase):
    def exercise(self, directory, fail=None):
        device, commit = Device(), MagicMock()
        parameters = directory / 'parameters'
        parameters.mkdir()
        for name, value in {'scp_stopped': 'Y', 'marked': 'Y', 'pdn1_before': '0', 'pdn1_after': '8192'}.items():
            (parameters / name).write_text(value)
        transaction = SimpleNamespace(power_lock=lambda radio: nullcontext())
        actual_stop = CONTRACT.stop_release

        def stop(source, hardware, step, phase, allow_fault=False):
            def injected(name, action):
                if name == fail:
                    raise ValueError('injected cold action failure')
                return step(name, action)

            actual_stop(source, hardware, injected, phase, allow_fault)

        def redirected(path):
            return parameters if str(path) == '/sys/module/pecm30_fastboot_handoff/parameters' else Path(path)

        with patch.object(COLD, 'EVIDENCE', directory / 'attempt'), patch.object(CONTRACT, 'EVIDENCE', directory / 'attempt'), \
                patch.object(COLD, 'hardware', return_value=(transaction, FIXTURE.SOURCE, MagicMock(), CONTRACT, commit, device)), \
                patch.object(COLD, 'preflight', return_value=({'model_only': True}, 0)), \
                patch.object(COLD, 'verify_host'), patch.object(COLD, 'Path', side_effect=redirected), \
                patch.object(CONTRACT, 'stop_release', side_effect=stop):
            if fail:
                with self.assertRaisesRegex(ValueError, 'injected'):
                    COLD.run(execute=True, nonce='model-only')
                result = json.loads((COLD.EVIDENCE / 'result.json').read_text())
            else:
                result = COLD.run(execute=True, nonce='model-only')
        return device, commit, result

    def test_default_wrong_boot_or_missing_watcher_are_hardware_free(self):
        with patch('sys.argv', ['cold']), patch.object(COLD, 'hardware') as hardware, patch('builtins.print'):
            COLD.main()
            hardware.assert_not_called()
        for arguments in (['--execute'], ['--preflight-only'], ['--execute', '--expect-boot-id', COLD.BOOT_ID]):
            with self.subTest(arguments=arguments), patch('sys.argv', ['cold', *arguments]), patch.object(COLD, 'hardware') as hardware:
                with self.assertRaises(SystemExit):
                    COLD.main()
                hardware.assert_not_called()

    def test_actual_frozen_release_contract_proves_cold_reset_and_refzero_before_RTC_and_commit(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            device, commit, result = self.exercise(Path(directory))
        self.assertEqual(device.current['generation'], '5')
        self.assertEqual(device.current['released_generation'], '5')
        self.assertEqual([device.current[name] for name in ('refcnt', 'clock_enables', 'rail_enables')], ['0', '0', '0'])
        self.assertEqual((device.releases, device.runtime_starts), (1, 0))
        self.assertEqual((device.current['source_requests_on'], device.current['source_requests_off']), ('7', '7'))
        self.assertLess(result['completed'].index('handoff-stop-control-with-native-restore'), result['completed'].index('handoff-detach-MD'))
        self.assertLess(result['completed'].index('handoff-assert-dual-SCP-reset'), result['completed'].index('handoff-release-owner-generation-5'))
        self.assertEqual(result['completed'][-1], 'prepare-RTC-fastboot-marker')
        commit.commit_reset.assert_called_once()

    def test_every_release_action_failure_prevents_reset_and_never_replays_off(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            device, commit, result = self.exercise(Path(directory))
        for failure in result['completed'][:-1]:
            with self.subTest(action=failure), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                device, commit, result = self.exercise(Path(directory), failure)
                commit.commit_reset.assert_not_called()
                self.assertEqual(result['state'], 'failed-no-reset-or-source-retry')
                self.assertLessEqual(device.releases, 1)
                self.assertFalse(any(str(COLD.HANDOFF) in command for command in device.history))

    def test_watcher_receipt_is_nonce_boot_image_and_device_monotonic_bound(self):
        import uuid
        nonce = str(uuid.uuid4())
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(COLD, 'TOOLS', Path(directory)), \
                patch.object(COLD.time, 'monotonic_ns', return_value=100_000_000_000):
            record = {'nonce': nonce, 'boot_id': COLD.BOOT_ID, 'serial': HOST.SERIAL, 'image_sha256': HOST.IMAGE_HASH,
                      'device_monotonic_ns': 99_000_000_000}
            path = COLD.TOOLS / 'host-ready.json'
            radio = SimpleNamespace(SERIAL=HOST.SERIAL, protected=MagicMock())
            path.write_text(json.dumps(record))
            COLD.verify_host(nonce, radio)
            for name, value in (('nonce', str(uuid.uuid4())), ('boot_id', 'wrong'), ('serial', 'wrong'),
                                 ('image_sha256', 'wrong'), ('device_monotonic_ns', 0)):
                path.write_text(json.dumps({**record, name: value}))
                with self.subTest(field=name), self.assertRaises(ValueError):
                    COLD.verify_host(nonce, radio)

    def test_preflight_uses_the_held_power_lock_instead_of_recursive_observer_locking(self):
        source = (ROOT / 'scripts/pecm30-source-cold-handoff.py').read_text()
        start, end = source.index('def preflight('), source.index('def run(')
        self.assertNotIn('transaction.observe(', source[start:end])
        self.assertIn('transaction.require_continuity(before, installed_before)', source[start:end])


class HostTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_access_USB_or_SSH(self):
        with patch('sys.argv', ['host']), patch.object(HOST, 'run') as run, patch('builtins.print'):
            HOST.main()
            run.assert_not_called()
        with patch('sys.argv', ['host', '--execute']), patch.object(HOST, 'run') as run:
            with self.assertRaises(SystemExit):
                HOST.main()
            run.assert_not_called()

    def test_USB_identity_uses_serial_not_VID_PID_or_another_adb(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            root = Path(directory)
            for name, serial in (('target', HOST.SERIAL), ('another', 'unrelated-adb')):
                (root / name).mkdir()
                (root / name / 'serial').write_text(serial)
            self.assertEqual(HOST.usb_guard(root), str(root / 'target'))
            (root / 'target/serial').write_text('unrelated-adb')
            with self.assertRaises(ValueError):
                HOST.usb_guard(root)
        for output in ('serialno: unrelated\n', 'other fastboot\n', 'serialno: '+HOST.SERIAL+'\nserialno: '+HOST.SERIAL+'\n'):
            with self.subTest(output=output), self.assertRaises(ValueError):
                HOST.fastboot_identity(output)
        HOST.fastboot_identity('(bootloader) serialno: ' + HOST.SERIAL + '\nFinished.\n')

    def test_fresh_boot_requires_real_startup_source_generation1_and_new_PM_epoch(self):
        record = ready_record()
        HOST.verify_ready(record)
        for field, value in (('boot_id', HOST.OLD_BOOT), ('manifest_sha256', 'wrong'), ('kernel_release', 'wrong')):
            changed = {**record, field: value}
            with self.subTest(field=field), self.assertRaises(ValueError):
                HOST.verify_ready(changed)
        for section, field, value in (('stats', 'success', '22'), ('PM', 'svc_pm_attempts', '5'),
                                       ('brom', 'brom_ready', False), ('registered', 'boot_id', HOST.OLD_BOOT)):
            changed = copy.deepcopy(record)
            changed[section][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                HOST.verify_ready(changed)
        changed = copy.deepcopy(record)
        changed['source']['owner']['generation'] = '5'
        with self.assertRaises(ValueError):
            HOST.verify_ready(changed)

    def test_uncertain_launch_or_boot_is_not_reissued_and_new_hardware_evidence_is_still_required(self):
        commands, launches = [], []

        def ssh(arguments, timeout=15, payload=None):
            if 'systemd-run' in arguments:
                launches.append(arguments)
                raise subprocess.TimeoutExpired('model-launch', 15)
            return subprocess.CompletedProcess(arguments, 0, json.dumps(ready_record()) if payload == HOST.PROBE else '', '')

        def command(arguments, timeout=15, payload=None):
            commands.append(arguments)
            if arguments[-1] == 'serialno':
                return subprocess.CompletedProcess(arguments, 0, '', 'serialno: ' + HOST.SERIAL + '\n')
            if arguments[-1] == 'is-userspace':
                return subprocess.CompletedProcess(arguments, 0, '', 'is-userspace: no\n')
            if 'boot' in arguments:
                raise subprocess.TimeoutExpired('model-boot', 120)
            return subprocess.CompletedProcess(arguments, 0, HOST.SERIAL + '\tfastboot\n', '')

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, patch.object(HOST, 'EVIDENCE', Path(directory) / 'once'), \
                patch.object(HOST, 'image_guard'), patch.object(HOST, 'usb_guard', return_value='model-only-usb'), \
                patch.object(HOST, 'ssh', side_effect=ssh), patch.object(HOST, 'command', side_effect=command):
            result = HOST.run()
        self.assertEqual(len(launches), 1)
        self.assertEqual(sum('boot' in command for command in commands), 1)
        self.assertEqual(result['system_reset_attempts'], 1)
        self.assertFalse(result['partitions_flashed'])


if __name__ == '__main__':
    unittest.main()
