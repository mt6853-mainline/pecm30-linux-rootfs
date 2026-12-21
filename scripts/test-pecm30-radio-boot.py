#!/usr/bin/env python3
"""Offline tests for ordered radio boot, asset pins and registration acceptance."""

from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('radio_boot', ROOT / 'scripts/pecm30-radio-boot.py')
RADIO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RADIO)
BOOT_ID = '94a5724d-d8ee-4d35-9205-006e998676f0'
KERNEL = {'state': 'HS2-and-AT-verified-not-registered'}
MODEM = {'generic': {'state': 'registered', 'bearers': [], 'access-technologies': ['5gnr'],
                     'signal-quality': {'value': '88', 'recent': 'yes'}},
         '3gpp': {'registration-state': 'home', 'operator-code': '46000',
                  'packet-service-state': 'attached'}}


class RadioBootTests(unittest.TestCase):
    def test_default_is_offline(self):
        with patch('sys.argv', ['boot']), patch.object(RADIO, 'identity') as identity, \
                patch.object(RADIO, 'verify_bundle') as verify, patch('builtins.print') as output:
            RADIO.main()
            identity.assert_not_called()
            verify.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_policy_rejects_missing_duplicate_or_conflicting_tokens(self):
        for policy in ('', 'pecm30.radio=0', 'pecm30.radio=1 pecm30.radio=0',
                       'pecm30.radio=1 pecm30.radio=1'):
            with patch.object(Path, 'read_text', return_value=policy):
                with self.assertRaises(ValueError):
                    RADIO.boot_policy()
        with patch.object(Path, 'read_text', return_value='other=1 pecm30.radio=1'):
            RADIO.boot_policy()

    def test_wrong_identity_or_nonroot_refuses(self):
        for uid, serial in ((1000, RADIO.SERIAL), (0, 'another'), (0, RADIO.SERIAL + ' androidboot.serialno=another')):
            with patch.object(RADIO.os, 'geteuid', return_value=uid), \
                    patch.object(Path, 'read_text', return_value='androidboot.serialno=' + serial):
                with self.assertRaises(ValueError):
                    RADIO.identity()

    def test_asset_inventory_hash_and_all_module_releases(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            paths = ['pecm30-radio-boot.py', 'n_gsm.ko', *['assets/' + name for name in RADIO.ASSET_NAMES]]
            manifest = {'version': 1, 'serial': RADIO.SERIAL, 'kernel_release': RADIO.os.uname().release,
                        'files': {}, 'installed_files': {}}
            for name in paths:
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'fixture')
                manifest['files'][name] = hashlib.sha256(b'fixture').hexdigest()
            (base / 'bundle.json').write_text(json.dumps(manifest))
            with patch.object(RADIO, 'protected'), patch.object(RADIO, 'INSTALLED_NAMES', ()), \
                    patch.object(RADIO, 'command', return_value=RADIO.os.uname().release + ' SMP') as command:
                self.assertEqual(RADIO.verify_bundle(base), manifest)
                self.assertEqual(command.call_count, 7)
                command.return_value = 'different SMP'
                with self.assertRaisesRegex(ValueError, 'kernel mismatch'):
                    RADIO.verify_bundle(base)
                (base / 'n_gsm.ko').write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
                    RADIO.verify_bundle(base)
                manifest['files']['../../escape'] = 'bad'
                (base / 'bundle.json').write_text(json.dumps(manifest))
                with self.assertRaisesRegex(ValueError, 'inventory changed'):
                    RADIO.verify_bundle(base)

    def exercise_start(self, base, kernel=KERNEL, failure=None, loaded=False):
        startup = MagicMock()
        startup.start.return_value = kernel
        startup.start.side_effect = failure
        with ExitStack() as stack:
            for name in ('boot_policy', 'verify_bundle', 'data_guard', 'protected'):
                stack.enter_context(patch.object(RADIO, name))
            stack.enter_context(patch.object(RADIO, 'load_startup', return_value=startup))
            stack.enter_context(patch.object(RADIO, 'identity', return_value=BOOT_ID))
            stack.enter_context(patch.object(Path, 'exists', side_effect=[loaded] if loaded else [False, True]))
            commands = stack.enter_context(patch.object(RADIO.subprocess, 'run'))
            try:
                result, error = RADIO.start(BOOT_ID, base), None
            except (ValueError, OSError) as caught:
                result, error = None, caught
            return result, error, startup, commands

    def test_start_success_loads_mux_only_after_hs2(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            result, error, startup, commands = self.exercise_start(base)
            self.assertIsNone(error)
            self.assertEqual(result['state'], 'kernel-and-native-module-ready-not-registered')
            self.assertTrue(startup.start.call_args.kwargs['boot_service'])
            commands.assert_called_once_with(['insmod', str(base / 'n_gsm.ko')], check=True, timeout=20)
            self.assertEqual(json.loads((base / 'runs' / BOOT_ID / 'kernel.json').read_text()), result)

    def test_failed_kernel_attempt_preserved_and_never_retried(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            _, error, startup, commands = self.exercise_start(base, failure=InterruptedError('TERM'))
            self.assertIsInstance(error, InterruptedError)
            commands.assert_not_called()
            startup.start.assert_called_once()
            result = json.loads((base / 'runs' / BOOT_ID / 'kernel.json').read_text())
            self.assertEqual(result['state'], 'failed-no-automatic-retry')
            _, error, startup, commands = self.exercise_start(base)
            self.assertIsInstance(error, FileExistsError)
            startup.start.assert_not_called()
            commands.assert_not_called()

    def test_existing_mux_module_and_unverified_kernel_refuse(self):
        for loaded, state in ((True, KERNEL), (False, {'state': 'not-ready'})):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                _, error, startup, commands = self.exercise_start(Path(directory), kernel=state, loaded=loaded)
                self.assertIsInstance(error, ValueError)
                commands.assert_not_called()
                if loaded:
                    startup.start.assert_not_called()

    def test_missing_boot_policy_refuses_before_import_or_brom(self):
        with patch.object(RADIO, 'boot_policy', side_effect=ValueError('disabled')), \
                patch.object(RADIO, 'verify_bundle') as verify, patch.object(RADIO, 'load_startup') as load:
            with self.assertRaises(ValueError):
                RADIO.start(BOOT_ID)
            verify.assert_not_called()
            load.assert_not_called()

    def test_data_guard_rejects_existing_data_owner_or_autoconnect(self):
        for exists, profiles in ((True, ''), (False, 'gsm:yes'), (False, 'gsm:unknown')):
            with patch.object(Path, 'exists', return_value=exists), \
                    patch.object(RADIO, 'command', return_value=profiles):
                with self.assertRaises(ValueError):
                    RADIO.data_guard()
        with patch.object(Path, 'exists', return_value=False), \
                patch.object(RADIO, 'command', return_value='802-11-wireless:yes\ngsm:no'):
            RADIO.data_guard()

    def exercise_registration(self, base, modem=MODEM, exception='0', routes=None):
        evidence = base / 'runs' / BOOT_ID
        evidence.mkdir(parents=True, exist_ok=True)
        kernel = evidence / 'kernel.json'
        if not kernel.exists():
            kernel.write_text(json.dumps({'boot_id': BOOT_ID, 'state': 'kernel-and-native-module-ready-not-registered'}))
        read_text = Path.read_text

        def read(path, *arguments, **keywords):
            if str(path).endswith('/parameters/md_exceptions'):
                return exception
            return read_text(path, *arguments, **keywords)

        def command(arguments):
            if arguments[0] == 'mmcli':
                return json.dumps({'modem': modem})
            return json.dumps([{'dev': 'wlan0'}] if routes is None else routes)

        with ExitStack() as stack:
            for name in ('boot_policy', 'verify_bundle', 'data_guard', 'protected'):
                stack.enter_context(patch.object(RADIO, name))
            stack.enter_context(patch.object(RADIO, 'identity', return_value=BOOT_ID))
            stack.enter_context(patch.object(RADIO, 'command', side_effect=command))
            stack.enter_context(patch.object(RADIO.time, 'monotonic', side_effect=[0, 1, 121]))
            stack.enter_context(patch.object(RADIO.time, 'sleep'))
            stack.enter_context(patch.object(Path, 'read_text', read))
            try:
                return RADIO.verify_registration(BOOT_ID, base), None
            except (OSError, ValueError) as error:
                return None, error

    def test_registration_success_is_separate_from_kernel_readiness(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            base = Path(directory)
            result, error = self.exercise_registration(base)
            self.assertIsNone(error)
            self.assertEqual(result['state'], 'automatic-boot-registered-no-data')
            self.assertFalse(result['data_enabled'])
            original = (base / 'runs' / BOOT_ID / 'registered.json').read_bytes()
            repeated, error = self.exercise_registration(base)
            self.assertIsNone(error)
            self.assertEqual(repeated['state'], 'automatic-boot-registered-no-data')
            self.assertEqual((base / 'runs' / BOOT_ID / 'registered.json').read_bytes(), original)
            self.assertEqual(len(list((base / 'runs' / BOOT_ID).glob('registered-*.json'))), 1)

    def test_registration_failure_is_recorded_not_false_success(self):
        searching = json.loads(json.dumps(MODEM))
        searching['generic']['state'] = 'searching'
        bearer = json.loads(json.dumps(MODEM))
        bearer['generic']['bearers'] = ['/unexpected']
        for modem, exception, routes in ((searching, '0', None), (bearer, '0', None),
                                         (MODEM, '1', None), (MODEM, '0', [{'dev': 'ccmni0'}])):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                base = Path(directory)
                _, error = self.exercise_registration(base, modem, exception, routes)
                self.assertIsNotNone(error)
                result = json.loads((base / 'runs' / BOOT_ID / 'registered.json').read_text())
                self.assertEqual(result['state'], 'registration-not-verified-no-retry')

    def test_units_have_opt_in_order_and_no_recursive_mm_operations(self):
        units = ROOT / 'rootfs/archlinuxarm/etc/systemd/system'
        start = (units / 'pecm30-radio-start.service').read_text()
        ready = (units / 'pecm30-radio-ready.service').read_text()
        self.assertIn('Before=pecm30-gsm-mux.service ModemManager.service', start)
        for unit in (start, ready):
            self.assertIn('ConditionKernelCommandLine=pecm30.radio=1', unit)
            self.assertIn('Restart=no', unit)
        for unit in ('ModemManager.service', 'pecm30-gsm-mux.service'):
            dependency = (units / (unit + '.d') / '20-radio-start.conf').read_text()
            self.assertIn('After=pecm30-radio-start.service', dependency)
            self.assertIn('Requires=pecm30-radio-start.service', dependency)
        self.assertNotIn('[Install]', (units / 'pecm30-autotest.service').read_text())
        self.assertIn('PartOf=ModemManager.service', ready)
        modem = (units / 'ModemManager.service.d/20-radio-start.conf').read_text()
        self.assertIn('Wants=pecm30-radio-ready.service', modem)


if __name__ == '__main__':
    unittest.main()
