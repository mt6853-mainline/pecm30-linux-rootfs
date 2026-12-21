#!/usr/bin/env python3
"""Offline-testable cold RSRA exchange. No device or restart entry point."""

import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import uuid


DELTA = '72017faf8ef8d20f76aa5fa40b9df4064b43c41f4881a0e8755d48a0085e27f4'
EIF_DELTA = 'd33caf7123b2977f7725062feaac483b9e4727290474e67c3b711e562b173a8d'
PREFIX_DELTA = 'b72bbe50ca93159b0611e0994a73fca1c6bd7aa342f2e9d41a39fd44f9055667'
PARK_INITIAL = 'd3bf14dfc9327508c318f91568addcf37ba70a8d9e512dc16d21fc91c9a9bf02'
PARK_DELTA = 'a63fa2aec855d824cb7bc62a9da889496d1cbc2df51c96e5111d9ec664612db6'
EARLY_DELTA = '3e5afe54b8eaae6c6febe9f1bcdca1e4792f1f1bfea9945339569c8bd4a680ad'
ORDER = ('plugin', 'bundle')
PARK_ORDER = ('loader', 'runtime', 'plugin', 'pins', 'bundle')
SOURCE = Path(__file__).absolute().with_name('pecm30-ims-lhif-files.py')
for component in (SOURCE, *SOURCE.parents):
    metadata = component.lstat()
    if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
        raise ValueError('untrusted transaction dependency')
content = SOURCE.read_bytes()
if hashlib.sha256(content).hexdigest() != '3a25c317bfe6c8896efc4f33419d4e5608914b3a33d40ec79079a3362d8a87e5':
    raise ValueError('unrecognized LHIF transaction primitives')
SPEC = importlib.util.spec_from_file_location('rsra_parent', SOURCE)
PARENT = importlib.util.module_from_spec(SPEC)
exec(compile(content, str(SOURCE), 'exec'), PARENT.__dict__)
FILES, BUILD, require = PARENT.FILES, PARENT.BUILD, PARENT.require


class RsraFiles:
    target = PARENT.LhifFiles.target
    locked = PARENT.LhifFiles.locked
    inventory = PARENT.LhifFiles.inventory
    payload = PARENT.LhifFiles.payload
    publish = PARENT.LhifFiles.publish

    def __init__(self, package, boot, guard, *, root=Path('/'), checkpoint=None, eif=False, prefix=False, park=False, early=False):
        require(os.geteuid() == 0 and callable(guard) and str(uuid.UUID(boot)) == boot, 'isolated guard required')
        revisions = (eif, prefix, park, early)
        require(all(type(flag) is bool for flag in revisions) and sum(revisions) <= 1, 'explicit single revision required')
        self.delta = EARLY_DELTA if early else PARK_DELTA if park else PREFIX_DELTA if prefix else EIF_DELTA if eif else DELTA
        self.order = PARK_ORDER if park or early else ORDER
        self.boot, self.guard = boot, guard
        self.checkpoint = checkpoint or (lambda key: None)
        self.root = BUILD.protected(Path(root).absolute())
        self.package = BUILD.protected(Path(package).absolute())
        self.manifest = BUILD.read_json(BUILD.read(self.package / 'delta.json', self.delta))
        require(self.manifest['source_boot'] != boot and self.manifest['predecessor'] == PARENT.DELTA,
                'wrong predecessor or attempt to replace a running installation')
        self.targets = self.manifest['targets']
        require(set(self.targets) == set(self.order), 'unexpected files for revision')
        self.parent = self.target(FILES.STATE_PARENT)
        self.head = self.parent / 'rsra-active.json'
        self.state = self.parent / ('rsra-' + self.delta)
        self.alternates = [self.parent / ('rsra-' + digest) for digest in (DELTA, EIF_DELTA, PREFIX_DELTA, PARK_INITIAL, PARK_DELTA, EARLY_DELTA)
                           if digest != self.delta]
        self.lock_descriptor = None
        self.cache = {}
        self.records = BUILD.read_json(self.payload('evidence/live.json'))
        self.receipt = BUILD.canonical({'boot': boot, 'delta': self.delta, 'bundle': self.manifest['candidate']})

    def boundary(self):
        proof = FILES.ColdSpeechTransaction.boundary(self)
        require(not any(os.path.lexists(path) for path in self.alternates), 'other RSRA revision has a transaction')
        if self.delta in (PARK_DELTA, EARLY_DELTA):
            require(proof.get('previous_loader_absent') is True and proof.get('old_leases_preserved') is True,
                    'active loader or missing lease evidence')
        require(proof.get('rsra_delta') == self.delta and proof.get('verified_source_boot') == self.manifest['source_boot'] and
                proof.get('nv_hashes_checked') is True and proof.get('isolated_install') is True and
                proof.get('previous_dma_absent') is True and proof.get('physical_off_verified') is True,
                'missing physical isolation or source proof')
        return proof

    def verify_tree(self):
        expected = {'delta.json': self.delta, **self.manifest['files']}
        require(FILES.capture(self.package, False)['mode'] == 0o700, 'unsafe delta directory')
        for path in self.package.rglob('*'):
            name = path.relative_to(self.package).as_posix()
            observed = FILES.capture(path, False, self.cache)
            if observed['directory']:
                require(observed['mode'] == 0o700 and name in ('candidate', 'rollback', 'evidence', 'isolated'),
                        'unknown package directory')
            else:
                require(name in expected and observed['sha256'] == expected.pop(name) and observed['mode'] == 0o600,
                        'untrusted package file')
        require(not expected, 'incomplete package')

    def prepare(self):
        require(FILES.capture(self.head) is None, 'RSRA head already present')
        original = self.inventory()
        for key, name in self.targets.items():
            require(original[name]['sha256'] == self.manifest['files']['rollback/' + key] == self.records[name]['sha256'],
                    'not the deployed LHIF v1 source')
        work = self.parent / ('preparing-rsra-' + str(uuid.uuid4()))
        work.mkdir(mode=0o700)
        seeds = {}
        for key in self.order:
            BUILD.write(work / key, self.payload('candidate/' + key))
            seeds[key] = FILES.capture(work / key, False)
            require(original[self.targets[key]]['dev'] == seeds[key]['dev'], 'cross-device swap prohibited')
        BUILD.write(work / 'receipt', self.receipt)
        BUILD.write(work / 'plan.json', BUILD.canonical({'before': original, 'seeds': seeds, 'boot': self.boot, 'delta': self.delta}))
        FILES.sync_directory(work)
        self.boundary()
        FILES.rename(work, self.state)
        FILES.sync_directory(self.parent)

    def position(self):
        self.boundary()
        require(FILES.capture(self.state, False)['mode'] == 0o700, 'unsafe transaction state')
        plan = BUILD.read_json(BUILD.read(self.state / 'plan.json'))
        require(plan['boot'] == self.boot and plan['delta'] == self.delta, 'foreign plan')
        current = self.inventory()
        flags = []
        for key in self.order:
            name = self.targets[key]
            old, new = plan['before'][name], plan['seeds'][key]
            require(old['sha256'] == self.records[name]['sha256'] and new['sha256'] == self.manifest['files']['candidate/' + key] and
                    old['mode'] == new['mode'] == 0o600 and old['gid'] == new['gid'] == 0, 'corrupt swap plan')
            pair = current.pop(name), FILES.capture(self.state / key, False, self.cache)
            require(pair in ((old, new), (new, old)), 'foreign swap file')
            flags.append(pair == (new, old))
        require(all(plan['before'][name] == observed for name, observed in current.items()), 'anchor inode changed')
        moved = sum(flags)
        require(flags == [True] * moved + [False] * (len(self.order) - moved), 'non-prefix deployment')
        published = FILES.capture(self.head) is not None
        receipt = self.head if published else self.state / 'receipt'
        require((not published or moved == len(self.order)) and
                (not published or FILES.capture(self.state / 'receipt') is None) and
                FILES.capture(receipt, False)['mode'] == 0o600 and BUILD.read(receipt) == self.receipt,
                'publication marker does not match the exchange')
        return moved, published

    def run(self, *, rollback=False):
        with self.locked():
            self.verify_tree()
            if FILES.capture(self.state) is None:
                require(not rollback, 'no recorded transaction')
                self.prepare()
            moved, published = self.position()
            if rollback and published:
                self.publish(False)
                moved, published = self.position()
            target = 0 if rollback else len(self.order)
            while moved != target:
                key = self.order[moved - 1 if rollback else moved]
                path = self.target(self.targets[key])
                FILES.rename(path, self.state / key, exchange=True)
                FILES.sync_directory(path.parent)
                FILES.sync_directory(self.state)
                self.checkpoint(key)
                previous = moved
                moved, published = self.position()
                require(moved == previous + (-1 if rollback else 1), 'unexpected progress')
            if not rollback and not published:
                self.publish(True)
            require(self.position() == (target, not rollback), 'transaction proof incomplete')
            return self.manifest['source' if rollback else 'candidate']
