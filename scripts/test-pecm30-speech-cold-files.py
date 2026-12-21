#!/usr/bin/env python3
"""Run real file exchanges and process-death recovery in a device-free root namespace; the physical guard is a fixture."""

from contextlib import contextmanager
import base64
import copy
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
BOOT = '11111111-2222-4333-8444-555555555555'
IDENTITY = 'ca8280aa47eb15724dc822557425f29ab5bd5e91db8429932ebc86e7191bbf02'


if __name__ == '__main__' and not os.environ.get('PECM30_COLD_FILES_NAMESPACE'):
    with tempfile.TemporaryDirectory(prefix='cold-files-test-', dir=ROOT / 'out/pecm30-speech-cold-20261212') as temporary:
        directory = Path(temporary)
        group = directory / 'group'
        group.write_text('root:x:0:\naudio:x:0:\n')
        relative = directory.relative_to(ROOT)
        command = ['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                   '--symlink', 'usr/lib', '/lib64', '--dir', '/etc', '--ro-bind', str(group), '/etc/group',
                   '--ro-bind', str(ROOT), '/workspace', '--bind', temporary, str(Path('/workspace') / relative),
                   '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/run',
                   '--unshare-net', '--die-with-parent', '--setenv', 'PECM30_COLD_FILES_NAMESPACE', '1',
                   '--setenv', 'PECM30_COLD_FILES_DIRECTORY', str(Path('/workspace') / relative),
                   '--chdir', '/workspace', '--', sys.executable, '/workspace/scripts/test-pecm30-speech-cold-files.py', *sys.argv[1:]]
        raise SystemExit(subprocess.run(command).returncode)


def load(path):
    specification = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


FILES = load(ROOT / 'scripts/pecm30-speech-cold-files.py')
PAYLOAD = ROOT / 'out/pecm30-speech-cold-20261212/payload-v20'
V24 = ROOT / 'out/pecm30-ims-v24-cold-20261211/window-v1/cold-package'
DIRECTORY = Path(os.environ.get('PECM30_COLD_FILES_DIRECTORY', ROOT / 'out'))


class ColdFilesTests(unittest.TestCase):
    @contextmanager
    def fixture(self):
        with tempfile.TemporaryDirectory(prefix='root-', dir=DIRECTORY) as temporary:
            root = Path(temporary)
            shutil.copytree(PAYLOAD / 'prerequisite/apn/nv-floor/bundle', root / FILES.BASE.lstrip('/'))
            floor = json.loads((root / FILES.BASE.lstrip('/') / 'bundle.json').read_text())
            for name, identity in floor['installed_files'].items():
                source = V24 / 'install' / name.lstrip('/')
                content = source.read_bytes()
                self.assertEqual(FILES.BUILD.digest(content), identity)
                target = root / name.lstrip('/')
                target.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
                target.write_bytes(content)
                target.chmod(0o600 if name == FILES.BUILD.PLUGIN else 0o644)
            media = json.loads((ROOT / 'artifacts/pecm30-speech-cold-transaction-20261212/readonly-media-originals.json').read_text())
            self.assertEqual(media['serial'], FILES.BUILD.SERIAL)
            for name, record in media['files'].items():
                content = base64.b64decode(record['content'], validate=True)
                self.assertEqual(FILES.BUILD.digest(content), FILES.MEDIA_BEFORE[name][0])
                target = root / name.lstrip('/')
                target.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
                target.write_bytes(content)
                target.chmod(FILES.MEDIA_BEFORE[name][1])
            for name, source in (
                    ('/usr/share/wireplumber/wireplumber.conf', ROOT / 'out/pecm30-rootfs/staging/usr/share/wireplumber/wireplumber.conf'),
                    ('/usr/lib/systemd/system/ModemManager.service', ROOT / 'out/pecm30-rootfs/staging/usr/lib/systemd/system/ModemManager.service')):
                target = root / name.lstrip('/')
                target.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
                target.write_bytes(source.read_bytes())
                target.chmod(0o644)
                self.assertEqual(FILES.BUILD.digest(target.read_bytes()), FILES.ANCHORS[name])
            parent = root / FILES.STATE_PARENT.lstrip('/')
            parent.mkdir(mode=0o700)
            yield root

    def proof(self, boot=BOOT):
        return {'boot': boot, 'serial': FILES.BUILD.SERIAL, 'original_nv_readonly': True,
                'media_quiescent': True, 'user_managers_masked': True, 'fixture_not_hardware': True}

    def transaction(self, root, identity=None, **options):
        return FILES.ColdSpeechTransaction(PAYLOAD, IDENTITY, identity or str(uuid.uuid4()), options.pop('expected_boot', BOOT),
                                         root=root, guard=options.pop('guard', self.proof), **options)

    def originals(self, root):
        parent = root / FILES.STATE_PARENT.lstrip('/')
        return {str(path.relative_to(root)): FILES.capture(path, False) for path in root.rglob('*')
                if path.is_file() and parent not in path.parents}

    def assert_originals(self, root, expected):
        self.assertEqual(self.originals(root), expected)
        base = root / FILES.BASE.lstrip('/')
        self.assertIn('nv_original_protection', json.loads((base / 'bundle.json').read_text()))

    def test_full_install_and_rollback_restore_original_inodes_and_modes(self):
        with self.fixture() as root:
            original = self.originals(root)
            transaction = self.transaction(root)
            result = transaction.run()
            self.assertEqual(result['phase'], 'installed-inactive')
            self.assertFalse(result['hardware_started'])
            self.assertFalse(result['speech_enabled'])
            for name, specification in transaction.manifest['installed_files'].items():
                target = transaction.target(name)
                self.assertEqual(FILES.BUILD.digest(target.read_bytes()), specification['sha256'])
                self.assertEqual(target.stat().st_mode & 0o7777, int(specification['mode'], 8))
            self.assertEqual(transaction.target('/var/lib/pecm30-speech-media').stat().st_mode & 0o7777, 0o2750)
            self.assertEqual(transaction.target('/var/lib/pecm30-speech-owner').stat().st_mode & 0o7777, 0o700)
            self.assertFalse(transaction.target('/run/pecm30-audio').exists())
            self.assertEqual(transaction.run()['phase'], 'installed-inactive')
            self.assertEqual(transaction.run(rollback=True)['phase'], 'restored')
            self.assert_originals(root, original)
            self.assertFalse(transaction.target('/usr/lib/pecm30-speech').exists())
            self.assertFalse(transaction.target('/var/lib/pecm30-speech-media').exists())
            self.assertFalse(transaction.head.exists())
            self.assertEqual(transaction.run(rollback=True)['phase'], 'restored')
            with self.assertRaises(ValueError):
                transaction.run()

    def test_terminal_markers_reject_misplaced_owned_directory_instead_of_repairing_it(self):
        with self.fixture() as root:
            transaction = self.transaction(root)
            transaction.run()
            name = '/var/lib/pecm30-speech-owner'
            target = transaction.target(name)
            seed = transaction.state / transaction.plan['directories'][name]['seed']
            target.rename(seed)
            with self.assertRaisesRegex(ValueError, 'applied speech marker'):
                transaction.run()
            self.assertFalse(target.exists())
            seed.rename(target)
            transaction.run(rollback=True)
            seed.rename(target)
            with self.assertRaisesRegex(ValueError, 'restored speech marker'):
                transaction.run(rollback=True)
            self.assertTrue(target.is_dir())

    def crash(self, root, transaction_id, checkpoint, rollback=False):
        process = os.fork()
        if process == 0:
            def die(phase):
                if phase == checkpoint:
                    os._exit(91)
            try:
                self.transaction(root, transaction_id, checkpoint=die).run(rollback=rollback)
            except BaseException:
                import traceback
                traceback.print_exc()
                os._exit(92)
            os._exit(93)
        _, status = os.waitpid(process, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 91, checkpoint)

    def test_every_forward_atomic_boundary_recovers_after_real_process_death(self):
        phases = []
        with self.fixture() as root:
            self.transaction(root, checkpoint=phases.append).run()
        self.assertIn('prepared-private', phases)
        self.assertIn('published-plan', phases)
        self.assertIn('exchanged-bundle', phases)
        for phase in phases:
            with self.subTest(phase=phase), self.fixture() as root:
                original = self.originals(root)
                transaction_id = str(uuid.uuid4())
                self.crash(root, transaction_id, phase)
                self.assertEqual(self.transaction(root, transaction_id).run()['phase'], 'installed-inactive')
                self.transaction(root, transaction_id).run(rollback=True)
                self.assert_originals(root, original)
        print('PASS process death at all', len(phases), 'forward atomic boundaries')

    def test_every_reverse_atomic_boundary_recovers_and_cannot_resume_forward(self):
        phases = []
        with self.fixture() as root:
            transaction = self.transaction(root)
            transaction.run()
            transaction.checkpoint = phases.append
            transaction.run(rollback=True)
        for phase in phases:
            with self.subTest(phase=phase), self.fixture() as root:
                original = self.originals(root)
                transaction = self.transaction(root)
                transaction.run()
                self.crash(root, transaction.transaction, phase, rollback=True)
                with self.assertRaises(ValueError):
                    self.transaction(root, transaction.transaction).run()
                self.assertEqual(self.transaction(root, transaction.transaction).run(rollback=True)['phase'], 'restored')
                self.assert_originals(root, original)
        print('PASS process death at all', len(phases), 'reverse atomic boundaries')

    def test_scope_loss_stops_without_automatic_rollback_and_later_recovers(self):
        with self.fixture() as root:
            original = self.originals(root)
            failed = []
            def proof():
                result = self.proof()
                result['original_nv_readonly'] = not failed
                return result
            def checkpoint(phase):
                if phase.startswith('installed:'):
                    failed.append(phase)
            transaction = self.transaction(root, guard=proof, checkpoint=checkpoint)
            with self.assertRaises(ValueError):
                transaction.run()
            self.assertEqual(len(failed), 1)
            self.assertNotEqual(self.originals(root), original)
            self.transaction(root, transaction.transaction).run(rollback=True)
            self.assert_originals(root, original)

    def test_new_masked_boot_can_recover_persistent_file_plan(self):
        with self.fixture() as root:
            original = self.originals(root)
            transaction = self.transaction(root)
            transaction.run()
            boot = '22222222-3333-4444-8555-666666666666'
            resumed = self.transaction(root, transaction.transaction, expected_boot=boot, guard=lambda: self.proof(boot))
            resumed.run(rollback=True)
            self.assert_originals(root, original)

    def test_tmpfiles_replay_after_a_cold_file_crash_keeps_persistent_owner_inodes(self):
        with self.fixture() as root:
            (root / 'etc/group').write_text('root:x:0:\naudio:x:0:\n')
            (root / 'etc/passwd').write_text('root:x:0:0:root:/root:/bin/sh\n')
            original = self.originals(root)
            transaction_id = str(uuid.uuid4())
            self.crash(root, transaction_id, 'installed:/usr/lib/tmpfiles.d/pecm30-speech-media.conf')
            transaction = self.transaction(root, transaction_id)
            transaction.load_plan()
            owner = transaction.target('/var/lib/pecm30-speech-media/owner.lock')
            before = FILES.capture(owner, False)
            configs = sorted((root / 'usr/lib/tmpfiles.d').glob('pecm30-*.conf'))
            subprocess.run(['systemd-tmpfiles', '--root=' + str(root), '--create', *(str(path) for path in configs)],
                           check=True, capture_output=True, text=True, timeout=20)
            self.assertEqual(FILES.capture(owner, False), before)
            self.assertTrue(transaction.target('/run/pecm30-audio/route.lock').is_file())
            boot = '22222222-3333-4444-8555-666666666666'
            resumed = self.transaction(root, transaction_id, expected_boot=boot, guard=lambda: self.proof(boot))
            self.assertEqual(resumed.run()['phase'], 'installed-inactive')
            resumed.run(rollback=True)
            persistent = {name: value for name, value in self.originals(root).items() if not name.startswith('run/')}
            self.assertEqual(persistent, original)
            self.assertTrue(transaction.target('/run/pecm30-audio/route.lock').exists())

    def test_unknown_marker_or_held_lock_refuses_before_preparation(self):
        for name, filename in (('/var/lib/pecm30-speech-owner', 'intent'),
                               ('/var/lib/pecm30-speech-media', 'blocked.next'),
                               ('/run/pecm30-audio', 'foreign')):
            with self.subTest(name=name), self.fixture() as root:
                path = root / name.lstrip('/')
                path.mkdir(mode=0o2750 if name.endswith('-media') else 0o750 if name.startswith('/run/') else 0o700, parents=True)
                (path / filename).write_bytes(b'foreign intent')
                (path / filename).chmod(0o600)
                transaction = self.transaction(root)
                with self.assertRaises(ValueError):
                    transaction.run()
                self.assertFalse(transaction.state.exists())
                self.assertTrue((path / filename).exists())
        with self.fixture() as root:
            path = root / 'var/lib/pecm30-speech-owner'
            path.mkdir(mode=0o700)
            lock = path / 'owner.lock'
            lock.touch(mode=0o600)
            with lock.open('rb') as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    self.transaction(root).run()

    def test_current_unprotected_bundle_or_unknown_predecessor_is_not_upgraded(self):
        for name in ('bundle', 'helper', 'new-file'):
            with self.subTest(name=name), self.fixture() as root:
                if name == 'bundle':
                    path = root / FILES.BASE.lstrip('/') / 'bundle.json'
                    path.write_bytes(b'not the installed NV protection floor')
                elif name == 'helper':
                    (root / 'usr/local/bin/pecm30-audio-jack').write_bytes(b'unknown helper')
                else:
                    (root / 'etc/pecm30-speech.ini').write_bytes(FILES.BUILD.DISABLED)
                original = self.originals(root)
                transaction = self.transaction(root)
                with self.assertRaises(ValueError):
                    transaction.run()
                self.assert_originals(root, original) if name != 'bundle' else self.assertEqual(self.originals(root), original)
                self.assertFalse(transaction.state.exists())

    def test_same_bytes_new_inode_modes_and_unknown_private_entries_block_rollback(self):
        for failure in ('inode', 'mode', 'private', 'latch'):
            with self.subTest(failure=failure), self.fixture() as root:
                transaction = self.transaction(root)
                transaction.run()
                target = transaction.target('/etc/pecm30-speech.ini')
                if failure == 'inode':
                    content = target.read_bytes()
                    target.unlink()
                    target.write_bytes(content)
                    target.chmod(0o600)
                elif failure == 'mode':
                    target.chmod(0o644)
                elif failure == 'private':
                    (transaction.state / 'unknown').touch(mode=0o600)
                else:
                    (transaction.target('/var/lib/pecm30-speech-media') / 'blocked').touch(mode=0o640)
                before = self.originals(root)
                with self.assertRaises(ValueError):
                    transaction.run(rollback=True)
                self.assertEqual(self.originals(root), before)

    def test_global_file_lock_and_foreign_head_prevent_second_transaction(self):
        with self.fixture() as root:
            parent = root / FILES.STATE_PARENT.lstrip('/')
            lock = parent / 'deployment.lock'
            lock.touch(mode=0o600)
            with lock.open('rb') as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    self.transaction(root).run()
            first = self.transaction(root)
            first.run()
            second = self.transaction(root)
            with self.assertRaises(ValueError):
                second.run()
            self.assertFalse(second.state.exists())

    def test_plan_and_seed_corruption_refuse_without_target_changes(self):
        for failure in ('seal', 'seed', 'directories', 'file-path', 'marker-path'):
            with self.subTest(failure=failure), self.fixture() as root:
                transaction = self.transaction(root)
                transaction.run()
                if failure == 'seed':
                    path = next((transaction.state / 'files').iterdir())
                    path.write_bytes(b'broken rollback original')
                else:
                    path = transaction.state / 'plan.json'
                    plan = json.loads(path.read_text())
                    if failure == 'directories':
                        plan['directories']['/should-not-be-managed'] = copy.deepcopy(next(iter(plan['directories'].values())))
                    elif failure == 'file-path':
                        next(iter(plan['files'].values()))['seed'] = '../foreign'
                    elif failure == 'marker-path':
                        plan['markers']['rollback']['seed'] = '../foreign'
                    else:
                        plan['prepared_boot'] = 'corrupted'
                    content = FILES.BUILD.canonical(plan)
                    path.write_bytes(content)
                    if failure != 'seal':
                        (transaction.state / 'plan.sha256').write_text(FILES.BUILD.digest(content) + '\n')
                before = self.originals(root)
                with self.assertRaises(ValueError):
                    transaction.run(rollback=True)
                self.assertEqual(self.originals(root), before)

    def test_missing_or_false_guard_never_writes_installed_files(self):
        for key in ('boot', 'serial', 'original_nv_readonly', 'media_quiescent', 'user_managers_masked'):
            with self.subTest(key=key), self.fixture() as root:
                original = self.originals(root)
                proof = self.proof()
                proof[key] = False
                transaction = self.transaction(root, guard=lambda: proof)
                with self.assertRaises(ValueError):
                    transaction.run()
                self.assertEqual(self.originals(root), original)
                self.assertFalse(transaction.state.exists())
        with self.fixture() as root, self.assertRaises(ValueError):
            FILES.ColdSpeechTransaction(PAYLOAD, IDENTITY, str(uuid.uuid4()), BOOT, root=root)

    def test_default_cli_does_not_install_or_open_hardware(self):
        result = json.loads(subprocess.check_output([sys.executable, str(ROOT / 'scripts/pecm30-speech-cold-files.py')], text=True))
        self.assertFalse(result['execute_cli'])
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['install'])


if __name__ == '__main__':
    unittest.main()
