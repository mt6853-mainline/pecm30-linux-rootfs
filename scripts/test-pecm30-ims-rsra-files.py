#!/usr/bin/env python3
"""Exercise actual RSRA swaps and their interruption points in a private filesystem."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-ra-20261213'
if __name__ == '__main__' and '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        mapped = Path('/workspace') / Path(scratch).relative_to(ROOT)
        raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--ro-bind', ROOT, '/workspace', '--bind', scratch, mapped,
            '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--die-with-parent', '--chdir', '/workspace',
            '--', sys.executable, '-IB', '/workspace/scripts/test-pecm30-ims-rsra-files.py', '--inside', mapped,
            *sys.argv[1:]], timeout=90).returncode)

SPEC = importlib.util.spec_from_file_location('rsra_transaction', ROOT / 'scripts/pecm30-ims-rsra-files.py')
TX = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TX)
BOOT = '11111111-2222-4333-8444-555555555555'


class Tests(unittest.TestCase):
    eif = False
    prefix = False
    park = False
    early = False

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=sys.argv[2])))
        self.package = self.root / 'package'
        candidate = (ROOT / 'out/pecm30-ims-early-20261213' if self.early else
                     ROOT / 'out/pecm30-ims-park-20261213' if self.park else
                     ROOT / 'out/pecm30-ims-prefix-20261213' if self.prefix else
                     ROOT / 'out/pecm30-ims-eif-20261213' if self.eif else WORK)
        shutil.copytree(candidate / ('delta-v2' if self.park else 'delta-v1'), self.package)
        self.manifest = json.loads((self.package / 'delta.json').read_bytes())
        self.proof = dict(boot=BOOT, serial=TX.BUILD.SERIAL, original_nv_readonly=True, media_quiescent=True,
                          user_managers_masked=True, rsra_delta=TX.PREFIX_DELTA if self.prefix else TX.EIF_DELTA if self.eif else TX.DELTA,
                          verified_source_boot=self.manifest['source_boot'],
                          isolated_install=True, nv_hashes_checked=True, previous_dma_absent=True, physical_off_verified=True)
        if self.park or self.early:
            self.proof.update(rsra_delta=TX.EARLY_DELTA if self.early else TX.PARK_DELTA,
                              previous_loader_absent=True, old_leases_preserved=True)
        source = ROOT / 'out/pecm30-speech-cold-20261212/release-v11/payload/candidate'
        parent = ROOT / 'out/pecm30-ims-lhif-20261213/delta-v1'
        targets = {value: key for key, value in json.loads((parent / 'delta.json').read_bytes())['targets'].items()}
        heads = json.loads((ROOT / 'artifacts/pecm30-ims-lhif-20261213/heads.json').read_bytes())
        self.original = {}
        for name, record in json.loads((self.package / 'evidence/live.json').read_bytes()).items():
            path = self.root / name[1:]
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if path.name == 'lhif-active.json':
                path.write_bytes(TX.BUILD.canonical(dict(boot='7c5afb9c-8c2a-4feb-ae42-a8a6f1fbb1b2',
                    bundle=self.manifest['source'], delta=TX.PARENT.DELTA)))
            elif path.name in heads:
                path.write_text(heads[path.name])
            elif name in targets:
                shutil.copyfile(parent / 'candidate' / targets[name], path)
            else:
                relative = 'bundle' + name[len(TX.FILES.BASE):] if name.startswith(TX.FILES.BASE + '/') else 'install' + name
                shutil.copyfile(source / relative, path)
            path.chmod(int(record['mode'], 8))
            self.original[path] = TX.FILES.capture(path, False)

    def operation(self, checkpoint=None, boot=BOOT):
        return TX.RsraFiles(self.package, boot, lambda: self.proof, root=self.root, checkpoint=checkpoint,
                            eif=self.eif, prefix=self.prefix, park=self.park, early=self.early)

    def verify_original(self):
        for path, record in self.original.items():
            self.assertEqual(TX.FILES.capture(path, False), record)

    def test_round_trip(self):
        progress = []
        for rollback in (False, False, True):
            self.assertEqual(self.operation(progress.append).run(rollback=rollback),
                             self.manifest['source' if rollback else 'candidate'])
        expected = ['loader', 'runtime', 'plugin', 'pins', 'bundle'] if self.park or self.early else ['plugin', 'bundle']
        self.assertEqual(progress, [*expected, 'head', 'head', *reversed(expected)])
        self.verify_original()

    def test_each_interruption(self):
        for rollback in (False, True):
            for point in (*self.operation().order, 'head'):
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
                self.verify_original()

    def test_missing_guards(self):
        for key in self.proof:
            value = self.proof[key]
            self.proof[key] = False
            with self.assertRaises(ValueError):
                self.operation().run()
            self.proof[key] = value
        with self.assertRaises(ValueError):
            self.operation(boot=self.manifest['source_boot'])
        self.verify_original()

    def test_changed_parent(self):
        (self.operation().parent / 'lhif-active.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):
            self.operation().run()
        self.assertFalse(self.operation().state.exists())

    def test_distinct_revisions(self):
        for flags in range(16):
            eif, prefix, park, early = (bool(flags & bit) for bit in (1, 2, 4, 8))
            if (eif, prefix, park, early) != (self.eif, self.prefix, self.park, self.early):
                with self.assertRaises(ValueError):
                    TX.RsraFiles(self.package, BOOT, lambda: self.proof, root=self.root, eif=eif, prefix=prefix, park=park, early=early)
        correct = self.proof['rsra_delta']
        self.proof['rsra_delta'] = TX.DELTA if self.eif else TX.EIF_DELTA
        with self.assertRaises(ValueError):
            self.operation().run()
        self.proof['rsra_delta'] = correct
        for alternate in self.operation().alternates:
            alternate.mkdir()
            with self.assertRaises(ValueError):
                self.operation().run()
            alternate.rmdir()
        self.assertFalse(self.operation().state.exists())
        self.verify_original()

    def test_lock_and_revocation(self):
        with self.operation().locked(), self.assertRaises(BlockingIOError):
            self.operation().run()
        with self.assertRaises(ValueError):
            self.operation(lambda key: self.proof.update(previous_dma_absent=False)).run()
        self.proof['previous_dma_absent'] = True
        self.assertEqual(self.operation().position(), (1, False))
        self.operation().run(rollback=True)
        self.verify_original()


class EifTests(Tests):
    eif = True


class PrefixTests(Tests):
    prefix = True


class ParkTests(Tests):
    park = True

    def test_stale_registration_revision_refused(self):
        path = self.package / 'delta.json'
        path.write_bytes((ROOT / 'out/pecm30-ims-park-20261213/delta-v1/delta.json').read_bytes())
        with self.assertRaises(ValueError):
            self.operation()
        self.verify_original()

    def test_mixed_assets_refused(self):
        for name in ('candidate/runtime', 'candidate/loader', 'isolated/pecm30-dpmaif.ko',
                     'isolated/pecm30-ims-private.py', 'rollback/pins'):
            path = self.package / name
            content = path.read_bytes()
            path.write_bytes(content[:-1])
            with self.assertRaises(ValueError):
                self.operation().run()
            path.write_bytes(content)
        self.verify_original()


class EarlyTests(ParkTests):
    park = False
    early = True

    def test_observer_predecessor_refused(self):
        path = self.package / 'delta.json'
        path.write_bytes((ROOT / 'out/pecm30-ims-park-20261213/delta-v2/delta.json').read_bytes())
        with self.assertRaises(ValueError):
            self.operation()
        self.verify_original()


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(argv=[sys.argv[0], *sys.argv[3:]])
