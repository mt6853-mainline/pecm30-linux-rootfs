#!/usr/bin/env python3
"""Host-only APN maintenance scope, once-only reset budget and NV read guards."""

from contextlib import ExitStack, contextmanager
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
from unittest.mock import MagicMock, patch


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC_BOOT = '11111111-2222-4333-8444-555555555555'


def load(path):
    specification = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


BUILD = load(ROOT / 'scripts/build-pecm30-ims-apn-maintenance.py')
CONTROL = load(ROOT / 'scripts/pecm30-ims-apn-maintenance.py')
BUILD.OUTPUT.mkdir(mode=0o700, exist_ok=True)


class MaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='offline-', dir=BUILD.OUTPUT)
        cls.directory = Path(cls.temporary.name)
        cls.source = cls.directory / 'window'
        cls.identity = BUILD.build(cls.source)
        cls.window, cls.release = CONTROL.verify_window(cls.source, cls.identity['window'])
        cls.reference = cls.release.read_handoff(cls.source / 'cold-package/handoff.json')

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def save(self, path, value):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.release.CORE.save(path, value)

    def authorization(self, directory, approved=True):
        path = directory / 'authorization.json'
        value = dict(self.identity['authorization_template'], approved=approved)
        self.save(path, value)
        return path, CONTROL.digest(path)

    @contextmanager
    def run_fixture(self, directory, failure=False):
        hardware = MagicMock()
        hardware.run.side_effect = lambda boot, bundle, execute=False, isolated=False: (
            (_ for _ in ()).throw(OSError('synthetic physical failure')) if execute and failure else
            {'preflight': 'passed', 'reset_sent': execute})
        nv = SimpleNamespace(baseline={'fixture': {'readonly': True}}, check=MagicMock())
        with ExitStack() as stack:
            stack.enter_context(patch.dict(CONTROL.os.environ,
                {name: value for name, value in os.environ.items() if not name.startswith(CONTROL.ROUTING_PREFIXES)}, clear=True))
            stack.enter_context(patch.object(CONTROL, 'SOURCE', self.source))
            stack.enter_context(patch.object(CONTROL, 'STATE', directory / 'state'))
            stack.enter_context(patch.object(CONTROL, 'identity'))
            stack.enter_context(patch.object(CONTROL, 'source_gate'))
            stack.enter_context(patch.object(CONTROL, 'isolated_gate'))
            stack.enter_context(patch.object(CONTROL, 'NvPolicy', return_value=nv))
            factory = stack.enter_context(patch.object(CONTROL, 'controller', return_value=hardware))
            yield hardware, factory

    def proof(self, directory, authorization_hash):
        state = directory / 'state' / self.identity['window']
        attempt = {'phase': 'source', 'boot': self.reference['boot'], 'window': self.identity['window'],
                   'package': CONTROL.PACKAGE, 'authorization': authorization_hash, 'automatic_retry': False}
        self.save(state / 'source-attempt.json', attempt)
        physical = state / 'physical' / ('handoff-' + self.reference['boot'] + '-v3')
        result = {'boot_id': self.reference['boot'], 'isolated': False, 'IMS_quiet_proven': False,
                  'ordinary_data': False, 'state': 'MD-off-SCP-reset-RTC-WDT-verified-before-one-reset',
                  'completed': ['prepare-RTC-fastboot-marker']}
        self.save(physical / 'result.json', result)
        owner = {'generation': '1', 'released_generation': '1', 'stage': '0', 'clock_enables': '0',
                 'rail_enables': '0', 'source_users': '0', 'refcnt': '0', 'pinned': 'N', 'client_ready': 'N',
                 'source_pending': 'N', 'source_awake': 'N', 'source_requests_on': '1', 'source_requests_off': '1'}
        registers = {'0x1000616c': 0, '0x10006300': 0, '0x10006398': 3, '0x10001228': 0x80,
                     '0x10001b90': 0x101004, '0x10006430': 0,
                     **{hex(base + offset): 0 for base in (0x10730000, 0x10740000) for offset in (0, 4)}}
        self.save(physical / 'physical-released.json', {'owner': owner, 'registers': registers})
        return state, physical

    def test_default_and_incomplete_execute_are_hardware_free(self):
        script = ROOT / 'scripts/pecm30-ims-apn-maintenance.py'
        result = subprocess.check_output([sys.executable, str(script)], text=True)
        self.assertFalse(json.loads(result)['hardware_access'])
        for arguments in (['--execute'], ['--execute', '--expect-boot-id', self.reference['boot'],
                          '--expect-bundle-sha256', self.reference['bundle'], '--expect-window-sha256', self.identity['window']]):
            with patch('sys.argv', [str(script), *arguments]), patch.object(CONTROL, 'run') as action:
                with self.assertRaises(SystemExit):
                    CONTROL.main()
                action.assert_not_called()

    def test_builder_never_creates_an_approved_authorization(self):
        self.assertIs(self.identity['authorization_template']['approved'], False)
        self.assertFalse((self.source / 'authorization.json').exists())
        self.assertEqual(self.window['scope']['boots'], 2)
        self.assertIs(self.window['scope']['ordinary_data'], False)

    def test_bad_window_or_dependency_fails_before_any_import(self):
        with patch.object(CONTROL, 'load') as imported:
            with self.assertRaises(ValueError):
                CONTROL.verify_window(self.source, '0' * 64)
            imported.assert_not_called()
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            source = Path(directory) / 'changed'
            shutil.copytree(self.source, source)
            (source / 'pecm30-ims-maintenance-reboot.py').write_text('raise RuntimeError("changed")\n')
            with patch.object(CONTROL, 'load') as imported:
                with self.assertRaises(ValueError):
                    CONTROL.verify_window(source, self.identity['window'])
                imported.assert_not_called()

    def test_authorization_is_exact_typed_private_and_window_bound(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            directory = Path(directory)
            path, expected = self.authorization(directory)
            CONTROL.approval(path, expected, self.identity['window'], self.reference)
            original = CONTROL.read_json(path)
            for name, value in (('approved', False), ('approved', 1), ('window', '0' * 64),
                                ('package', '0' * 64), ('source_boot', DIAGNOSTIC_BOOT)):
                changed = dict(original)
                changed[name] = value
                self.save(path, changed)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    CONTROL.approval(path, CONTROL.digest(path), self.identity['window'], self.reference)
            for name in CONTROL.SCOPE:
                changed = copy.deepcopy(original)
                changed['scope'][name] = not changed['scope'][name]
                self.save(path, changed)
                with self.subTest(scope=name), self.assertRaises(ValueError):
                    CONTROL.approval(path, CONTROL.digest(path), self.identity['window'], self.reference)
            self.save(path, original)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                CONTROL.approval(path, expected, self.identity['window'], self.reference)

    def test_missing_or_pending_approval_never_loads_physical_controller(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, self.run_fixture(Path(directory)) as (hardware, factory):
            directory = Path(directory)
            path, expected = self.authorization(directory, approved=False)
            for authorization, identity in ((None, None), (path, expected)):
                with self.assertRaises(ValueError):
                    CONTROL.run(self.reference['boot'], self.reference['bundle'], self.identity['window'],
                                execute=True, authorization=authorization, authorization_hash=identity)
            factory.assert_not_called()
            hardware.run.assert_not_called()

    def test_preflight_does_not_reserve_an_attempt_or_execute(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, self.run_fixture(Path(directory)) as (hardware, _):
            CONTROL.run(self.reference['boot'], self.reference['bundle'], self.identity['window'])
            self.assertEqual(hardware.run.call_count, 1)
            self.assertFalse(hardware.run.call_args.kwargs['execute'])
            self.assertFalse((Path(directory) / 'state').exists())

    def test_source_executes_once_and_consumed_budget_survives_physical_failure(self):
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(dir=self.directory) as directory, \
                    self.run_fixture(Path(directory), failure) as (hardware, _):
                directory = Path(directory)
                path, expected = self.authorization(directory)
                arguments = (self.reference['boot'], self.reference['bundle'], self.identity['window'])
                options = dict(execute=True, authorization=path, authorization_hash=expected)
                if failure:
                    with self.assertRaises(OSError):
                        CONTROL.run(*arguments, **options)
                else:
                    CONTROL.run(*arguments, **options)
                with self.assertRaises(FileExistsError):
                    CONTROL.run(*arguments, **options)
                self.assertEqual(sum(call.kwargs['execute'] for call in hardware.run.call_args_list), 1)
                attempt = CONTROL.read_json(directory / 'state' / self.identity['window'] / 'source-attempt.json')
                self.assertFalse(attempt['automatic_retry'])

    def test_wrong_phase_bundle_or_source_boot_never_loads_controller(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, self.run_fixture(Path(directory)) as (_, factory):
            for boot, bundle, isolated in ((self.reference['boot'], self.identity['candidate_bundle'], False),
                                          (self.reference['boot'], self.identity['candidate_bundle'], True),
                                          (DIAGNOSTIC_BOOT, self.reference['bundle'], False)):
                with self.subTest(boot=boot, isolated=isolated), self.assertRaises(ValueError):
                    CONTROL.run(boot, bundle, self.identity['window'], isolated=isolated)
            factory.assert_not_called()

    def test_isolated_requires_exact_source_proof_and_cannot_take_third_boot(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, self.run_fixture(Path(directory)) as (hardware, _):
            directory = Path(directory)
            path, expected = self.authorization(directory)
            options = dict(execute=True, isolated=True, authorization=path, authorization_hash=expected)
            with self.assertRaises(FileNotFoundError):
                CONTROL.run(DIAGNOSTIC_BOOT, self.identity['candidate_bundle'], self.identity['window'], **options)
            hardware.run.assert_not_called()
            self.proof(directory, expected)
            CONTROL.run(DIAGNOSTIC_BOOT, self.identity['candidate_bundle'], self.identity['window'], **options)
            with self.assertRaises(FileExistsError):
                CONTROL.run('22222222-3333-4444-8555-666666666666', self.identity['candidate_bundle'], self.identity['window'], **options)
            self.assertEqual(sum(call.kwargs['execute'] for call in hardware.run.call_args_list), 1)

    def test_source_physical_proof_rejects_faults_or_incomplete_release(self):
        for kind in ('valid', 'failure', 'no-reset', 'IMS-quiet', 'MD-on', 'SCP-on', 'pinned', 'unbalanced', 'wrong-authorization'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                state, physical = self.proof(Path(directory), 'f' * 64)
                if kind == 'failure':
                    self.save(physical / 'failure.json', {'error': 'failed'})
                if kind in ('no-reset', 'IMS-quiet'):
                    result = CONTROL.read_json(physical / 'result.json')
                    result['state' if kind == 'no-reset' else 'IMS_quiet_proven'] = 'unproved' if kind == 'no-reset' else True
                    self.save(physical / 'result.json', result)
                if kind in ('MD-on', 'SCP-on', 'pinned', 'unbalanced'):
                    result = CONTROL.read_json(physical / 'physical-released.json')
                    if kind in ('MD-on', 'SCP-on'):
                        result['registers']['0x1000616c' if kind == 'MD-on' else '0x10730000'] = 1
                    else:
                        result['owner']['pinned' if kind == 'pinned' else 'source_requests_off'] = 'Y' if kind == 'pinned' else '0'
                    self.save(physical / 'physical-released.json', result)
                if kind == 'valid':
                    CONTROL.source_proof(state, self.identity['window'], self.reference, 'f' * 64)
                else:
                    with self.assertRaises(ValueError):
                        CONTROL.source_proof(state, self.identity['window'], self.reference, 'e' * 64 if kind == 'wrong-authorization' else 'f' * 64)

    def test_isolated_install_must_own_head_and_match_current_diagnostic_boot(self):
        for kind in ('valid', 'old-package', 'incomplete', 'other-boot', 'other-source'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                root = Path(directory)
                parent = root / 'var/lib/pecm30-ims-cold-upgrades'
                transaction = '33333333-4444-4555-8666-777777777777'
                head = {'package': CONTROL.PACKAGE, 'transaction': transaction}
                journal = {'package': CONTROL.PACKAGE, 'phase': 'installed-inactive',
                           'last_diagnostic_boot': DIAGNOSTIC_BOOT, 'runtime': {'source_boot': self.reference['boot']}}
                if kind == 'old-package': head['package'] = '0' * 64
                if kind == 'incomplete': journal['phase'] = 'applying'
                if kind == 'other-boot': journal['last_diagnostic_boot'] = self.reference['boot']
                if kind == 'other-source': journal['runtime']['source_boot'] = DIAGNOSTIC_BOOT
                self.save(parent / 'active.json', head)
                self.save(parent / transaction / 'journal.json', journal)
                if kind == 'valid':
                    CONTROL.isolated_gate(self.reference, DIAGNOSTIC_BOOT, root)
                else:
                    with self.assertRaises(ValueError):
                        CONTROL.isolated_gate(self.reference, DIAGNOSTIC_BOOT, root)

    def test_nv_policy_rechecks_physical_identity_without_rehashing_or_repair(self):
        baseline = {'nvram': {'device': 'block', 'readonly': True, 'size': 64, 'rdev': 1}}
        for changed in (baseline, {'nvram': dict(baseline['nvram'], rdev=2)}):
            with patch.object(CONTROL, 'readonly_nv', side_effect=[baseline, changed]) as read:
                policy = CONTROL.NvPolicy(self.reference)
                if changed == baseline: policy.check()
                else:
                    with self.assertRaises(ValueError): policy.check()
                self.assertEqual(read.call_args_list[0].kwargs, {'hashes': True})
                self.assertEqual(read.call_args_list[1].kwargs, {})

    def test_actual_source_gate_is_cached_only_and_preserves_all_three_leases(self):
        snapshot = CONTROL.read_json(ROOT / 'artifacts/pecm30-ims-apn-cold-20261212/source-readonly.json')
        variants = ('valid', 'apn', 'dangling-apn', 'data', 'changed-ereg', 'generation', 'md-fault',
                    'inplace', 'registered', 'off-proved', 'pending', 'active-call', 'bearer')
        for kind in variants:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                root = Path(directory)
                for name, relative in CONTROL.LEASES.items():
                    path = root / 'run' / relative / 'lease'
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(self.reference['intents'][name])
                    path.chmod(0o600)
                generation = root / 'sys/module/pecm30_md_resource_owner/parameters/generation'
                generation.parent.mkdir(parents=True)
                generation.write_text('2' if kind == 'generation' else str(self.reference['generation']))
                parameters = root / 'sys/module/pecm30_md_loader/parameters'
                parameters.mkdir(parents=True)
                for name in ('md_exceptions', 'md_src_error', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault', 'fs_write_inplace'):
                    (parameters / name).write_text('1' if (kind == 'md-fault' and name == 'md_exceptions' or
                                                         kind == 'inplace' and name == 'fs_write_inplace') else '0')
                if kind == 'apn': (root / 'run/pecm30-apn').mkdir()
                if kind == 'dangling-apn': (root / 'run/pecm30-apn').symlink_to(root / 'absent')
                if kind == 'data': (root / 'sys/class/net/ccmni0').mkdir(parents=True)
                if kind == 'changed-ereg': (root / 'run/pecm30-ereg/lease').write_text('foreign')
                ims = copy.deepcopy(snapshot['cached_IMS'])
                status = ims['data'][0]
                if kind == 'registered': status['registered']['data'] = True
                if kind == 'off-proved': status['configuration-control']['data']['engine-off-proved']['data'] = True
                if kind == 'pending': status['configuration-control']['data']['command-pending']['data'] = True
                commands = []
                def run(arguments):
                    commands.append(arguments)
                    self.assertEqual(arguments[:2], ['busctl', '--json=short'])
                    if arguments[2] == 'call':
                        self.assertEqual(arguments[-1], 'GetStatus')
                        return json.dumps(ims)
                    self.assertEqual(arguments[2], 'get-property')
                    key = 'calls' if arguments[-1] == 'Calls' else 'bearers'
                    value = copy.deepcopy(snapshot[key])
                    if kind == ('active-call' if key == 'calls' else 'bearer'):
                        value['data'] = ['/object/1']
                    return json.dumps(value)
                if kind == 'valid':
                    CONTROL.source_gate(self.reference, root, run)
                    self.assertEqual(len(commands), 3)
                else:
                    with self.assertRaises(ValueError): CONTROL.source_gate(self.reference, root, run)
                for relative in CONTROL.LEASES.values():
                    self.assertTrue((root / 'run' / relative / 'lease').exists())

    def test_actual_controller_hook_keeps_physical_delegate_and_checks_nv_at_every_policy(self):
        physical, normal = SimpleNamespace(), SimpleNamespace()
        radio = SimpleNamespace(verify_bundle=MagicMock(return_value={'bundle': 'verified'}))
        physical.load = MagicMock(return_value=radio)
        nv = SimpleNamespace(check=MagicMock())
        with patch.object(CONTROL, 'load', side_effect=[physical, normal]), \
                patch.object(CONTROL, 'digest', return_value='exact-bundle'), \
                patch.object(CONTROL.os.path, 'lexists', return_value=False):
            normal.prepare_stop = MagicMock()
            normal.stop_control = MagicMock()
            module = CONTROL.controller(self.source, self.reference, 'exact-bundle', nv)
            self.assertIs(module.prepare_normal_stop, normal.prepare_stop)
            loaded = module.load('radio', Path('/fixture/radio.py'), 'digest')
            loaded.verify_bundle()
            nv.check.assert_called_once()
            module.graceful_stop(MagicMock(), self.reference, self.directory)
            self.assertEqual(nv.check.call_count, 3)
            normal.stop_control.assert_called_once()
            nv.check.side_effect = OSError('lost original NV protection')
            with self.assertRaises(OSError): loaded.verify_bundle()

    def test_actual_stop_hook_blocks_apn_before_and_after_normal_exit(self):
        for states in ([True], [False, True]):
            with self.subTest(states=states):
                physical = SimpleNamespace(load=MagicMock())
                normal = SimpleNamespace(prepare_stop=MagicMock(), stop_control=MagicMock())
                nv = SimpleNamespace(check=MagicMock())
                with patch.object(CONTROL, 'load', side_effect=[physical, normal]), \
                        patch.object(CONTROL.os.path, 'lexists', side_effect=states):
                    module = CONTROL.controller(self.source, self.reference, 'bundle', nv)
                    with self.assertRaises(ValueError):
                        module.graceful_stop(MagicMock(), self.reference, self.directory)
                    self.assertEqual(normal.stop_control.call_count, len(states) - 1)

    def test_actual_nv_fd_checks_are_readonly_and_reject_bad_flags_hashes_or_mounts(self):
        fixture_module = load(ROOT / 'scripts/test-pecm30-nv-readonly-startup.py')
        for kind in ('valid', 'writable', 'wrong-label', 'bad-hash', 'rw-mount'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory, fixture_module.nv_fixture() as fixture:
                root = Path(directory)
                (root / 'dev/disk').mkdir(parents=True)
                (root / 'dev/disk/by-partlabel').symlink_to(fixture.device_root, target_is_directory=True)
                (root / 'sys/dev').mkdir(parents=True)
                (root / 'sys/dev/block').symlink_to(fixture.sysfs_root, target_is_directory=True)
                (root / 'proc/self').mkdir(parents=True)
                (root / 'proc/self/mountinfo').symlink_to(fixture.inventory)
                expected = {}
                for name, record in fixture.records.items():
                    content = ('fixture-' + name).encode()
                    (fixture.device_root / name).write_bytes(content)
                    record['readonly'], record['size'] = 1, len(content)
                    expected[name] = {'size': len(content), 'sha256': CONTROL.hashlib.sha256(content).hexdigest()}
                if kind == 'writable': fixture.records['nvram']['readonly'] = 0
                if kind == 'wrong-label': (fixture.sysfs_root / '8:100/uevent').write_text('PARTNAME=other\n')
                if kind == 'bad-hash': expected['nvram']['sha256'] = '0' * 64
                if kind == 'rw-mount': fixture.inventory.write_text(fixture.inventory.read_text().replace('ro,norecovery', 'rw'))
                if kind == 'valid':
                    self.assertEqual(len(CONTROL.readonly_nv(expected, root, hashes=True)), 5)
                else:
                    with self.assertRaises(ValueError): CONTROL.readonly_nv(expected, root, hashes=True)
                self.assertEqual(fixture.mutations, [])

    def test_window_lock_and_source_attempt_cannot_be_replaced_by_links(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            directory = Path(directory)
            (directory / 'window.lock').symlink_to(directory / 'absent')
            with self.assertRaises(OSError), CONTROL.window_lock(directory):
                self.fail('symlinked lock must never be acquired')

    def test_authorization_fifo_symlink_or_hardlink_never_blocks_or_executes(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            directory = Path(directory)
            source, expected = self.authorization(directory)
            for kind in ('fifo', 'symlink', 'hardlink'):
                path = directory / kind
                if kind == 'fifo': os.mkfifo(path, 0o600)
                elif kind == 'symlink': path.symlink_to(source)
                else: os.link(source, path)
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    CONTROL.approval(path, expected, self.identity['window'], self.reference)

    def test_identity_requires_root_unique_serial_current_boot_and_exact_kernel(self):
        for kind in ('valid', 'non-root', 'serial', 'duplicate', 'boot', 'kernel'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                root = Path(directory)
                boot = root / 'proc/sys/kernel/random/boot_id'
                boot.parent.mkdir(parents=True)
                boot.write_text(DIAGNOSTIC_BOOT if kind == 'boot' else self.reference['boot'])
                (root / 'proc/cmdline').write_text('androidboot.serialno=' + ('other' if kind == 'serial' else CONTROL.SERIAL) +
                    (' oplusboot.serialno=' + CONTROL.SERIAL if kind == 'duplicate' else ''))
                with patch.object(CONTROL.os, 'geteuid', return_value=1000 if kind == 'non-root' else 0), \
                        patch.object(CONTROL.os, 'uname', return_value=SimpleNamespace(release='other' if kind == 'kernel' else self.reference['kernel'])):
                    if kind == 'valid': CONTROL.identity(self.reference['boot'], self.reference['kernel'], root)
                    else:
                        with self.assertRaises(ValueError): CONTROL.identity(self.reference['boot'], self.reference['kernel'], root)

    def test_actual_pinned_release_contract_orders_generation1_and_fails_each_boundary(self):
        fixture = load(ROOT / 'scripts/test-pecm30-managed-source.py')
        contract = load(ROOT / 'out/pecm30-recovery-budget-20261210/cold-tools-v1/release-contract.py')
        class GenerationOne(fixture.Hardware):
            def __init__(self):
                super().__init__()
                self.current.update(generation='1', released_generation='0')

            def write(self, path, value):
                self_path = fixture.SOURCE.OWNER / 'parameters/release_generation'
                if path != self_path or value != 1 or not self.cold or not self.reset or any(self.modules.values()):
                    raise AssertionError('physical MD-off and dual SCP reset must precede generation1 release')
                if self.current['refcnt'] != '1':
                    raise AssertionError('another physical owner remains')
                self.releases += 1
                self.current.update(released_generation='1', stage='0', last_error='0', clock_enables='0',
                    rail_enables='0', source_touched='0', pinned='N', client_ready='N', source_awake='N',
                    source_pending='N', source_users='0', refcnt='0')
        expected_steps = []
        for failure in [None, *range(12)]:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(dir=self.directory) as directory:
                device, actions = GenerationOne(), []
                def step(name, action):
                    actions.append(name)
                    if failure == len(actions) - 1: raise OSError('synthetic cold release boundary')
                    return action()
                with patch.object(contract, 'EVIDENCE', Path(directory)):
                    if failure is None:
                        contract.stop_release(fixture.SOURCE, device, step, 'maintenance')
                        expected_steps = actions
                        self.assertEqual(device.owner()['released_generation'], '1')
                        self.assertEqual(device.releases, 1)
                        self.assertEqual(actions[-1], 'maintenance-release-owner-generation-1')
                    else:
                        with self.assertRaises(OSError): contract.stop_release(fixture.SOURCE, device, step, 'maintenance')
                        self.assertEqual(actions, expected_steps[:failure + 1])
                        self.assertEqual(device.releases, 0)
                    self.assertEqual(device.runtime_starts, 0)

    def test_real_process_exit_keeps_attempt_and_prevents_another_reset(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory, self.run_fixture(Path(directory)) as (hardware, _):
            directory = Path(directory)
            path, expected = self.authorization(directory)
            def run(boot, bundle, execute=False, isolated=False):
                if execute: os._exit(73)
                return {'preflight': 'passed'}
            hardware.run.side_effect = run
            child = os.fork()
            if child == 0:
                try:
                    CONTROL.run(self.reference['boot'], self.reference['bundle'], self.identity['window'],
                                execute=True, authorization=path, authorization_hash=expected)
                except BaseException:
                    os._exit(74)
                os._exit(75)
            _, status = os.waitpid(child, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 73)
            self.assertTrue((directory / 'state' / self.identity['window'] / 'source-attempt.json').is_file())
            with self.assertRaises(FileExistsError):
                CONTROL.run(self.reference['boot'], self.reference['bundle'], self.identity['window'],
                            execute=True, authorization=path, authorization_hash=expected)
            hardware.run.assert_not_called()

    def test_second_lock_handle_cannot_enter_an_active_window(self):
        with tempfile.TemporaryDirectory(dir=self.directory) as directory:
            directory = Path(directory)
            with CONTROL.window_lock(directory):
                with self.assertRaises(BlockingIOError), CONTROL.window_lock(directory):
                    self.fail('another lock handle entered an active maintenance window')

    def test_foreign_bus_or_systemd_routes_fail_before_capsule_or_hardware_loading(self):
        for name in ('DBUS_SYSTEM_BUS_ADDRESS', 'DBUS_SESSION_BUS_ADDRESS', 'SYSTEMD_BUS_ADDRESS',
                     'SYSTEMD_HOST', 'SYSTEMD_MACHINE', 'SYSTEMD_SCOPE'):
            with self.subTest(name=name), patch.dict(CONTROL.os.environ, {name: 'foreign'}), \
                    patch.object(CONTROL, 'verify_window') as window, patch.object(CONTROL, 'controller') as physical:
                with self.assertRaises(ValueError):
                    CONTROL.run(self.reference['boot'], self.reference['bundle'], self.identity['window'])
                window.assert_not_called()
                physical.assert_not_called()


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
