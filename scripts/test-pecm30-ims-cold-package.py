#!/usr/bin/env python3
"""Exercise the actual six-file cold transaction and inactive-boot gates without target hardware."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import uuid


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'artifacts/pecm30-ims-cold-package-20261211/handoff-v19.json'
DIAGNOSTIC_BOOT = '11111111-2222-4333-8444-555555555555'


def load(filename):
    specification = importlib.util.spec_from_file_location(filename.replace('-', '_'), ROOT / 'scripts' / (filename + '.py'))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('build-pecm30-ims-cold-package')
RELEASE = load('pecm30-ims-cold-release')
INSTALL = load('install-pecm30-ims-cold')
CORE = RELEASE.CORE


class ColdPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='ims-cold-test-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.source = cls.directory / 'release'
        cls.identity = BUILD.build(cls.source, REFERENCE)
        cls.reference = CORE.read_json(REFERENCE)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def runner(arguments):
        if arguments[:2] == ['/usr/bin/systemctl', 'show']:
            return 'ActiveState=inactive\nMainPID=0'
        if arguments[:2] == ['/usr/bin/nmcli', '-t']:
            return '802-11-wireless:yes'
        raise AssertionError('unexpected command: ' + repr(arguments))

    def guard(self, root):
        with patch.object(INSTALL.os, 'geteuid', return_value=0):
            return INSTALL.inactive_boot(self.reference, DIAGNOSTIC_BOOT, root=root,
                                         run=self.runner, kernel=self.reference['kernel'])

    @contextlib.contextmanager
    def transaction(self, checkpoint=None):
        with tempfile.TemporaryDirectory(prefix='inactive-root-', dir=self.directory) as directory:
            root = Path(directory)
            base = root / CORE.BASE.lstrip('/')
            shutil.copytree(BUILD.BASE / 'bundle', base)
            shutil.copytree(BUILD.BASE / 'install', root, dirs_exist_ok=True)
            worker = root / RELEASE.WORKER.lstrip('/')
            shutil.copyfile(ROOT / 'scripts/pecm30-cellular-mm-worker.py', worker)
            worker.chmod(0o644)
            boot = root / 'proc/sys/kernel/random/boot_id'
            boot.parent.mkdir(parents=True)
            boot.write_text(DIAGNOSTIC_BOOT + '\n')
            (root / 'proc/cmdline').write_text('androidboot.serialno=' + CORE.SERIAL + ' pecm30.radio=1 ' +
                                            ' '.join('systemd.mask=' + unit for unit in INSTALL.UNITS))
            (root / 'proc/self').mkdir()
            (root / 'proc/self/mountinfo').write_text('1 0 0:1 / /run rw - tmpfs tmpfs rw\n')
            (root / 'sys/module').mkdir(parents=True)
            (root / 'run').mkdir()
            parent = root / INSTALL.STATE_PARENT.relative_to('/')
            parent.mkdir(mode=0o700)
            engine = RELEASE.ColdFileTransaction(self.source, self.identity['package'], parent / str(uuid.uuid4()),
                                                 root=root, checkpoint=checkpoint)
            yield engine, root

    def operate(self, engine, root, rollback=False):
        INSTALL.operate(RELEASE, engine, DIAGNOSTIC_BOOT, rollback=rollback, guard=lambda: self.guard(root))

    def test_complete_package_preserves_kernel_assets_and_extends_exact_worker_inventory(self):
        package = RELEASE.verify_package(self.source, self.identity['package'])
        before = CORE.read_json(self.source / 'accepted-bundle.json')
        after = CORE.read_json(self.source / 'bundle/bundle.json')
        self.assertEqual(set(after['files']), set(before['files']))
        self.assertEqual([name for name in before['files'] if before['files'][name] != after['files'][name]],
                         ['pecm30-radio-boot.py'])
        self.assertEqual(set(after['installed_files']), set(before['installed_files']) | {RELEASE.WORKER})
        self.assertEqual(set(package['installed']), set(RELEASE.TARGETS))
        self.assertEqual(package['installed'][CORE.PLUGIN], RELEASE.NEW_PLUGIN)
        self.assertEqual(CORE.read_json(self.source / 'handoff.json'), self.reference)
        self.assertEqual(self.reference['intents']['notification'].splitlines()[-1], '1')
        self.assertFalse(package['profile']['business_validated'])

    def test_default_and_missing_explicit_values_do_not_import_or_access_target(self):
        with patch.object(INSTALL.importlib.util, 'spec_from_file_location') as dependency, \
                patch.object(INSTALL, 'inactive_boot') as guard, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(INSTALL.main([]), 0)
        dependency.assert_not_called()
        guard.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())['hardware_access'])
        with self.assertRaises(SystemExit):
            INSTALL.main(['--execute'])

    def test_new_masked_boot_passes_without_claiming_modem_off_or_startup(self):
        with self.transaction() as (engine, root):
            runtime = self.guard(root)
            self.assertFalse(runtime['MD_cold_witness_proven'])
            self.assertFalse(runtime['hardware_started'])
            self.assertFalse(engine.state.exists())

    def test_source_boot_wrong_serial_kernel_masks_and_runtime_are_refused(self):
        for scenario in range(8):
            with self.subTest(scenario=scenario), self.transaction() as (engine, root):
                expected = DIAGNOSTIC_BOOT
                kernel = self.reference['kernel']
                if scenario == 0:
                    (root / 'proc/sys/kernel/random/boot_id').write_text(self.reference['boot'])
                    expected = self.reference['boot']
                elif scenario == 1:
                    expected = str(uuid.uuid4())
                elif scenario == 2:
                    (root / 'proc/cmdline').write_text('androidboot.serialno=another-phone')
                elif scenario == 3:
                    text = (root / 'proc/cmdline').read_text().replace('systemd.mask=ModemManager.service', '')
                    (root / 'proc/cmdline').write_text(text)
                elif scenario == 4:
                    kernel = 'wrong-kernel'
                elif scenario == 5:
                    (root / 'proc/self/mountinfo').write_text('1 0 0:1 / /run rw - ext4 disk rw\n')
                elif scenario == 6:
                    (root / 'sys/module/n_gsm').mkdir()
                else:
                    (root / 'run/pecm30-ims-notification').mkdir()
                    (root / 'run/pecm30-ims-notification/lease').write_text('do not erase')
                with patch.object(INSTALL.os, 'geteuid', return_value=0), self.assertRaises(ValueError):
                    INSTALL.inactive_boot(self.reference, expected, root=root, run=self.runner, kernel=kernel)
                self.assertFalse(engine.state.exists())
                engine.verify(False)
                if scenario == 7:
                    self.assertEqual((root / 'run/pecm30-ims-notification/lease').read_text(), 'do not erase')

    def test_active_service_and_cellular_autoconnect_are_refused(self):
        for scenario in range(2):
            with self.transaction() as (engine, root):
                def runner(arguments):
                    if scenario == 0 and arguments[0] == '/usr/bin/systemctl':
                        return 'ActiveState=active\nMainPID=106065'
                    if scenario == 1 and arguments[0] == '/usr/bin/nmcli':
                        return 'gsm:yes'
                    return self.runner(arguments)
                with patch.object(INSTALL.os, 'geteuid', return_value=0), self.assertRaises(ValueError):
                    INSTALL.inactive_boot(self.reference, DIAGNOSTIC_BOOT, root=root, run=runner, kernel=self.reference['kernel'])
                self.assertFalse(engine.state.exists())

    def test_real_six_file_install_and_idempotent_full_restore_preserve_worker_readability(self):
        with self.transaction() as (engine, root):
            original_modes = {name: engine.target(name).stat().st_mode & 0o777 for name in RELEASE.TARGETS}
            self.operate(engine, root)
            engine.verify(True)
            self.assertEqual(engine.journal()['phase'], 'installed-inactive')
            self.assertEqual(engine.target(RELEASE.WORKER).stat().st_mode & 0o777, 0o644)
            self.operate(engine, root)
            self.operate(engine, root, rollback=True)
            self.operate(engine, root, rollback=True)
            engine.verify(False)
            self.assertEqual(engine.journal()['phase'], 'restored-inactive')
            self.assertEqual(original_modes, {name: engine.target(name).stat().st_mode & 0o777 for name in RELEASE.TARGETS})
            self.assertEqual(list((root / 'run').iterdir()), [])

    def test_real_process_exit_after_every_install_or_restore_boundary_can_restore(self):
        for restoring in (False, True):
            boundaries = (['restored:' + name for name in RELEASE.TARGETS] + ['restored-bundle'] if restoring else
                          ['installed:' + name for name in RELEASE.TARGETS] + ['exchanged'])
            for boundary in boundaries:
                with self.subTest(boundary=boundary), self.transaction() as (engine, root):
                    if restoring:
                        self.operate(engine, root)
                    else:
                        engine.prepare(self.guard(root))
                        CORE.save(engine.state.parent / 'active.json', {'transaction': engine.state.name, 'package': engine.package_hash})
                    child = os.fork()
                    if child == 0:
                        engine.checkpoint = lambda phase: os._exit(79) if phase == boundary else None
                        with engine.lock():
                            engine.restore() if restoring else engine.apply()
                        os._exit(1)
                    child_pid, status = os.waitpid(child, 0)
                    self.assertEqual(child_pid, child)
                    self.assertTrue(os.WIFEXITED(status))
                    self.assertEqual(os.WEXITSTATUS(status), 79)
                    replacement = RELEASE.ColdFileTransaction(engine.source, engine.package_hash, engine.state, root=root)
                    self.operate(replacement, root, rollback=True)
                    replacement.verify(False)

    def test_different_masked_boot_can_restore_files_but_same_old_boot_cannot(self):
        with self.transaction() as (engine, root):
            self.operate(engine, root)
            next_boot = str(uuid.uuid4())
            (root / 'proc/sys/kernel/random/boot_id').write_text(next_boot)
            def guard():
                with patch.object(INSTALL.os, 'geteuid', return_value=0):
                    return INSTALL.inactive_boot(self.reference, next_boot, root=root, run=self.runner, kernel=self.reference['kernel'])
            INSTALL.operate(RELEASE, engine, next_boot, rollback=True, guard=guard)
            engine.verify(False)
            self.assertEqual(engine.journal()['last_diagnostic_boot'], next_boot)

    def test_old_head_cannot_rollback_a_new_transaction_and_global_lock_is_real(self):
        with self.transaction() as (engine, root):
            self.operate(engine, root)
            other = RELEASE.ColdFileTransaction(engine.source, engine.package_hash, engine.state.parent / str(uuid.uuid4()), root=root)
            with engine.lock(global_scope=True), self.assertRaises(BlockingIOError):
                with other.lock(global_scope=True):
                    self.fail('second global lock acquired')
            CORE.save(engine.state.parent / 'active.json', {'transaction': other.state.name, 'package': engine.package_hash})
            with self.assertRaisesRegex(ValueError, 'does not own'):
                self.operate(engine, root, rollback=True)
            engine.verify(True)

    def test_unknown_installed_file_or_bad_backup_is_not_overwritten(self):
        with self.transaction() as (engine, root):
            self.operate(engine, root)
            engine.target(RELEASE.WORKER).write_bytes(b'foreign worker')
            with self.assertRaises(ValueError):
                self.operate(engine, root, rollback=True)
            self.assertEqual(engine.target(RELEASE.WORKER).read_bytes(), b'foreign worker')
        with self.transaction() as (engine, root):
            self.operate(engine, root)
            (engine.state / 'backup/0').write_bytes(b'broken backup')
            with self.assertRaises(ValueError):
                self.operate(engine, root, rollback=True)
            engine.verify(True)

    def test_quiet_relabel_wrong_owner_or_different_transaction_cannot_replace_archived_fault(self):
        for scenario in range(3):
            reference = copy.deepcopy(self.reference)
            fields = reference['intents']['notification'].splitlines()
            fields[7 if scenario == 0 else 2 if scenario == 1 else 6] = '0' if scenario == 0 else '123' if scenario == 1 else str(uuid.uuid4())
            reference['intents']['notification'] = '\n'.join(fields) + '\n'
            with self.assertRaises(ValueError):
                RELEASE.verify_handoff(reference)

    def test_cold_package_cannot_pass_live_verifier_and_requires_explicit_digest(self):
        with self.assertRaises(ValueError):
            RELEASE.verify_package(self.source, '0' * 64)
        with self.assertRaises((FileNotFoundError, ValueError)):
            CORE.verify_package(self.source, self.identity['package'])
        with self.assertRaises(ValueError):
            RELEASE.verify_package(self.source, '0' * 64)

    def test_copied_cli_verifies_dependencies_before_import_and_never_starts_units(self):
        result = subprocess.run(['python3', str(self.source / 'install-pecm30-ims-cold.py'), '--check-package',
                                 '--expect-package-sha256', self.identity['package']], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)['hardware_access'])
        for forbidden in ("'start'", "'stop'", "'restart'", "'reboot'", "'insmod'", "'rmmod'", 'AT+', 'unlink('):
            self.assertNotIn(forbidden, (ROOT / 'scripts/install-pecm30-ims-cold.py').read_text())


if __name__ == '__main__':
    unittest.main()
