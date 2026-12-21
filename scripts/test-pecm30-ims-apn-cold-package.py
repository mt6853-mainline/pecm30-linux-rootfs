#!/usr/bin/env python3
"""Exercise paired cold deployment and retained NV protection on synthetic host roots only."""

import contextlib
import ast
import copy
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
from unittest import mock
import uuid


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC_BOOT = '11111111-2222-4333-8444-555555555555'


def load(path):
    specification = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


BUILD = load(ROOT / 'scripts/build-pecm30-ims-apn-cold-package.py')
RELEASE = BUILD.release()
CORE = RELEASE.CORE


def fixture_handoff():
    """Synthetic process and provider identities; not an authoritative phone observation."""
    providers = dict(zip(('pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                          'pecm30_scp_logger', 'pecm30_scp_sensor_event'), range(10001, 10007)))
    binding = f'{RELEASE.OLD_BOOT}:{CORE.SERIAL}:10001:10002:1'
    transaction = '22222222-3333-4444-8555-666666666666'
    return {'schema': 'pecm30-ims-v24-apn-pair-handoff-v1', 'version': 1, 'serial': CORE.SERIAL,
            'boot': RELEASE.OLD_BOOT, 'kernel': RELEASE.KERNEL, 'bundle': RELEASE.BASELINE,
            'plugin': RELEASE.OLD_PLUGIN, 'worker': RELEASE.OLD_WORKER, 'mux': RELEASE.MUX_SHA256,
            'ordinary_data': False, 'calls': [], 'bearers': [], 'IMS_configuration': 'faulted-after-activation-with-unproved-cleanup',
            'IMS_cached_control': {'configuration_accepted': False, 'engine_off_proved': False,
                                   'command_pending': False, 'durable_intent': True},
            'apn_intent_absent': True, 'module_inodes': providers, 'generation': 1,
            'MM': {'pid': 2799, 'starttime': 5001}, 'MUX': {'pid': 2773, 'starttime': 4001},
            'intents': {'configuration': f'PECM30-IMS-CONTROL2\n{binding}\n2799\n5001\n0\n1\n{transaction}\n0\n',
                        'notification': f'PECM30-IMS-NOTIFY2\n{binding}\n2799\n5001\n0\n1\n{transaction}\n0\n',
                        'EREG': f'PECM30-EREG1\n{binding}\n2799\n5001\n0\n5\n'},
            'nv_original': {name: {'size': size, 'sha256': digest, 'readonly': True}
                            for name, (size, digest) in RELEASE.NV.items()}}


class PairColdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='offline-', dir=BUILD.OUTPUT)
        cls.directory = Path(cls.temporary.name)
        cls.reference = fixture_handoff()
        cls.handoff = cls.directory / 'synthetic-handoff.json'
        CORE.save(cls.handoff, cls.reference)
        cls.source = cls.directory / 'package'
        cls.identity = BUILD.build(cls.source, cls.handoff)
        cls.installer = load(cls.source / 'install-pecm30-ims-cold.py')

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @contextlib.contextmanager
    def root(self):
        with tempfile.TemporaryDirectory(prefix='inactive-root-', dir=self.directory) as directory:
            root = Path(directory)
            shutil.copytree(BUILD.BASE / 'bundle', root / CORE.BASE.lstrip('/'))
            shutil.copytree(BUILD.BASE / 'install', root, dirs_exist_ok=True)
            boot = root / 'proc/sys/kernel/random/boot_id'
            boot.parent.mkdir(parents=True)
            boot.write_text(DIAGNOSTIC_BOOT + '\n')
            (root / 'proc/cmdline').write_text('androidboot.serialno=' + CORE.SERIAL + ' pecm30.radio=1 ' +
                                             ' '.join('systemd.mask=' + unit for unit in self.installer.UNITS))
            (root / 'proc/self').mkdir()
            (root / 'proc/self/mountinfo').write_text('1 0 0:1 / /run rw - tmpfs tmpfs rw\n')
            (root / 'sys/module').mkdir(parents=True)
            (root / 'run').mkdir()
            parent = root / self.installer.STATE_PARENT.relative_to('/')
            parent.mkdir(mode=0o700)
            state = parent / str(uuid.uuid4())
            yield root, state

    def guard(self, root, protect=None):
        def run(arguments):
            if arguments[0] == '/usr/bin/systemctl':
                return 'ActiveState=inactive\nMainPID=0'
            self.assertEqual(arguments[0], '/usr/bin/nmcli')
            return 'wifi:yes\ngsm:no'

        with mock.patch.object(self.installer.os, 'geteuid', return_value=0):
            return self.installer.inactive_boot(self.reference, DIAGNOSTIC_BOOT, root=root, run=run,
                kernel=RELEASE.KERNEL, protect_nv=protect or (lambda boot: {name: {'block_readonly': True} for name in RELEASE.NV}))

    def floor(self, root, state):
        self.installer.ensure_nv_floor(RELEASE, self.identity['package'], state, DIAGNOSTIC_BOOT,
                                        root=root, guard=lambda: self.guard(root))

    def pair(self, root, state, checkpoint=None):
        return RELEASE.ColdFileTransaction(self.source, self.identity['package'], state, root=root, checkpoint=checkpoint)

    def test_package_contains_exact_pair_and_only_stage_guard_floor_changes(self):
        package = RELEASE.verify_package(self.source, self.identity['package'])
        old = CORE.read_json(self.source / 'nv-floor/accepted-bundle.json')
        floor = CORE.read_json(self.source / 'accepted-bundle.json')
        candidate = CORE.read_json(self.source / 'bundle/bundle.json')
        self.assertEqual(set(package['installed']), {CORE.PLUGIN, RELEASE.WORKER})
        self.assertEqual(floor['installed_files'], old['installed_files'])
        changed = {name for name in old['files'] if old['files'][name] != floor['files'][name]}
        self.assertEqual(changed, {'assets/pecm30-md-stage-start.py', 'assets/pins.json'})
        self.assertEqual(floor['files'], candidate['files'])
        self.assertEqual(candidate['installed_files'][RELEASE.MUX], RELEASE.MUX_SHA256)
        self.assertFalse(package['apn']['live_validated'])

    def test_full_install_and_rollback_keep_nv_floor_and_restore_exact_pair(self):
        with self.root() as (root, state):
            original_modes = {name: (root / name.lstrip('/')).stat().st_mode & 0o777 for name in RELEASE.TARGETS}
            self.floor(root, state)
            engine = self.pair(root, state)
            self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, guard=lambda: self.guard(root))
            engine.verify(True)
            self.assertEqual(engine.journal()['phase'], 'installed-inactive')
            self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, rollback=True, guard=lambda: self.guard(root))
            engine.verify(False)
            self.assertEqual(engine.journal()['phase'], 'restored-inactive')
            self.assertEqual(CORE.digest(engine.base / 'assets/pecm30-md-stage-start.py'), RELEASE.STAGE_SHA256)
            self.assertEqual(CORE.digest(engine.base / 'bundle.json'), self.identity['protected_baseline'])
            self.assertNotEqual(CORE.digest(engine.base / 'bundle.json'), RELEASE.BASELINE)
            for name, mode in original_modes.items():
                self.assertEqual((root / name.lstrip('/')).stat().st_mode & 0o777, mode)

    def test_pair_cannot_prepare_on_old_unprotected_bundle(self):
        with self.root() as (root, state):
            engine = self.pair(root, state)
            with self.assertRaises(ValueError):
                engine.prepare(self.guard(root))
            self.assertFalse(state.exists())

    def test_floor_does_not_replace_plugin_worker_or_runtime_and_cannot_revert(self):
        with self.root() as (root, state):
            self.floor(root, state)
            for name, expected in ((CORE.PLUGIN, RELEASE.OLD_PLUGIN), (RELEASE.WORKER, RELEASE.OLD_WORKER)):
                self.assertEqual(CORE.digest(root / name.lstrip('/')), expected)
            self.assertEqual(list((root / 'run').iterdir()), [])
            floor_state = state.with_name(str(uuid.uuid5(uuid.NAMESPACE_URL,
                'pecm30-nv-floor:' + self.identity['package'] + ':' + state.name)))
            engine = RELEASE.NvFloorTransaction(self.source / 'nv-floor', self.identity['package'], floor_state, root=root)
            with self.assertRaisesRegex(ValueError, 'cannot be removed'):
                engine.restore()

    def test_crash_at_each_pair_boundary_can_resume_or_restore_to_protected_baseline(self):
        boundaries = ['installed:' + name for name in RELEASE.TARGETS] + ['exchanged']
        for boundary in boundaries:
            for rollback in (False, True):
                with self.subTest(boundary=boundary, rollback=rollback), self.root() as (root, state):
                    self.floor(root, state)
                    def checkpoint(phase):
                        if phase == boundary:
                            raise InterruptedError('synthetic process boundary')
                    engine = self.pair(root, state, checkpoint)
                    engine.prepare(self.guard(root))
                    with self.assertRaises(InterruptedError):
                        engine.apply()
                    resumed = self.pair(root, state)
                    if rollback:
                        resumed.restore()
                    else:
                        resumed.apply()
                    resumed.verify(not rollback)
                    self.assertEqual(CORE.digest(resumed.base / 'assets/pecm30-md-stage-start.py'), RELEASE.STAGE_SHA256)

    def test_interrupted_rollback_can_resume_without_losing_nv_guard(self):
        boundaries = ['restored:' + name for name in RELEASE.TARGETS] + ['restored-bundle']
        for boundary in boundaries:
            with self.subTest(boundary=boundary), self.root() as (root, state):
                self.floor(root, state)
                engine = self.pair(root, state)
                engine.prepare(self.guard(root))
                engine.apply()
                def checkpoint(phase):
                    if phase == boundary:
                        raise InterruptedError('synthetic rollback boundary')
                engine.checkpoint = checkpoint
                with self.assertRaises(InterruptedError):
                    engine.restore()
                resumed = self.pair(root, state)
                resumed.restore()
                resumed.verify(False)
                self.assertEqual(CORE.digest(resumed.base / 'assets/pecm30-md-stage-start.py'), RELEASE.STAGE_SHA256)

    def test_real_floor_process_death_after_exchange_is_resumable(self):
        with self.root() as (root, state):
            child = os.fork()
            if child == 0:
                try:
                    original = CORE.exchange
                    def exchange(first, second):
                        original(first, second)
                        os._exit(73)
                    CORE.exchange = exchange
                    self.floor(root, state)
                except BaseException:
                    os._exit(74)
                os._exit(75)
            _, status = os.waitpid(child, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 73)
            self.floor(root, state)
            engine = self.pair(root, state)
            self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, guard=lambda: self.guard(root))
            engine.verify(True)

    def test_pair_operate_error_rolls_back_only_payload_not_nv_floor(self):
        with self.root() as (root, state):
            self.floor(root, state)
            count = [0]
            def checkpoint(phase):
                if phase == 'installed:' + CORE.PLUGIN and count[0] == 0:
                    count[0] += 1
                    raise OSError('synthetic file failure')
            engine = self.pair(root, state, checkpoint)
            with self.assertRaises(OSError):
                self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, guard=lambda: self.guard(root))
            engine.verify(False)
            self.assertEqual(engine.journal()['phase'], 'restored-inactive')
            self.assertEqual(CORE.digest(engine.base / 'assets/pecm30-md-stage-start.py'), RELEASE.STAGE_SHA256)

    def test_old_boot_providers_or_apn_intent_block_before_nv_callback(self):
        for kind in ('old-boot', 'provider', 'apn', 'dangling-apn'):
            with self.subTest(kind=kind), self.root() as (root, state):
                if kind == 'old-boot':
                    (root / 'proc/sys/kernel/random/boot_id').write_text(RELEASE.OLD_BOOT)
                elif kind == 'provider':
                    (root / 'sys/module/pecm30_md_resource_owner').mkdir()
                elif kind == 'apn':
                    (root / 'run/pecm30-apn').mkdir()
                else:
                    (root / 'run/pecm30-apn').symlink_to(root / 'absent')
                protect = mock.Mock()
                with self.assertRaises(ValueError):
                    self.guard(root, protect)
                protect.assert_not_called()
                self.assertFalse(state.exists())

    def test_nv_protection_failure_prevents_any_file_transaction(self):
        for result in ({}, {name: {'block_readonly': 1} for name in RELEASE.NV},
                       {name: {'block_readonly': name != 'nvram'} for name in RELEASE.NV}):
            with self.subTest(result=result), self.root() as (root, state):
                before = CORE.digest(root / CORE.BASE.lstrip('/') / 'bundle.json')
                with self.assertRaises(ValueError):
                    self.installer.ensure_nv_floor(RELEASE, self.identity['package'], state, DIAGNOSTIC_BOOT,
                        root=root, guard=lambda: self.guard(root, lambda boot: result))
                self.assertEqual(CORE.digest(root / CORE.BASE.lstrip('/') / 'bundle.json'), before)
                self.assertFalse(state.exists())

    def test_nv_callback_exception_does_not_start_install_or_modify_pair(self):
        with self.root() as (root, state):
            protect = mock.Mock(side_effect=OSError('synthetic BLKROGET failure'))
            with self.assertRaises(OSError):
                self.installer.ensure_nv_floor(RELEASE, self.identity['package'], state, DIAGNOSTIC_BOOT,
                    root=root, guard=lambda: self.guard(root, protect))
            self.assertEqual(CORE.digest(root / CORE.PLUGIN.lstrip('/')), RELEASE.OLD_PLUGIN)
            self.assertEqual(CORE.digest(root / RELEASE.WORKER.lstrip('/')), RELEASE.OLD_WORKER)

    def test_handoff_never_infers_quiet_from_busy_zero_and_requires_all_nv(self):
        for name, value in (('ordinary_data', 0), ('apn_intent_absent', 1), ('IMS_configuration', 'quiet'),
                            ('calls', ['/call/1']), ('nv_original', {}), ('generation', True)):
            handoff = copy.deepcopy(self.reference)
            handoff[name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                RELEASE.verify_handoff(handoff)
        for name in ('configuration', 'notification', 'EREG'):
            for transform in (lambda value: value.rstrip('\n'), lambda value: value + '\n',
                              lambda value: value.replace('\n', '\r\n'), lambda value: value.replace('\n2799\n', '\n9999\n')):
                handoff = copy.deepcopy(self.reference)
                handoff['intents'][name] = transform(handoff['intents'][name])
                with self.subTest(intent=name), self.assertRaises(ValueError):
                    RELEASE.verify_handoff(handoff)

    def test_repacked_payload_or_guard_tampering_is_rejected(self):
        mutations = [('installed', RELEASE.WORKER, RELEASE.OLD_WORKER),
                     ('installed', CORE.PLUGIN, RELEASE.OLD_PLUGIN),
                     ('protection', 'per_boot_revalidation', False), ('apn', 'live_validated', True)]
        for section, name, value in mutations:
            with self.subTest(section=section, name=name), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                source = Path(directory) / 'tampered'
                shutil.copytree(self.source, source)
                package = CORE.read_json(source / 'cold-package.json')
                package[section][name] = value
                CORE.save(source / 'cold-package.json', package)
                with self.assertRaises(ValueError):
                    RELEASE.verify_package(source, CORE.digest(source / 'cold-package.json'))

    def test_wrong_pair_backup_or_alien_worker_cannot_be_overwritten(self):
        with self.root() as (root, state):
            self.floor(root, state)
            engine = self.pair(root, state)
            engine.prepare(self.guard(root))
            engine.apply()
            backup = state / 'backup/1'
            backup.write_text('not the original worker')
            with self.assertRaises(ValueError):
                engine.restore()
            worker = root / RELEASE.WORKER.lstrip('/')
            worker.write_text('foreign owner')
            with self.assertRaises(ValueError):
                engine.restore()
            self.assertEqual(worker.read_text(), 'foreign owner')

    def test_default_and_check_package_cli_never_access_hardware(self):
        script = self.source / 'install-pecm30-ims-cold.py'
        for arguments in ([], ['--check-package', '--expect-package-sha256', self.identity['package']]):
            output = subprocess.check_output([sys.executable, str(script), *arguments], text=True)
            self.assertFalse(json.loads(output)['hardware_access'])
        process = subprocess.run([sys.executable, str(script), '--execute'], capture_output=True, text=True)
        self.assertNotEqual(process.returncode, 0)

    def test_pinned_inputs_cannot_be_changed_before_derivation(self):
        with self.assertRaises(ValueError):
            BUILD.derive_core(b'import os; os.abort()')
        with self.assertRaises(ValueError):
            BUILD.derive_installer(b'import os; os.abort()')
        accepted = (BUILD.BASE / 'bundle/assets/pecm30-md-stage-start.py').read_bytes()
        maintained = (ROOT / 'scripts/pecm30-md-stage-start.py').read_bytes()
        for original, donor in ((maintained, maintained), (accepted, b'not the reviewed NV guard')):
            with self.assertRaises(ValueError):
                BUILD.derive_stage(original, donor)

    def test_packaged_nv_guard_only_sets_readonly_and_never_enters_brom(self):
        packaged = load(self.source / 'pecm30-ims-cold-release.py')
        stage = packaged.load_nv_guard()
        fixture_module = load(ROOT / 'scripts/test-pecm30-nv-readonly-startup.py')
        with mock.patch.object(fixture_module, 'START', stage), fixture_module.nv_fixture() as fixture, \
                mock.patch.object(packaged, 'load_nv_guard', return_value=stage), \
                mock.patch.object(stage.BROM, 'probe') as probe:
            result = packaged.protect_original_nv(DIAGNOSTIC_BOOT)
            self.assertEqual(fixture.mutations, [(name, 1) for name in stage.NV_PARTITIONS])
            self.assertTrue(all(value['block_readonly'] for value in result.values()))
            probe.assert_not_called()

    def test_nv_guard_dependencies_are_pinned_before_any_import(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            source = Path(directory) / 'tampered'
            shutil.copytree(self.source, source)
            packaged = load(source / 'pecm30-ims-cold-release.py')
            path = source / 'nv-floor/bundle/assets/pins.json'
            pins = CORE.read_json(path)
            pins['pecm30-modem-bootinfo.py'] = '0' * 64
            CORE.save(path, pins)
            with mock.patch.object(packaged.importlib.util, 'spec_from_file_location') as imported:
                with self.assertRaises(ValueError):
                    packaged.protect_original_nv(DIAGNOSTIC_BOOT)
                imported.assert_not_called()

    def test_handoff_files_must_be_private_unique_and_canonical_json(self):
        for kind in ('public', 'symlink', 'hardlink', 'duplicate-json'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                path = Path(directory) / 'handoff.json'
                CORE.save(path, self.reference)
                if kind == 'public':
                    path.chmod(0o644)
                elif kind == 'symlink':
                    path.unlink()
                    path.symlink_to(self.handoff)
                elif kind == 'hardlink':
                    os.link(path, path.with_name('another-link'))
                else:
                    path.write_text(path.read_text().replace('"version": 1', '"version": 1, "version": 1'))
                with self.assertRaises(ValueError):
                    RELEASE.read_handoff(path)

    def test_boot_masks_serial_or_autoconnect_cannot_bypass_quiescence(self):
        for kind in ('mask', 'duplicate-serial', 'wrong-serial', 'kernel', 'autoconnect'):
            with self.subTest(kind=kind), self.root() as (root, state):
                path = root / 'proc/cmdline'
                if kind == 'mask':
                    path.write_text(path.read_text().replace('systemd.mask=ModemManager.service', ''))
                elif kind == 'duplicate-serial':
                    path.write_text(path.read_text() + ' oplusboot.serialno=' + CORE.SERIAL)
                elif kind == 'wrong-serial':
                    path.write_text(path.read_text().replace(CORE.SERIAL, 'other-device'))
                protect = mock.Mock()
                def run(arguments):
                    return 'ActiveState=inactive\nMainPID=0' if arguments[0].endswith('systemctl') else 'gsm:yes'
                with mock.patch.object(self.installer.os, 'geteuid', return_value=0), self.assertRaises(ValueError):
                    self.installer.inactive_boot(self.reference, DIAGNOSTIC_BOOT, root=root,
                        run=run if kind == 'autoconnect' else lambda arguments: 'ActiveState=inactive\nMainPID=0',
                        kernel='wrong' if kind == 'kernel' else RELEASE.KERNEL, protect_nv=protect)
                protect.assert_not_called()

    def test_other_deployment_head_prevents_rollback(self):
        with self.root() as (root, state):
            self.floor(root, state)
            engine = self.pair(root, state)
            self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, guard=lambda: self.guard(root))
            CORE.save(state.parent / 'active.json', {'transaction': str(uuid.uuid4()), 'package': '0' * 64})
            with self.assertRaises(ValueError):
                self.installer.operate(RELEASE, engine, DIAGNOSTIC_BOOT, rollback=True, guard=lambda: self.guard(root))
            engine.verify(True)

    def test_unlisted_files_and_symlinked_or_repacked_guard_are_rejected(self):
        for kind in ('extra', 'symlink', 'guard'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                source = Path(directory) / 'tampered'
                shutil.copytree(self.source, source)
                path = source / 'nv-floor/bundle/assets/pecm30-md-stage-start.py'
                if kind == 'extra':
                    (source / 'unlisted').touch()
                elif kind == 'symlink':
                    path.unlink()
                    path.symlink_to(self.source / 'nv-floor/bundle/assets/pecm30-md-stage-start.py')
                else:
                    path.write_text('raise RuntimeError("not the NV protector")\n')
                    package = CORE.read_json(source / 'cold-package.json')
                    package['files']['nv-floor/bundle/assets/pecm30-md-stage-start.py'] = CORE.digest(path)
                    CORE.save(source / 'cold-package.json', package)
                with self.assertRaises(ValueError):
                    RELEASE.verify_package(source, CORE.digest(source / 'cold-package.json'))

    def test_packaged_stage_preserves_resource_owner_and_accepts_real_pack_inventory(self):
        packaged = load(self.source / 'pecm30-ims-cold-release.py')
        stage = packaged.load_nv_guard()
        before = ast.parse((BUILD.BASE / 'bundle/assets/pecm30-md-stage-start.py').read_text())
        after = ast.parse((self.source / 'bundle/assets/pecm30-md-stage-start.py').read_text())
        before_functions = {node.name: ast.dump(node) for node in before.body if isinstance(node, ast.FunctionDef)}
        after_functions = {node.name: ast.dump(node) for node in after.body if isinstance(node, ast.FunctionDef)}
        for name, content in before_functions.items():
            if name not in ('start', 'main'):
                self.assertEqual(content, after_functions[name], name)
        self.assertIn('pecm30_md_resource_owner', stage.OWNERS)
        self.assertIn('pecm30-md-resource-owner.ko', stage.MODULES)
        self.assertIn('pecm30-source-policy.py', stage.FILES)
        def modinfo(arguments, **options):
            self.assertEqual(arguments[:2], ['modinfo', '-F'])
            return 'pecm30-md-resource-owner\n' if arguments[2] == 'depends' else RELEASE.KERNEL + ' SMP\n'
        with mock.patch.object(stage, 'protected'), \
                mock.patch.object(stage.subprocess, 'check_output', side_effect=modinfo), \
                mock.patch.object(stage.os, 'uname', return_value=SimpleNamespace(release=RELEASE.KERNEL)):
            pins = stage.verify_pack(self.source / 'bundle/assets')
        self.assertEqual(pins['pecm30-md-stage-start.py'], RELEASE.STAGE_SHA256)

    def test_packaged_start_nv_failure_prevents_brom_and_runtime(self):
        packaged = load(self.source / 'pecm30-ims-cold-release.py')
        stage = packaged.load_nv_guard()
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, \
                mock.patch.object(stage, 'preflight', return_value=(bytes(16), {})), \
                mock.patch.object(stage, 'protected'), \
                mock.patch.object(stage, 'protect_nv_partitions', side_effect=OSError('synthetic NV guard failure')), \
                mock.patch.object(stage.BROM, 'probe') as probe, \
                mock.patch.object(stage, 'run_runtime') as runtime, \
                mock.patch.object(stage.subprocess, 'run') as command:
            with self.assertRaises(OSError):
                stage.start(DIAGNOSTIC_BOOT, Path(directory))
            probe.assert_not_called()
            runtime.assert_not_called()
            self.assertEqual([call.args[0] for call in command.call_args_list], [['dmesg']])


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
