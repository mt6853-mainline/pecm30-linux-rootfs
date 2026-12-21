#!/usr/bin/env python3
"""Run the 13 cold package scenarios plus v23 pin/handoff tests on synthetic local roots."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid


sys.dont_write_bytecode = True
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC_BOOT = '11111111-2222-4333-8444-555555555555'


def load(path):
    specification = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


BUILD = load(ROOT / 'scripts/build-pecm30-ims-v23-cold-package.py')
RELEASE = BUILD.RELEASE
CORE = RELEASE.CORE
RELEASE.verify_predecessor(BUILD.BASE)
INSTALL = load(BUILD.BASE / 'install-pecm30-ims-cold.py')
BASE_TESTS = load(ROOT / 'scripts/test-pecm30-ims-cold-package.py')
BASE_TESTS.BUILD = BUILD
BASE_TESTS.RELEASE = RELEASE
BASE_TESTS.CORE = CORE
BASE_TESTS.INSTALL = INSTALL


def fixture_handoff():
    """Synthetic provider/starttime values for tests, never an authoritative device handoff."""
    inodes = dict(zip(('pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                       'pecm30_scp_logger', 'pecm30_scp_sensor_event'), range(10001, 10007)))
    binding = f'{RELEASE.OLD_BOOT}:{CORE.SERIAL}:10001:10002:1'
    transaction = '22222222-3333-4444-8555-666666666666'
    return {'schema': RELEASE.HANDOFF_SCHEMA, 'version': 2, 'serial': CORE.SERIAL, 'boot': RELEASE.OLD_BOOT,
            'kernel': RELEASE.KERNEL, 'bundle': RELEASE.BASELINE, 'plugin': RELEASE.OLD_PLUGIN,
            'worker': RELEASE.OLD_WORKER, 'mux': RELEASE.OLD_MUX,
            'MM': {'pid': 4371, 'starttime': 5001}, 'MUX': {'pid': 2684, 'starttime': 4001},
            'module_inodes': inodes, 'generation': 1,
            'intents': {'configuration': f'PECM30-IMS-CONTROL2\n{binding}\n4371\n5001\n0\n1\n{transaction}\n0\n',
                        'notification': f'PECM30-IMS-NOTIFY2\n{binding}\n4371\n5001\n0\n1\n{transaction}\n0\n'},
            'IMS_configuration': 'faulted-after-EIMSCFG-accepted', 'calls': [], 'bearers': [], 'ordinary_data': False}


class V23ColdPackageTests(BASE_TESTS.ColdPackageTests):
    @classmethod
    def setUpClass(cls):
        BUILD.OUTPUT.mkdir(mode=0o700, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix='offline-test-', dir=BUILD.OUTPUT)
        cls.directory = Path(cls.temporary.name)
        cls.source = cls.directory / 'fixture-package'
        cls.handoff = cls.directory / 'synthetic-handoff.json'
        cls.reference = fixture_handoff()
        CORE.save(cls.handoff, cls.reference)
        cls.identity = BUILD.build(cls.source, cls.handoff)

    @contextlib.contextmanager
    def transaction(self, checkpoint=None):
        with tempfile.TemporaryDirectory(prefix='inactive-root-', dir=self.directory) as directory:
            root = Path(directory)
            base = root / CORE.BASE.lstrip('/')
            shutil.copytree(BUILD.BASE / 'bundle', base)
            shutil.copytree(BUILD.BASE / 'install', root, dirs_exist_ok=True)
            (root / RELEASE.WORKER.lstrip('/')).chmod(0o644)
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

    def test_complete_package_preserves_kernel_assets_and_extends_exact_worker_inventory(self):
        package = RELEASE.verify_package(self.source, self.identity['package'])
        before = CORE.read_json(self.source / 'accepted-bundle.json')
        after = CORE.read_json(self.source / 'bundle/bundle.json')
        self.assertEqual(before['files'], after['files'])
        self.assertEqual(before['ims_control'], after['ims_control'])
        self.assertEqual(set(before['installed_files']), set(after['installed_files']))
        changed = {name for name in before['installed_files'] if before['installed_files'][name] != after['installed_files'][name]}
        self.assertEqual(changed, {CORE.PLUGIN, RELEASE.MUX})
        self.assertEqual(package['old_installed'], CORE.read_json(BUILD.BASE / 'cold-package.json')['installed'])
        self.assertEqual(set(package['installed']), set(RELEASE.TARGETS))
        self.assertEqual(package['installed'][CORE.PLUGIN], RELEASE.NEW_PLUGIN)
        self.assertEqual(package['installed'][RELEASE.MUX], RELEASE.NEW_MUX)
        self.assertEqual(package['installed'][RELEASE.WORKER], RELEASE.OLD_WORKER)
        self.assertEqual(CORE.read_json(self.source / 'handoff.json'), self.reference)
        for name in ('pecm30-ims-release.py', 'install-pecm30-ims-cold.py'):
            self.assertEqual((self.source / name).read_bytes(), (BUILD.BASE / name).read_bytes())
        self.assertEqual((self.source / 'pecm30-ims-cold-release.py').read_bytes(),
                         (ROOT / 'scripts/pecm30-ims-v23-cold-release.py').read_bytes())
        self.assertFalse(package['profile']['business_validated'])

    def test_quiet_relabel_wrong_owner_or_different_transaction_cannot_replace_archived_fault(self):
        for name in ('configuration', 'notification'):
            for index, replacement in enumerate(('PECM30-IMS-LEGACY1', 'wrong-binding', '9999', '5002', '1', '0',
                                                  '33333333-4444-4555-8666-777777777777', '1')):
                with self.subTest(name=name, field=index):
                    reference = copy.deepcopy(self.reference)
                    fields = reference['intents'][name].splitlines()
                    fields[index] = replacement
                    reference['intents'][name] = '\n'.join(fields) + '\n'
                    with self.assertRaises(ValueError):
                        RELEASE.verify_handoff(reference)
        for transform in (lambda value: value.rstrip('\n'), lambda value: value.replace('\n', '\r\n'),
                          lambda value: value + '\n', lambda value: value.replace('\n0\n1\n', '\n00\n1\n')):
            reference = copy.deepcopy(self.reference)
            reference['intents']['notification'] = transform(reference['intents']['notification'])
            with self.assertRaises(ValueError):
                RELEASE.verify_handoff(reference)

    def test_busy_zero_pair_remains_faulted_and_cannot_claim_quiet_or_engine_off(self):
        self.assertEqual(RELEASE.verify_handoff(self.reference), self.reference)
        for name in ('configuration', 'notification'):
            self.assertEqual(self.reference['intents'][name].splitlines()[-1], '0')
        for key in ('quiet', 'engine_off', 'engine-off-proved', 'MD_cold_witness_proven'):
            reference = copy.deepcopy(self.reference)
            reference[key] = True
            with self.assertRaises(ValueError):
                RELEASE.verify_handoff(reference)

    def test_handoff_schema_identity_and_all_six_providers_are_required(self):
        cases = [('version', 1), ('version', True), ('schema', 'pecm30-ims-v19-handoff'),
                 ('boot', 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'), ('kernel', 'different-kernel'),
                 ('plugin', RELEASE.NEW_PLUGIN), ('worker', '0' * 64), ('mux', RELEASE.NEW_MUX),
                 ('generation', True), ('generation', 0), ('generation', '1'), ('ordinary_data', 0),
                 ('ordinary_data', True), ('calls', ['/call/1']), ('bearers', ['/bearer/1']),
                 ('IMS_configuration', 'faulted-before-configuration'), ('IMS_configuration', 'quiet'),
                 ('MM', {'pid': 4372, 'starttime': 5001}), ('MM', {'pid': 4371, 'starttime': True}),
                 ('MUX', {'pid': 2685, 'starttime': 4001}), ('MUX', {'pid': 2684, 'starttime': 0})]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                reference = copy.deepcopy(self.reference)
                reference[key] = value
                with self.assertRaises(ValueError):
                    RELEASE.verify_handoff(reference)
        for name in self.reference['module_inodes']:
            reference = copy.deepcopy(self.reference)
            del reference['module_inodes'][name]
            with self.assertRaises(ValueError):
                RELEASE.verify_handoff(reference)
        reference = copy.deepcopy(self.reference)
        reference['module_inodes']['n_gsm'] = True
        with self.assertRaises(ValueError):
            RELEASE.verify_handoff(reference)
        with self.assertRaises(ValueError):
            RELEASE.verify_handoff(CORE.read_json(BUILD.BASE / 'handoff.json'))

    def test_handoff_file_must_be_explicit_private_unique_and_not_a_symlink(self):
        for scenario in ('missing', 'public', 'symlink', 'hardlink', 'duplicate-json'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                handoff = Path(directory) / 'handoff.json'
                CORE.save(handoff, self.reference)
                if scenario == 'missing':
                    handoff.unlink()
                elif scenario == 'public':
                    handoff.chmod(0o644)
                elif scenario == 'symlink':
                    handoff.unlink()
                    handoff.symlink_to(self.handoff)
                elif scenario == 'hardlink':
                    os.link(handoff, Path(directory) / 'second-link')
                else:
                    handoff.write_text(handoff.read_text().replace('"version": 2', '"version": 2, "version": 2'))
                output = Path(directory) / 'refused-package'
                with self.assertRaises((ValueError, FileNotFoundError)):
                    BUILD.build(output, handoff)
                self.assertFalse(output.exists())
        with self.assertRaises(TypeError):
            BUILD.build(self.directory / 'no-implicit-handoff')
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/build-pecm30-ims-v23-cold-package.py'),
                                 '--output', str(self.directory / 'no-handoff')], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--handoff', result.stderr)

    @contextlib.contextmanager
    def package_copy(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            source = Path(directory) / 'package'
            shutil.copytree(self.source, source)
            yield source

    @staticmethod
    def reseal(source):
        package = CORE.read_json(source / 'cold-package.json')
        package['files'] = {name: CORE.digest(source / name) for name in package['files']}
        package['candidate'] = CORE.digest(source / 'bundle/bundle.json')
        CORE.save(source / 'cold-package.json', package)
        return CORE.digest(source / 'cold-package.json')

    def test_rehashed_payload_tampering_still_cannot_change_preserved_assets_or_pins(self):
        names = ('pecm30-ims-release.py', 'install-pecm30-ims-cold.py', 'bundle/pecm30-radio-boot.py',
                 'bundle/assets/pins.json', 'install/' + RELEASE.WORKER.lstrip('/'),
                 'install/' + RELEASE.MUX.lstrip('/'), 'install/' + CORE.PLUGIN.lstrip('/'),
                 'install/' + CORE.RULE.lstrip('/'), 'install/' + CORE.HELPER.lstrip('/'),
                 'install/' + CORE.DROPIN.lstrip('/'), 'accepted-bundle.json', 'predecessor-cold-package.json')
        for name in names:
            with self.subTest(name=name), self.package_copy() as source:
                path = source / name
                path.write_bytes(path.read_bytes() + b'\n')
                expected = self.reseal(source)
                with self.assertRaises(ValueError):
                    RELEASE.verify_package(source, expected)

    def test_rehashed_metadata_cannot_allow_generic_updates_or_change_boot_profile(self):
        for scenario in ('old-installed', 'new-installed', 'profile', 'candidate-policy', 'candidate-inventory', 'native-policy', 'extra-file'):
            with self.subTest(scenario=scenario), self.package_copy() as source:
                package = CORE.read_json(source / 'cold-package.json')
                if scenario in ('old-installed', 'new-installed'):
                    package['old_installed' if scenario == 'old-installed' else 'installed'][RELEASE.WORKER] = '0' * 64
                elif scenario == 'profile':
                    package['profile']['activation'] = 'automatic'
                elif scenario.startswith('candidate-'):
                    candidate = CORE.read_json(source / 'bundle/bundle.json')
                    if scenario == 'candidate-policy':
                        candidate['ims_control']['business_validated'] = True
                    else:
                        del candidate['installed_files'][RELEASE.WORKER]
                    CORE.save(source / 'bundle/bundle.json', candidate)
                elif scenario == 'native-policy':
                    package['native_policy']['ims_registration_reports_prove_registration'] = True
                else:
                    CORE.save(source / 'unlisted.json', {'unexpected': True})
                CORE.save(source / 'cold-package.json', package)
                with self.assertRaises(ValueError):
                    RELEASE.verify_package(source, self.reseal(source))

    def test_every_native_capability_passive_report_and_unvalidated_flag_is_pinned(self):
        for name, value in RELEASE.NATIVE_POLICY.items():
            with self.subTest(name=name), self.package_copy() as source:
                native = CORE.read_json(source / 'native-source-manifest.json')
                self.assertEqual(native[name], value)
                native[name] = not value if type(value) is bool else 'changed-policy'
                CORE.save(source / 'native-source-manifest.json', native)
                with self.assertRaises(ValueError):
                    RELEASE.verify_package(source, self.reseal(source))

    def test_copied_cli_rejects_each_dependency_before_executing_its_code(self):
        for name in ('pecm30-ims-cold-release.py', 'pecm30-ims-release.py', 'install-pecm30-ims-cold.py'):
            with self.subTest(name=name), self.package_copy() as source:
                marker = source.parent / 'dependency-executed'
                path = source / name
                code = f'\nfrom pathlib import Path\nPath({str(marker)!r}).write_text("executed")\n'
                path.write_bytes(path.read_bytes() + code.encode())
                result = subprocess.run([sys.executable, '-B', str(source / 'install-pecm30-ims-cold.py'),
                                         '--check-package', '--expect-package-sha256', self.identity['package']],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('dependency mismatch before import', result.stderr)
                self.assertFalse(marker.exists())
        with self.package_copy() as source:
            marker = source.parent / 'core-executed'
            core = source / 'pecm30-ims-release.py'
            core.write_text(f'from pathlib import Path\nPath({str(marker)!r}).write_text("executed")\n')
            expected = self.reseal(source)
            result = subprocess.run([sys.executable, '-B', str(source / 'install-pecm30-ims-cold.py'),
                                     '--check-package', '--expect-package-sha256', expected], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('pinned v23 core dependency mismatch before import', result.stderr)
            self.assertFalse(marker.exists())

    def test_package_and_handoff_digest_tampering_are_rejected(self):
        with self.package_copy() as source:
            (source / 'cold-package.json').write_bytes((source / 'cold-package.json').read_bytes() + b'\n')
            with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
                RELEASE.verify_package(source, self.identity['package'])
        with self.package_copy() as source:
            reference = CORE.read_json(source / 'handoff.json')
            reference['intents']['notification'] = reference['intents']['notification'].replace('\n0\n1\n', '\n1\n1\n')
            CORE.save(source / 'handoff.json', reference)
            with self.assertRaises(ValueError):
                RELEASE.verify_package(source, self.identity['package'])
            with self.assertRaises(ValueError):
                RELEASE.verify_package(source, self.reseal(source))

    def test_builder_rejects_wrong_predecessor_or_native_before_creating_package(self):
        for component in ('predecessor', 'native'):
            with self.subTest(component=component), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                source = Path(directory) / component
                original = BUILD.BASE if component == 'predecessor' else BUILD.NATIVE
                shutil.copytree(original, source)
                manifest = source / ('cold-package.json' if component == 'predecessor' else 'source-manifest.json')
                manifest.write_bytes(manifest.read_bytes() + b'\n')
                output = Path(directory) / 'refused'
                with patch.object(BUILD, 'BASE' if component == 'predecessor' else 'NATIVE', source), self.assertRaises(ValueError):
                    BUILD.build(output, self.handoff)
                self.assertFalse(output.exists())

    def test_builder_refuses_output_escape_reuse_and_symlinked_parents(self):
        for output in (ROOT / 'out/forbidden-v23-package', BUILD.OUTPUT / '..' / 'escape', self.source):
            with self.subTest(output=output), self.assertRaises(ValueError):
                BUILD.build(output, self.handoff)
        link = self.directory / 'alias'
        link.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(ValueError):
            BUILD.build(link / 'refused', self.handoff)
        self.assertFalse((self.directory / 'refused').exists())

    def test_apply_exception_restores_the_exact_six_v22_files_and_bundle(self):
        for boundary in ('installed:' + CORE.PLUGIN, 'installed:' + RELEASE.MUX, 'exchanged'):
            with self.subTest(boundary=boundary), self.transaction() as (engine, root):
                def checkpoint(phase):
                    if phase == boundary:
                        raise RuntimeError('synthetic interrupted apply')
                engine.checkpoint = checkpoint
                with self.assertRaisesRegex(RuntimeError, 'interrupted apply'):
                    self.operate(engine, root)
                engine.verify(False)
                self.assertEqual((engine.base / 'bundle.json').read_bytes(), (BUILD.BASE / 'bundle/bundle.json').read_bytes())
                self.assertEqual(engine.journal()['phase'], 'restored-inactive')
                for name in RELEASE.TARGETS:
                    self.assertEqual(engine.target(name).read_bytes(), (BUILD.BASE / 'install' / name.lstrip('/')).read_bytes())

    def test_additional_fresh_boot_gates_refuse_every_provider_runtime_and_mask_duplicate(self):
        scenarios = [('provider', name) for name in INSTALL.PROVIDERS]
        scenarios += [('runtime', name) for name in ('pecm30-ims-control', 'pecm30-ims-notification', 'pecm30-ereg', 'pecm30-gsm-mux')]
        scenarios += [('duplicate-mask', ''), ('duplicate-serial', ''), ('duplicate-radio', ''), ('data-device', ''), ('not-root', '')]
        for scenario, name in scenarios:
            with self.subTest(scenario=scenario, name=name), self.transaction() as (engine, root):
                if scenario == 'provider':
                    (root / 'sys/module' / name).mkdir()
                elif scenario == 'runtime':
                    (root / 'run' / name).mkdir()
                elif scenario == 'data-device':
                    (root / 'sys/class/net/ccmni0').mkdir(parents=True)
                elif scenario.startswith('duplicate-'):
                    suffix = {'duplicate-mask': 'systemd.mask=ModemManager.service',
                              'duplicate-serial': 'oplusboot.serialno=' + CORE.SERIAL,
                              'duplicate-radio': 'pecm30.radio=1'}[scenario]
                    cmdline = root / 'proc/cmdline'
                    cmdline.write_text(cmdline.read_text() + ' ' + suffix)
                with patch.object(INSTALL.os, 'geteuid', return_value=1000 if scenario == 'not-root' else 0), self.assertRaises(ValueError):
                    INSTALL.inactive_boot(self.reference, DIAGNOSTIC_BOOT, root=root, run=self.runner, kernel=self.reference['kernel'])
                self.assertFalse(engine.state.exists())
                engine.verify(False)

    def test_orphan_prepared_journal_cannot_bypass_the_shared_head(self):
        with self.transaction() as (engine, root):
            engine.prepare(self.guard(root))
            with self.assertRaisesRegex(ValueError, 'does not own'):
                self.operate(engine, root, rollback=True)
            with self.assertRaisesRegex(ValueError, 'no longer owns'):
                self.operate(engine, root)
            engine.verify(False)
            self.assertEqual(engine.journal()['phase'], 'prepared')

    def test_v22_head_transitions_under_the_same_lock_without_rewriting_its_journal(self):
        previous_release = load(BUILD.BASE / 'pecm30-ims-cold-release.py')
        with self.transaction() as (engine, root):
            previous_state = engine.state.parent / str(uuid.uuid4())
            previous_state.mkdir(mode=0o700)
            CORE.save(previous_state / 'journal.json', {
                'version': 1, 'package': RELEASE.OLD_PACKAGE, 'phase': 'installed-inactive', 'mask': None,
                'runtime': {'source_boot': CORE.read_json(BUILD.BASE / 'handoff.json')['boot']},
                'modes': {name: 0o644 for name in RELEASE.TARGETS}})
            previous = previous_release.ColdFileTransaction(BUILD.BASE, RELEASE.OLD_PACKAGE, previous_state, root=root)
            previous_journal = (previous_state / 'journal.json').read_bytes()
            CORE.save(engine.state.parent / 'active.json', {'transaction': previous_state.name, 'package': RELEASE.OLD_PACKAGE})
            with previous.lock(global_scope=True), self.assertRaises(BlockingIOError):
                self.operate(engine, root)
            self.operate(engine, root)
            engine.verify(True)
            self.assertEqual(CORE.read_json(engine.state.parent / 'active.json'),
                             {'transaction': engine.state.name, 'package': self.identity['package']})
            with self.assertRaisesRegex(ValueError, 'does not own'):
                INSTALL.operate(previous_release, previous, DIAGNOSTIC_BOOT, rollback=True, guard=lambda: self.guard(root))
            self.operate(engine, root, rollback=True)
            engine.verify(False)
            self.assertEqual((previous_state / 'journal.json').read_bytes(), previous_journal)

    def test_process_exit_at_each_apply_boundary_can_resume_under_the_same_journal(self):
        for boundary in [*('installed:' + name for name in RELEASE.TARGETS), 'exchanged', 'applied']:
            with self.subTest(boundary=boundary), self.transaction() as (engine, root):
                engine.prepare(self.guard(root))
                CORE.save(engine.state.parent / 'active.json', {'transaction': engine.state.name, 'package': engine.package_hash})
                child = os.fork()
                if child == 0:
                    engine.checkpoint = lambda phase: os._exit(79) if phase == boundary else None
                    record = engine.record
                    def record_then_exit(**values):
                        record(**values)
                        if values.get('phase') == boundary:
                            os._exit(79)
                    engine.record = record_then_exit
                    with engine.lock():
                        engine.apply()
                    os._exit(1)
                child_pid, status = os.waitpid(child, 0)
                self.assertEqual(child_pid, child)
                self.assertTrue(os.WIFEXITED(status))
                self.assertEqual(os.WEXITSTATUS(status), 79)
                replacement = RELEASE.ColdFileTransaction(self.source, self.identity['package'], engine.state, root=root)
                self.operate(replacement, root)
                replacement.verify(True)
                self.assertEqual(replacement.journal()['phase'], 'installed-inactive')
                self.operate(replacement, root, rollback=True)
                replacement.verify(False)


if __name__ == '__main__':
    unittest.main()
