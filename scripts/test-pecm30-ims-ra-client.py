#!/usr/bin/env python3
"""Exercise peer integrity and the original per-boot admission lock in a device-free namespace."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import unittest
from unittest.mock import Mock


HERE = Path(__file__).resolve()
if __name__ == '__main__' and '--inside' not in sys.argv:
    raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
        '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--ro-bind', HERE.parents[1], '/workspace',
        '--tmpfs', '/var', '--tmpfs', '/run', '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--unshare-pid',
        '--die-with-parent', '--clearenv', '--setenv', 'PATH', '/usr/bin:/usr/sbin', '--setenv', 'LC_ALL', 'C', '--',
        sys.executable, '-IB', '/workspace/scripts/' + HERE.name, '--inside', *sys.argv[1:]], timeout=30).returncode)


assert __debug__ and '--inside' in sys.argv and os.geteuid() == 0 and socket.if_nameindex() == [(1, 'lo')]
assert not Path('/sys').exists() and not Path('/run/dbus').exists() and not Path('/var/lib').exists()
sys.argv.remove('--inside')
os.umask(0o077)
WORK = Path('/workspace/out/pecm30-ims-ra-client-20261214')
STAGE = Path('/workspace/out/pecm30-ims-settle-20261214/stage-v1')
DIRECTORY, DIGEST = runpy.run_path(str(WORK / 'timeline.py'))['CLIENTS']['freshra']
PEER = Path('/var/lib', DIRECTORY)
ENTRY = PEER / 'pecm30-ims-admission.py'
OLD = STAGE / 'delta-v1/isolated'
READER = runpy.run_path(str(STAGE / 'pecm30-ims-speech-check.py'))
FILES = json.loads((STAGE / 'delta-v1/delta.json').read_bytes())['files']


class PeerTests(unittest.TestCase):
    def setUp(self):
        shutil.copytree(WORK / DIRECTORY, PEER)
        self.addCleanup(self.clean)
        for path in PEER.iterdir():
            path.chmod(0o400)
        PEER.chmod(0o500)
        self.assertEqual(hashlib.sha256(ENTRY.read_bytes()).hexdigest(), DIGEST)
        self.client = runpy.run_path(str(ENTRY))
        self.pinned = Mock(wraps=READER['pinned'])
        self.reader = dict(READER, pinned=self.pinned)

    def clean(self):
        PEER.chmod(0o700)
        shutil.rmtree(PEER)

    def load(self):
        return self.client['load_peer'](self.reader, FILES)

    def refuse(self):
        with self.assertRaises((ValueError, OSError)):
            self.load()
        self.pinned.assert_not_called()

    def test_original_release_peer_and_timeline(self):
        self.reader.update(check=Mock(return_value=dict(original_nv_verified=5, registration_attempted=False,
                           ims_registered=False, access=32768)), published=Mock(return_value=(None, None, dict(files=FILES))),
                           snapshot=Mock(return_value=({}, (101, 102), (103, 104), ':1.5', (':1.8', 108), 32768, (1, 1, 1), ())))
        window = self.client['ColdSession'](self.reader, 'normal', 'isolated')
        self.reader['check'].assert_called_once_with('normal', 'isolated')
        self.reader['published'].assert_called_once_with(READER['STAGE'], 'isolated')
        self.assertEqual(window.argv[2], str(PEER / 'pecm30-ims-private.py'))
        self.assertEqual(window.helper['MODULE_SHA'], hashlib.sha256((PEER / 'pecm30-dpmaif.ko').read_bytes()).hexdigest())
        self.assertEqual(window.peer, self.client['peer_identity']())
        old = runpy.run_path(str(STAGE / ENTRY.name))
        old['Attempt'](Path('/var/lib'), 'fixture', {})
        with self.assertRaises(FileExistsError):
            self.client['Attempt'](Path('/var/lib'), 'fixture', {})

    def test_replaced_driver_before_launch_or_live(self):
        _, identity = self.load()
        session = object.__new__(self.client['ColdSession'])
        session.peer = identity
        session.reader = dict(command=Mock())
        driver = PEER / 'pecm30-dpmaif.ko'
        PEER.chmod(0o700)
        shutil.copy2(driver, PEER / 'other')
        (PEER / 'other').replace(driver)
        PEER.chmod(0o500)
        with self.assertRaisesRegex(ValueError, 'peer replaced'):
            session.start_helper()
        with self.assertRaisesRegex(ValueError, 'peer replaced'):
            session.guard('fixture', True)
        session.reader['command'].assert_not_called()

    def test_old_pair_or_tampering_before_import(self):
        for name in self.client['PAYLOAD']:
            with self.subTest(name=name):
                target = PEER / name
                target.chmod(0o600)
                data = (OLD / name).read_bytes()
                target.write_bytes(data if data != target.read_bytes() else data + b'\n')
                target.chmod(0o400)
                self.refuse()
                target.chmod(0o600)
                shutil.copyfile(WORK / DIRECTORY / name, target)
                target.chmod(0o400)

    def test_foreign_directory_or_release(self):
        other = Path('/var/lib/old.py')
        shutil.copy2(ENTRY, other)
        with self.assertRaisesRegex(ValueError, 'wrong client location'):
            runpy.run_path(str(other))['peer_identity']()
        self.reader['BUILDS'] = dict(pecm30_md_loader='wrong')
        self.refuse()
        with self.assertRaisesRegex(ValueError, 'release'):
            self.client['load_peer'](READER, {**FILES, 'candidate/plugin': 'old'})

    def test_peer_metadata(self):
        name = 'pecm30-netagent-codec.py'
        path = PEER / name
        path.chmod(0o600)
        self.refuse()
        path.chmod(0o400)
        PEER.chmod(0o700)
        self.refuse()
        (PEER / '__pycache__').mkdir()
        PEER.chmod(0o500)
        self.refuse()
        PEER.chmod(0o700)
        (PEER / '__pycache__').rmdir()
        path.unlink()
        path.symlink_to(OLD / name)
        PEER.chmod(0o500)
        self.refuse()

    def test_duplicate_link(self):
        (PEER.parent / 'alternate').hardlink_to(PEER / 'pecm30-ims-netagent.py')
        self.refuse()


if __name__ == '__main__':
    unittest.main()
