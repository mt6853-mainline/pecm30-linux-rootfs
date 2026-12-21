#!/usr/bin/env python3
"""Validate the complete IMS package and real-file install/rollback crash boundaries, offline."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import uuid


ROOT = Path(__file__).resolve().parents[1]


def load(name):
    specification = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


RELEASE = load('pecm30-ims-release')
BUILD = load('build-pecm30-ims-package')
UPGRADE = load('upgrade-pecm30-ims-bundle')


class ImsPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory(prefix='ims-package-', dir=ROOT / 'out')
        cls.directory = Path(cls.work.name)
        cls.source = cls.directory / 'release'
        cls.identity = BUILD.build(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @contextlib.contextmanager
    def transaction(self, checkpoint=None):
        with tempfile.TemporaryDirectory(prefix='target-', dir=self.directory) as directory:
            root = Path(directory)
            base = root / RELEASE.BASE.lstrip('/')
            shutil.copytree(BUILD.BASE / 'bundle', base)
            shutil.copytree(BUILD.BASE / 'install', root, dirs_exist_ok=True)
            rule = root / RELEASE.RULE.lstrip('/')
            rule.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'scripts/78-mm-pecm30-native.rules', rule)
            rule.chmod(0o644)
            parent = root / 'var/lib/pecm30-ims-upgrades'
            parent.mkdir(mode=0o700)
            engine = RELEASE.FileTransaction(self.source, self.identity['package'], parent / str(uuid.uuid4()),
                                             root, checkpoint=checkpoint)
            yield engine

    def test_complete_package_preserves_every_kernel_asset_and_native_mux(self):
        package = RELEASE.verify_package(self.source, self.identity['package'])
        old = RELEASE.read_json(self.source / 'accepted-bundle.json')
        candidate = RELEASE.read_json(self.source / 'bundle/bundle.json')
        self.assertEqual(set(candidate['files']), set(old['files']))
        self.assertEqual([name for name in old['files'] if candidate['files'][name] != old['files'][name]],
                         ['pecm30-radio-boot.py'])
        self.assertEqual(candidate['installed_files']['/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'],
                         '87dd90d621b2d42573a395c5a1f669cfaccf290fba8fbc9863fe19db89bb50ef')
        self.assertEqual(set(package['installed']), set(RELEASE.TARGETS))
        self.assertFalse(package['profile']['business_validated'])

    def test_default_controller_has_no_state_or_hardware_access(self):
        with patch.object(UPGRADE, 'load') as dependency, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(UPGRADE.main([]), 0)
        dependency.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())['hardware_access'])

    def test_explicit_package_digest_is_mandatory(self):
        with self.assertRaises(ValueError):
            RELEASE.verify_package(self.source, '0' * 64)

    def test_real_file_apply_and_full_idempotent_rollback(self):
        with self.transaction() as engine:
            engine.prepare({'boot': 'fixture'})
            with engine.lock():
                engine.apply()
                engine.verify(True)
                self.assertEqual(engine.journal()['phase'], 'applied')
                engine.restore()
                engine.restore()
                engine.verify(False)
            self.assertFalse(engine.target(RELEASE.HELPER).exists())
            self.assertFalse(engine.target(RELEASE.DROPIN).exists())
            self.assertEqual(engine.target(RELEASE.RULE).stat().st_mode & 0o777, 0o644)

    def test_real_process_death_after_every_file_and_bundle_exchange_can_restore(self):
        boundaries = ['installed:' + name for name in RELEASE.TARGETS] + ['exchanged']
        for boundary in boundaries:
            with self.subTest(boundary=boundary), self.transaction() as engine:
                engine.prepare({'boot': 'fixture'})
                child = os.fork()
                if child == 0:
                    engine.checkpoint = lambda phase: os._exit(71) if phase == boundary else None
                    with engine.lock():
                        engine.apply()
                    os._exit(72)
                _, status = os.waitpid(child, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 71)
                recovered = RELEASE.FileTransaction(self.source, self.identity['package'], engine.state, engine.root)
                with recovered.lock():
                    recovered.restore()
                    recovered.verify(False)

    def test_real_process_death_during_rollback_is_reentrant(self):
        boundaries = ['restored:' + name for name in RELEASE.TARGETS] + ['restored-bundle']
        for boundary in boundaries:
            with self.subTest(boundary=boundary), self.transaction() as engine:
                engine.prepare({'boot': 'fixture'})
                engine.apply()
                child = os.fork()
                if child == 0:
                    engine.checkpoint = lambda phase: os._exit(73) if phase == boundary else None
                    with engine.lock():
                        engine.restore()
                    os._exit(74)
                _, status = os.waitpid(child, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 73)
                with engine.lock():
                    engine.restore()
                    engine.verify(False)

    def test_third_party_file_or_backup_is_never_overwritten(self):
        for fault in ('installed', 'backup', 'bundle-asset'):
            with self.subTest(fault=fault), self.transaction() as engine:
                engine.prepare({'boot': 'fixture'})
                engine.apply()
                if fault == 'installed':
                    victim = engine.target(RELEASE.PLUGIN)
                elif fault == 'backup':
                    victim = engine.state / 'backup/0'
                else:
                    victim = engine.other / 'assets/pins.json'
                victim.write_bytes(b'third-party-state')
                with self.assertRaises(ValueError):
                    engine.restore()
                self.assertEqual(victim.read_bytes(), b'third-party-state')
                self.assertEqual(RELEASE.digest(engine.base / 'bundle.json'), engine.package['candidate'])

    def test_symlink_and_hardlink_predecessors_are_rejected(self):
        for link_kind in ('symbolic', 'hard'):
            with self.subTest(link_kind=link_kind), self.transaction() as engine:
                path = engine.target(RELEASE.RULE)
                external = engine.root / 'other-rule'
                path.rename(external)
                if link_kind == 'symbolic':
                    path.symlink_to(external)
                else:
                    os.link(external, path)
                with self.assertRaises(ValueError):
                    engine.prepare({'boot': 'fixture'})
                self.assertEqual(RELEASE.digest(external), RELEASE.OLD_RULE)

    def test_concurrent_transaction_lock_is_real(self):
        with self.transaction() as engine:
            engine.prepare({'boot': 'fixture'})
            with engine.lock():
                with self.assertRaises(BlockingIOError):
                    with engine.lock():
                        self.fail('second transaction lock succeeded')

    def test_owned_persistent_mask_survives_partial_setup_and_rejects_replacement(self):
        with self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
            engine.prepare({'boot': 'fixture'})
            mask = engine.root / RELEASE.MASK.lstrip('/')
            with patch.object(RELEASE, 'MASK', str(mask)):
                runtime = UPGRADE.Runtime(RELEASE, engine, 'fixture')
                runtime.command = lambda arguments, **kwargs: 'masked' if '-p' in arguments else ''
                runtime.mask()
                receipt = copy.deepcopy(engine.journal()['mask'])
                self.assertTrue(mask.is_symlink())
                runtime.mask()
                self.assertEqual(engine.journal()['mask'], receipt)
                mask.unlink()
                replacement = mask.with_name('foreign-mask')
                replacement.symlink_to('/dev/null')
                os.link(replacement, mask, follow_symlinks=False)
                with self.assertRaises(ValueError):
                    runtime.unmask()
                self.assertTrue(mask.is_symlink())

    def test_candidate_boot_verifier_has_complete_fixed_inventory(self):
        path = self.source / 'bundle/pecm30-radio-boot.py'
        specification = importlib.util.spec_from_file_location('candidate_radio', path)
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        manifest = RELEASE.read_json(self.source / 'bundle/bundle.json')
        self.assertEqual(set(module.INSTALLED_NAMES), set(manifest['installed_files']))
        self.assertNotIn('pecm30-ims', '\n'.join(module.ASSET_NAMES))

    def test_runtime_port_transition_clears_sticky_tags_before_unmask(self):
        with self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
            engine.prepare({'boot': 'fixture'})
            directory = engine.root / 'run/udev/rules.d'
            directory.parent.mkdir(parents=True, mode=0o700)
            runtime = UPGRADE.Runtime(RELEASE, engine, 'fixture')
            runtime.pid = lambda service: 0
            seen = []

            def command(arguments, **kwargs):
                if arguments[0] == '/usr/bin/systemctl':
                    return 'masked'
                if 'trigger' in arguments:
                    paths = list(directory.glob('*.rules'))
                    self.assertEqual(len(paths), 1)
                    seen.append(paths[0].read_text())
                return ''

            runtime.command = command
            with patch.object(UPGRADE, 'UDEV_RUNTIME', directory):
                runtime.refresh_ports(True)
                runtime.refresh_ports(False)
            self.assertIn('ENV{ID_MM_PORT_IGNORE}=""', seen[0])
            self.assertIn('ENV{ID_MM_PECM30}=""', seen[1])
            self.assertIn('ENV{ID_MM_PORT_IGNORE}="1"', seen[1])
            self.assertFalse(list(directory.iterdir()))
            self.assertIsNone(engine.journal()['udev_rule'])

    def test_runtime_port_transition_will_not_touch_an_active_modem(self):
        with self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
            engine.prepare({'boot': 'fixture'})
            runtime = UPGRADE.Runtime(RELEASE, engine, 'fixture')
            runtime.pid = lambda service: 123
            with self.assertRaises(ValueError):
                runtime.refresh_ports(True)
            self.assertNotIn('udev_rule', engine.journal())

    def test_runtime_cached_objectmanager_selection_binds_unique_owner_and_checks_busy_sms(self):
        captured = json.loads((ROOT / 'artifacts/pecm30-ims-dbus-20261211/passive-managed-objects-v2.json').read_text())
        with self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
            runtime = UPGRADE.Runtime(RELEASE, engine, 'fixture')
            runtime.pid = lambda service: 54427
            runtime.process = lambda pid: [pid, 123]

            def bus(destination, path, interface, method, *arguments, **kwargs):
                if method == 'GetNameOwner':
                    return {'type': 's', 'data': [':1.616']}
                if method == 'GetConnectionUnixProcessID':
                    return {'type': 'u', 'data': [54427]}
                self.assertEqual(destination, ':1.616')
                return captured

            runtime.bus = bus
            observed = runtime.modem()
            self.assertEqual(observed['pid'], 54427)
            self.assertTrue(observed['path'].endswith('/Modem/0'))
            captured['data'][0]['/org/freedesktop/ModemManager1/SMS/999'] = {
                'org.freedesktop.ModemManager1.Sms': {'State': {'type': 'u', 'data': 4}}}
            with self.assertRaisesRegex(ValueError, 'SMS'):
                runtime.modem()

    def test_global_lock_serializes_different_transaction_ids(self):
        with self.transaction() as engine:
            other = RELEASE.FileTransaction(self.source, self.identity['package'], engine.state.with_name(str(uuid.uuid4())), engine.root)
            with engine.lock(global_scope=True):
                with self.assertRaises(BlockingIOError):
                    with other.lock(global_scope=True):
                        self.fail('different transaction bypassed the deployment lock')

    def test_real_filesystem_execute_and_failed_acceptance_use_the_complete_restore(self):
        for fail_candidate in (False, True):
            with self.subTest(fail_candidate=fail_candidate), self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
                calls = []

                class FixtureRuntime:
                    def before(self):
                        return {'boot': 'fixture'}

                    def command(self, arguments, **kwargs):
                        calls.append(arguments)

                    def stop(self, before):
                        calls.append(['stop-MM-only'])

                    def start_and_verify(self, before, candidate):
                        engine.verify(candidate)
                        if candidate and fail_candidate:
                            raise ValueError('injected passive acceptance failure')

                arguments = SimpleNamespace(expect_package_sha256=self.identity['package'], expect_boot_id='fixture')
                with patch.object(RELEASE, 'MASK', str(engine.root / RELEASE.MASK.lstrip('/'))):
                    if fail_candidate:
                        with self.assertRaisesRegex(ValueError, 'injected'):
                            UPGRADE.execute(RELEASE, engine, FixtureRuntime(), arguments)
                    else:
                        UPGRADE.execute(RELEASE, engine, FixtureRuntime(), arguments)
                self.assertEqual(engine.journal()['phase'], 'restored-accepted' if fail_candidate else 'accepted')
                engine.verify(not fail_candidate)
                self.assertEqual(UPGRADE.head(RELEASE, engine)['transaction'], engine.state.name)
                self.assertTrue(any('--on-active=420s' in arguments for arguments in calls))
                self.assertFalse(any('pecm30-gsm-mux' in arguments for arguments in calls))

    def test_incomplete_predecessor_blocks_another_upgrade_before_hardware_actions(self):
        with self.transaction() as engine:
            engine.prepare({'boot': 'fixture'})
            RELEASE.save(engine.state.parent / 'active.json', {'transaction': engine.state.name, 'package': self.identity['package']})
            other = RELEASE.FileTransaction(self.source, self.identity['package'], engine.state.with_name(str(uuid.uuid4())), engine.root)
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                UPGRADE.execute(RELEASE, other, None, None)
            self.assertFalse(other.state.exists())

    def test_obsolete_watchdog_cannot_rollback_a_later_deployment(self):
        with self.transaction() as engine, patch.object(UPGRADE, 'SOURCE', self.source):
            engine.prepare({'boot': 'fixture'})
            RELEASE.save(engine.state.parent / 'active.json', {'transaction': str(uuid.uuid4()), 'package': self.identity['package']})
            with patch.object(UPGRADE, 'STATE_PARENT', engine.state.parent), patch.object(UPGRADE, 'Runtime') as runtime:
                self.assertEqual(UPGRADE.main(['--rollback', '--expect-package-sha256', self.identity['package'],
                                             '--expect-boot-id', 'fixture', '--transaction', str(engine.state)]), 0)
                runtime.return_value.stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
