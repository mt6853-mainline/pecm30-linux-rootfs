#!/usr/bin/env python3
"""Device-free isolated installer tests with explicit physical boundary fixtures."""

from contextlib import contextmanager, ExitStack
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'out/pecm30-speech-cold-20261212'
if __name__ == '__main__' and not os.environ.get('PECM30_TEST_RELEASE'):
    with tempfile.TemporaryDirectory(prefix='release-fixture-', dir=OUTPUT) as temporary:
        group = Path(temporary) / 'group'
        group.write_text('root:x:0:\naudio:x:0:\n')
        private = str(Path('/workspace') / Path(temporary).relative_to(ROOT))
        command = ['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                   '--symlink', 'usr/lib', '/lib64', '--dir', '/etc', '--ro-bind', str(group), '/etc/group',
                   '--ro-bind', str(ROOT), '/workspace', '--bind', temporary, private,
                   '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/run', '--unshare-net',
                   '--die-with-parent', '--setenv', 'PECM30_TEST_RELEASE', private,
                   '--setenv', 'PECM30_COLD_FILES_DIRECTORY', private, '--chdir', '/workspace', '--', sys.executable,
                   '-B', '/workspace/scripts/test-pecm30-speech-cold-release.py', *sys.argv[1:]]
        raise SystemExit(subprocess.run(command).returncode)


def load(path):
    specification = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BASE = load(ROOT / 'scripts/test-pecm30-speech-cold-files.py')
GUARDS = load(ROOT / 'scripts/test-pecm30-speech-cold-guard.py')
PROOFS = load(ROOT / 'scripts/test-pecm30-ims-apn-maintenance.py')
RELEASE = load(ROOT / 'scripts/pecm30-speech-cold-release.py')
BUILD = RELEASE.BUILD
BOOT = BASE.BOOT


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(os.environ['PECM30_TEST_RELEASE'])
        cls.capsule = cls.directory / 'release'
        cls.identity = RELEASE.pack(BASE.PAYLOAD, cls.capsule)
        cls.apn = RELEASE.verify(cls.capsule, cls.identity)
        cls.source = load(cls.capsule / RELEASE.NAME)
        GUARDS.OUTPUT = cls.directory

    @contextmanager
    def original(self):
        with BASE.ColdFilesTests().fixture() as root:
            base = root / RELEASE.FILES.BASE.lstrip('/')
            shutil.rmtree(base)
            shutil.copytree(BASE.V24 / 'bundle', base)
            parent = root / RELEASE.FILES.STATE_PARENT.lstrip('/')
            transaction = str(uuid.uuid4())
            BUILD.write(parent / 'active.json', BUILD.canonical({'package': self.apn.OLD_PACKAGE, 'transaction': transaction}))
            BUILD.write(parent / transaction / 'journal.json', BUILD.canonical({'package': self.apn.OLD_PACKAGE,
                                                                              'phase': 'installed-inactive'}))
            yield root

    def installer(self, root, **kwargs):
        return RELEASE.ProtectedInstall(self.apn, self.identity, BOOT, BASE.ColdFilesTests().proof, root=root, **kwargs)

    def test_default_and_packaged_verifier_are_inert(self):
        command = [sys.executable, '-B', str(self.capsule / RELEASE.NAME)]
        for args in ([], ['--verify', str(self.capsule), '--expect-release-sha256', self.identity]):
            result = json.loads(subprocess.check_output(command + args))
            self.assertFalse(result['hardware_access'] or result['approved'] or result['reset'])
        for action in ('--install', '--rollback'):
            self.assertEqual(subprocess.run(command + [action], capture_output=True).returncode, 2)
        for action in ('--preflight-handoff', '--execute-handoff'):
            for phase in ('source', 'isolated'):
                self.assertEqual(subprocess.run(command + [action, phase], capture_output=True).returncode, 2)
        with self.assertRaises(ValueError):
            RELEASE.verify(self.capsule, 'a' * 64)
        extra = self.capsule / 'extra'
        extra.touch(mode=0o600)
        try:
            with self.assertRaises(ValueError):
                RELEASE.verify(self.capsule, self.identity)
        finally:
            extra.unlink()

    def test_template_and_wrong_window_never_reach_device_or_file_operations(self):
        template = self.capsule / 'authorization-template.json'
        identity = BUILD.digest(template.read_bytes())
        with patch.dict(os.environ, {}, clear=True), patch.object(self.source.GUARD, 'InactiveSpeechGuard') as guard:
            with self.assertRaisesRegex(ValueError, 'separately approved'):
                self.source.operate(self.identity, BOOT, template, identity)
            guard.assert_not_called()
        with patch.dict(os.environ, {}, clear=True), patch.object(self.source.MAINT, 'identity') as device:
            for isolated in (True, False):
                with self.assertRaisesRegex(ValueError, 'separately approved'):
                    self.source.handoff(self.identity, BOOT, RELEASE.CANDIDATE, template, identity,
                                        isolated=isolated, execute=True)
            device.assert_not_called()
        wrong = self.directory / 'foreign.json'
        BUILD.write(wrong, BUILD.canonical(dict(RELEASE.template('0' * 64), approved=True)))
        with self.assertRaises(ValueError):
            RELEASE.approval(wrong, BUILD.digest(wrong.read_bytes()), self.identity)

    def test_initial_protector_only_raises_ro_and_guard_never_repairs_a_lost_bit(self):
        stage = self.apn.load_nv_guard()
        with GUARDS.fixture() as state:
            for node in state.nodes.values():
                node.readonly = 0
            writes = []
            readonly_ioctl = stage.fcntl.ioctl
            def ioctl(descriptor, operation, buffer, mutate):
                if operation == stage.BLKROSET:
                    name = Path(os.readlink('/proc/self/fd/' + str(descriptor))).name
                    self.assertEqual(buffer[0], 1)
                    writes.append(name)
                    state.nodes[name].readonly = buffer[0]
                    return 0
                return readonly_ioctl(descriptor, operation, buffer, mutate)
            with patch.object(self.apn, 'load_nv_guard', return_value=stage), \
                    patch.object(stage, 'NV_DEVICE_ROOT', state.root / 'dev/disk/by-partlabel'), \
                    patch.object(stage, 'NV_SYSFS_ROOT', state.root / 'sys/dev/block'), \
                    patch.object(stage, 'NV_MOUNTINFO', state.root / 'proc/self/mountinfo'), \
                    patch.object(stage.STAGE.BOOT, 'verify_identity'), patch.object(stage, 'no_existing_owner'), \
                    patch.object(stage.fcntl, 'ioctl', side_effect=ioctl):
                RELEASE.establish_readonly(self.apn, state.guard)
                self.assertCountEqual(writes, state.nodes)
                state.nodes['nvram'].readonly = 0
                with self.assertRaisesRegex(ValueError, 'must already be read-only'):
                    state.guard()
                with self.assertRaises(ValueError):
                    RELEASE.establish_readonly(self.apn, state.guard)
                self.assertEqual(len(writes), 5)

    def test_media_or_identity_failure_precedes_initial_protector(self):
        with GUARDS.fixture() as state, patch.object(self.apn, 'protect_original_nv') as protect:
            state.unit_failures['ModemManager.service'] = {'ActiveState': 'active'}
            with self.assertRaises(ValueError):
                RELEASE.establish_readonly(self.apn, state.guard)
            protect.assert_not_called()

    def test_five_floor_boundaries_survive_death_and_roll_back_only_to_protected_v24(self):
        with self.original() as root:
            for name in ('floor:prepared', 'floor:head', 'floor:exchanged', 'floor:protected', 'marker:head'):
                process = os.fork()
                if process == 0:
                    def exit_at(phase):
                        if phase == name:
                            os._exit(91)
                    try:
                        self.installer(root, checkpoint=exit_at).run()
                    except BaseException:
                        import traceback
                        traceback.print_exc()
                        os._exit(92)
                    os._exit(93)
                _, status = os.waitpid(process, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 91, name)
            install = self.installer(root)
            self.assertEqual(install.run()['phase'], 'installed-inactive')
            self.assertEqual(install.run()['phase'], 'installed-inactive')
            self.assertEqual(install.run(rollback=True)['phase'], 'restored')
            self.assertEqual(install.run(rollback=True)['phase'], 'restored')
            self.assertEqual(install.prior_head(), install.floor_head)
            self.assertEqual(BUILD.read(install.base / 'bundle.json'), BUILD.read(self.apn.SOURCE / 'accepted-bundle.json'))
            self.assertEqual(BUILD.digest(BUILD.read(install.target(BUILD.PLUGIN))), self.apn.OLD_PLUGIN)
            self.assertEqual(BUILD.digest(BUILD.read(install.target(BUILD.WORKER))), self.apn.OLD_WORKER)
            with self.assertRaises(ValueError):
                self.installer(root).run()

    def test_early_rollback_and_foreign_heads_never_upgrade_the_original(self):
        with self.original() as root:
            install = self.installer(root)
            with self.assertRaises(ValueError):
                install.run(rollback=True)
            head = install.parent / 'active.json'
            original = json.loads(head.read_text())
            head.write_bytes(BUILD.canonical(dict(original, package='unknown')))
            with self.assertRaises(ValueError):
                install.run()
            self.assertFalse((install.parent / install.floor_id).exists())
            self.assertEqual(BUILD.digest(BUILD.read(install.base / 'bundle.json')), self.apn.BASELINE)

    @contextmanager
    def physical_fixture(self, root):
        with ExitStack() as stack:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=self.directory)))
            synthetic = '2' * 64
            authorization = directory / 'fixture-only.json'
            BUILD.write(authorization, BUILD.canonical(dict(self.source.template(synthetic), approved=True)))
            auth = BUILD.digest(authorization.read_bytes())
            reference = self.apn.read_handoff(self.apn.SOURCE / 'handoff.json')
            original = self.source.ProtectedInstall
            controller = self.source.MAINT.controller
            state = directory / 'state' / synthetic
            fixture = SimpleNamespace(source=reference['boot'], old=reference['bundle'], auth=auth,
                                      state=state, calls=[], hook=None, authorization=authorization)

            def factory(*args):
                module = controller(*args)
                def physical(boot, bundle, execute, isolated):
                    self.assertEqual(module.BASE, state / 'physical')
                    self.assertEqual(module.REFERENCE, self.apn.SOURCE / 'handoff.json')
                    self.assertEqual(module.REFERENCE_HASH, BUILD.digest(module.REFERENCE.read_bytes()))
                    phase = 'isolated' if isolated else 'source'
                    self.assertEqual((state / (phase + '-attempt.json')).exists(), execute)
                    self.assertEqual((state / (phase + '-nv-before.json')).exists(), execute)
                    if execute:
                        with self.assertRaises(BlockingIOError), self.source.MAINT.window_lock(state):
                            self.fail('window lock released before reset boundary')
                    fixture.calls.append((phase, execute))
                    if fixture.hook:
                        fixture.hook(execute)
                    return {'preflight': 'passed', 'isolated': isolated, 'reset_sent': execute}
                module.run = physical
                return module

            def handoff(isolated, execute=False, boot=None, bundle=None):
                return self.source.handoff(synthetic, boot or (BOOT if isolated else fixture.source),
                                           bundle or (RELEASE.CANDIDATE if isolated else fixture.old),
                                           authorization, auth, isolated=isolated, execute=execute)

            def witness():
                proof = PROOFS.MaintenanceTests()
                proof.release = self.apn
                proof.identity = {'window': synthetic}
                proof.reference = reference
                proof.proof(directory, auth)
                state.chmod(0o700)
                (state / 'window.lock').touch(mode=0o600)

            fixture.handoff = handoff
            fixture.witness = witness
            fixture.install = lambda rollback=False: self.source.operate(synthetic, BOOT, authorization, auth, rollback)
            fixture.transaction = original(self.apn, synthetic, BOOT, BASE.ColdFilesTests().proof, root=root)
            stack.enter_context(patch.dict(os.environ, {}, clear=True))
            stack.enter_context(patch.object(self.source, 'STATE', directory / 'state'))
            stack.enter_context(patch.object(self.source, 'verify', return_value=self.apn))
            stack.enter_context(patch.object(self.source, 'ProtectedInstall', side_effect=lambda *args: original(*args, root=root)))
            stack.enter_context(patch.object(self.source.MAINT, 'identity'))
            stack.enter_context(patch.object(self.source.MAINT, 'source_gate'))
            fixture.nv = stack.enter_context(patch.object(self.source.MAINT, 'NvPolicy')).return_value
            fixture.nv.baseline = {'synthetic': {'readonly': True}}
            stack.enter_context(patch.object(self.source.MAINT, 'controller', side_effect=factory))
            fixture.protector = stack.enter_context(patch.object(self.source, 'establish_readonly'))
            scope = stack.enter_context(patch.object(self.source.GUARD, 'InactiveSpeechGuard'))
            scope.return_value.__enter__.return_value.side_effect = BASE.ColdFilesTests().proof
            yield fixture

    def test_source_fresh_approval_preflight_and_consumed_failed_attempt(self):
        with self.original() as root, self.physical_fixture(root) as fixture:
            for isolated, boot, bundle in ((False, BOOT, fixture.old), (False, fixture.source, RELEASE.CANDIDATE),
                                          (True, fixture.source, RELEASE.CANDIDATE), (True, BOOT, fixture.old)):
                with self.assertRaisesRegex(ValueError, 'incorrect boot or bundle'):
                    fixture.handoff(isolated, True, boot, bundle)
            self.assertFalse(fixture.calls)
            self.assertFalse(fixture.handoff(False)['reset_sent'])
            self.assertFalse(fixture.state.exists())
            def fail(execute):
                if execute:
                    raise OSError('synthetic reset failure')
            fixture.hook = fail
            with self.assertRaisesRegex(OSError, 'synthetic reset failure'):
                fixture.handoff(False, True)
            with self.assertRaisesRegex(ValueError, 'no replay'):
                fixture.handoff(False, True)
            with self.assertRaises((FileNotFoundError, ValueError)):
                fixture.handoff(True, True)
            self.assertEqual(fixture.calls, [('source', False), ('source', False), ('source', True)])
            fixture.protector.assert_not_called()

    def test_isolated_requires_real_speech_files_and_consumes_once(self):
        with self.original() as root, self.physical_fixture(root) as fixture:
            fixture.witness()
            with self.assertRaises(ValueError):
                fixture.handoff(True, True)
            self.assertFalse(fixture.calls)
            self.assertEqual(fixture.install()['phase'], 'installed-inactive')
            with self.assertRaisesRegex(ValueError, 'another maintenance boot'):
                fixture.handoff(True, True, str(uuid.uuid4()))
            self.assertFalse(fixture.handoff(True)['reset_sent'])
            with fixture.transaction.installed(), self.assertRaises(BlockingIOError):
                fixture.handoff(True, True)
            self.assertTrue(fixture.handoff(True, True)['reset_sent'])
            with self.assertRaisesRegex(ValueError, 'no replay'):
                fixture.handoff(True, True)
            with self.assertRaisesRegex(ValueError, 'already claimed'):
                fixture.install(True)
            self.assertEqual(fixture.calls, [('isolated', False), ('isolated', False), ('isolated', True)])
            fixture.protector.assert_called_once()

    def test_isolated_rechecks_installed_assets_after_preflight_and_rejects_rollback(self):
        with self.original() as root, self.physical_fixture(root) as fixture:
            fixture.witness()
            fixture.install()
            target = fixture.transaction.target(BUILD.PLUGIN)
            original = root / 'saved-plugin'
            def change(execute):
                self.assertFalse(execute)
                target.rename(original)
                BUILD.write(target, b'not the approved plugin')
            fixture.hook = change
            with self.assertRaisesRegex(ValueError, 'unknown speech file exchange'):
                fixture.handoff(True, True)
            self.assertFalse((fixture.state / 'isolated-attempt.json').exists())
            original.replace(target)
            fixture.hook = None
            self.assertEqual(fixture.install(True)['phase'], 'restored')
            with self.assertRaisesRegex(ValueError, 'not the installed speech transaction'):
                fixture.handoff(True, True)
            self.assertEqual(fixture.calls, [('isolated', False)])

    def test_revoked_approval_and_nv_drift_prevent_source_handoff(self):
        with self.original() as root, self.physical_fixture(root) as fixture:
            fixture.nv.check.side_effect = ValueError('NV drift')
            with self.assertRaisesRegex(ValueError, 'NV drift'):
                fixture.handoff(False, True)
            fixture.nv.check.side_effect = None
            fixture.hook = lambda execute: fixture.authorization.unlink()
            with self.assertRaises((FileNotFoundError, ValueError)):
                fixture.handoff(False, True)
            self.assertEqual(fixture.calls, [('source', False), ('source', False)])
            self.assertFalse((fixture.state / 'source-attempt.json').exists())

    def test_real_entrypoint_requires_source_proof_and_pins_boot_until_second_handoff(self):
        with self.original() as root, tempfile.TemporaryDirectory(dir=self.directory) as temp:
            directory = Path(temp)
            synthetic = '1' * 64
            candidate = directory / 'fixture-only.json'
            BUILD.write(candidate, BUILD.canonical(dict(RELEASE.template(synthetic), approved=True)))
            auth = BUILD.digest(candidate.read_bytes())
            proof = PROOFS.MaintenanceTests()
            proof.release = self.apn
            proof.identity = {'window': synthetic}
            proof.reference = self.apn.read_handoff(self.apn.SOURCE / 'handoff.json')
            state, physical = proof.proof(directory, auth)
            state.chmod(0o700)
            guard = BASE.ColdFilesTests().proof
            original = RELEASE.ProtectedInstall
            def transaction(*args):
                return original(*args, root=root)
            def run(boot=BOOT, rollback=False):
                return RELEASE.operate(synthetic, boot, candidate, auth, rollback)
            with patch.dict(os.environ, {}, clear=True), patch.object(RELEASE, 'STATE', directory / 'state'), \
                    patch.object(RELEASE, 'verify', return_value=self.apn), patch.object(RELEASE.MAINT, 'NvPolicy'), \
                    patch.object(RELEASE, 'establish_readonly') as protector, \
                    patch.object(RELEASE.GUARD, 'InactiveSpeechGuard') as scope, \
                    patch.object(RELEASE, 'ProtectedInstall', side_effect=transaction):
                scope.return_value.__enter__.return_value.side_effect = guard
                failure = physical / 'failure.json'
                failure.touch(mode=0o600)
                with self.assertRaisesRegex(ValueError, 'failed source physical'):
                    run()
                protector.assert_not_called()
                failure.unlink()
                self.assertEqual(run()['phase'], 'installed-inactive')
                with self.assertRaisesRegex(ValueError, 'different isolated boot'):
                    run(str(uuid.uuid4()))
                self.assertEqual(run(rollback=True)['phase'], 'restored')
                (state / 'isolated-attempt.json').touch(mode=0o600)
                with self.assertRaisesRegex(ValueError, 'already claimed'):
                    run(rollback=True)
                protector.assert_called_once()


if __name__ == '__main__':
    unittest.main()
