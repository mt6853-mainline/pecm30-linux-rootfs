#!/usr/bin/env python3
"""Exercise every v11 delta exchange in a private, device-free filesystem."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-lhif-20261213'
if __name__ == '__main__' and '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        mapped = Path('/workspace') / Path(scratch).relative_to(ROOT)
        raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--ro-bind', ROOT, '/workspace', '--bind', scratch, mapped,
            '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--die-with-parent', '--chdir', '/workspace',
            '--', sys.executable, '-IB', '/workspace/scripts/test-pecm30-ims-lhif-files.py', '--inside', mapped,
            *sys.argv[1:]], timeout=90).returncode)

SPEC = importlib.util.spec_from_file_location('lhif_transaction', ROOT / 'scripts/pecm30-ims-lhif-files.py')
TX = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TX)
SOURCE_SPEC = importlib.util.spec_from_file_location('lhif_source', ROOT / 'scripts/pecm30-ims-lhif-source.py')
SOURCE = importlib.util.module_from_spec(SOURCE_SPEC)
SOURCE_SPEC.loader.exec_module(SOURCE)
WINDOW_SPEC = importlib.util.spec_from_file_location('lhif_window', ROOT / 'scripts/pecm30-ims-lhif-window.py')
WINDOW = importlib.util.module_from_spec(WINDOW_SPEC)
WINDOW_SPEC.loader.exec_module(WINDOW)
BOOT = '11111111-2222-4333-8444-555555555555'
SCRATCH = Path(sys.argv[2]) if '--inside' in sys.argv else WORK


class Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=SCRATCH)))
        self.package = self.root / 'package'
        shutil.copytree(WORK / 'delta-v1', self.package)
        self.manifest = json.loads((self.package / 'delta.json').read_bytes())
        self.proof = dict(boot=BOOT, serial=TX.BUILD.SERIAL, original_nv_readonly=True, media_quiescent=True,
                          user_managers_masked=True, lhif_delta=TX.DELTA, verified_source_boot=self.manifest['source_boot'],
                          isolated_install=True, nv_hashes_checked=True)
        source = ROOT / 'out/pecm30-speech-cold-20261212/release-v11/payload/candidate'
        records = json.loads((self.package / 'evidence/live.json').read_bytes())
        heads = json.loads((ROOT / 'artifacts/pecm30-ims-lhif-20261213/heads.json').read_bytes())
        self.original = {}
        for name, record in records.items():
            path = self.root / name[1:]
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if path.name in heads:
                path.write_text(heads[path.name])
            else:
                relative = 'bundle' + name[len(TX.FILES.BASE):] if name.startswith(TX.FILES.BASE + '/') else 'install' + name
                shutil.copyfile(source / relative, path)
            path.chmod(int(record['mode'], 8))
            self.original[path] = TX.FILES.capture(path, False)

    def operation(self, checkpoint=None):
        return TX.LhifFiles(self.package, BOOT, lambda: self.proof, root=self.root, checkpoint=checkpoint)

    def assert_original(self):
        for path, before in self.original.items():
            self.assertEqual(before, TX.FILES.capture(path, False))

    def test_exchange_and_rollback(self):
        order = []
        self.assertEqual(self.operation(order.append).run(), self.manifest['candidate'])
        self.assertEqual(order, [*TX.ORDER, 'head'])
        self.assertEqual(self.operation(order.append).run(), self.manifest['candidate'])
        self.assertEqual(self.operation(order.append).run(rollback=True), self.manifest['source'])
        self.assertEqual(order, [*TX.ORDER, 'head', 'head', *reversed(TX.ORDER)])
        self.assert_original()

    def test_each_interruption(self):
        for rollback in (False, True):
            for point in (*TX.ORDER, 'head'):
                if rollback:
                    self.operation().run()
                child = os.fork()
                if not child:
                    self.operation(lambda key: os._exit(42) if key == point else None).run(rollback=rollback)
                    os._exit(1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 42)
                if not rollback:
                    self.operation().run()
                self.operation().run(rollback=True)
                self.assert_original()

    def test_unsafe_guard(self):
        self.proof['original_nv_readonly'] = False
        with self.assertRaises(ValueError):
            self.operation().run()
        self.assert_original()

    def test_lost_guard_during_exchange(self):
        with self.assertRaises(ValueError):
            self.operation(lambda key: self.proof.update(nv_hashes_checked=False)).run()
        self.proof['nv_hashes_checked'] = True
        self.assertEqual(self.operation().position(), (1, False))
        self.operation().run(rollback=True)
        self.assert_original()

    def test_stale_predecessor(self):
        marker = self.operation().parent / 'speech-active.json'
        marker.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            self.operation().run()
        self.assertFalse(self.operation().state.exists())

    def test_altered_isolated_helper(self):
        (self.package / 'isolated/pecm30-ims-netagent.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.operation().run()
        self.assert_original()

    def test_shared_lock(self):
        with self.operation().locked():
            with self.assertRaises(BlockingIOError):
                self.operation().run()
        self.assert_original()

    def test_apn_quiet_owner(self):
        directory = self.root / 'quiet'
        directory.mkdir(mode=0o700)
        lock = directory / 'lock'
        lock.touch(mode=0o600)
        expected = dict(apn_directory_inode=directory.stat().st_ino, apn_lock_inode=lock.stat().st_ino)
        with SOURCE.quiet_apn(expected, directory) as check:
            with self.assertRaises(BlockingIOError):
                with SOURCE.quiet_apn(expected, directory):
                    self.fail('a second APN owner acquired the lock')
            check()
        self.assertEqual(list(directory.iterdir()), [lock])
        self.assertEqual(lock.stat().st_ino, expected['apn_lock_inode'])

    def test_apn_in_flight(self):
        for name in ('lease', 'lease.next', 'extra'):
            directory = self.root / name
            directory.mkdir(mode=0o700)
            lock = directory / 'lock'
            lock.touch(mode=0o600)
            expected = dict(apn_directory_inode=directory.stat().st_ino, apn_lock_inode=lock.stat().st_ino)
            with self.assertRaises(ValueError):
                with SOURCE.quiet_apn(expected, directory):
                    (directory / name).touch(mode=0o600)
            self.assertTrue((directory / name).exists())

    def test_replaced_apn_lock(self):
        directory = self.root / 'replaced'
        directory.mkdir(mode=0o700)
        lock = directory / 'lock'
        lock.touch(mode=0o600)
        expected = dict(apn_directory_inode=directory.stat().st_ino, apn_lock_inode=lock.stat().st_ino)
        with self.assertRaises(ValueError):
            with SOURCE.quiet_apn(expected, directory):
                lock.rename(self.root / 'unowned')
                lock.touch(mode=0o600)

    def test_window_old_authority_refused(self):
        old = ROOT / 'artifacts/pecm30-ims-live-20261212/authorization.json'
        expected = WINDOW.window({'boot': self.manifest['source_boot']}, self.manifest)
        with self.assertRaises(ValueError):
            WINDOW.permit(expected, old, WINDOW.MAINT.digest(old))
        with self.assertRaises(ValueError):
            WINDOW.permit(expected, None, None)

    def test_window_replay_refused(self):
        stage = WORK / 'stage-v1'
        state = self.root / 'window'
        state.mkdir(mode=0o700)
        (state / 'source-attempt.json').touch(mode=0o600)
        with patch.object(WINDOW, 'STATE', state), patch.object(WINDOW, 'BASE', stage), \
                patch.object(WINDOW, 'checked_source'), patch.object(WINDOW.MAINT, 'identity'), \
                patch.object(WINDOW, 'physical') as physical:
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                WINDOW.operate('source-check', self.manifest['source_boot'])
            physical.assert_not_called()

    def test_window_rejects_source_install(self):
        with patch.object(WINDOW, 'BASE', WORK / 'stage-v1'), patch.object(WINDOW, 'checked_source'), \
                patch.object(WINDOW.MAINT, 'identity'), patch.object(WINDOW, 'physical') as physical:
            with self.assertRaisesRegex(ValueError, 'incorrect boot phase'):
                WINDOW.operate('install', self.manifest['source_boot'])
            physical.assert_not_called()

    def test_window_no_physical_proof(self):
        state = self.root / 'window'
        state.mkdir(mode=0o700)
        with patch.object(WINDOW, 'STATE', state), patch.object(WINDOW, 'BASE', WORK / 'stage-v1'), \
                patch.object(WINDOW, 'checked_source'), patch.object(WINDOW.MAINT, 'identity'), \
                patch.object(WINDOW, 'permit'), patch.object(WINDOW, 'protector') as protect, \
                patch.object(WINDOW, 'physical') as physical:
            with self.assertRaises(FileNotFoundError):
                WINDOW.operate('install', BOOT)
            physical.assert_not_called()
            protect.assert_not_called()


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(argv=[sys.argv[0], *sys.argv[3:]])
