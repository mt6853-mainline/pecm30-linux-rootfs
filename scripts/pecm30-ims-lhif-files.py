#!/usr/bin/env python3
"""Guarded v11 delta transaction library; no CLI or live authority of its own."""

import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import uuid


DELTA = 'b460fa21aedd7a7b8d557164f415890f089d2f7aa435ee3c09a2181d25155f4d'
FILES_SHA = '2aa142bd74e83329fe40a73eeefc653f0503a62231b9059cc6abc485d5d4ef34'
ORDER = ('loader', 'plugin', 'pins', 'bundle')


def load_files():
    path = Path(__file__).absolute().with_name('pecm30-speech-cold-files.py')
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('untrusted cold transaction dependency')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != FILES_SHA or path.stat().st_nlink != 1:
        raise ValueError('wrong transaction primitives')
    spec = importlib.util.spec_from_file_location('lhif_files', path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


FILES = load_files()
BUILD = FILES.BUILD
require = FILES.require


class LhifFiles:
    target = FILES.ColdSpeechTransaction.target
    locked = FILES.ColdSpeechTransaction.locked

    def __init__(self, package, boot, guard, *, root=Path('/'), checkpoint=None):
        require(os.geteuid() == 0 and callable(guard) and str(uuid.UUID(boot)) == boot, 'isolated guard required')
        self.boot, self.guard = boot, guard
        self.checkpoint = checkpoint or (lambda key: None)
        self.root = BUILD.protected(Path(root).absolute())
        self.package = BUILD.protected(Path(package).absolute())
        self.manifest = BUILD.read_json(BUILD.read(self.package / 'delta.json', DELTA))
        require(self.manifest['source_boot'] != boot, 'cannot exchange the active source installation')
        self.targets = self.manifest['targets']
        self.parent = self.target(FILES.STATE_PARENT)
        self.head = self.parent / 'lhif-active.json'
        self.state = self.parent / ('lhif-' + DELTA)
        self.lock_descriptor = None
        self.cache = {}
        self.records = BUILD.read_json(self.payload('evidence/live.json'))
        self.receipt = BUILD.canonical({'boot': boot, 'delta': DELTA, 'bundle': self.manifest['candidate']})

    def payload(self, name):
        return BUILD.read(self.package / BUILD.relative(name), self.manifest['files'][name])

    def boundary(self):
        proof = FILES.ColdSpeechTransaction.boundary(self)
        require(proof.get('lhif_delta') == DELTA and proof.get('verified_source_boot') == self.manifest['source_boot'] and
                proof.get('nv_hashes_checked') is True and proof.get('isolated_install') is True,
                'missing new source, isolation or NV proof')
        return proof

    def verify_tree(self):
        expected = {'delta.json': DELTA, **self.manifest['files']}
        require(FILES.capture(self.package, False)['mode'] == 0o700, 'unsafe delta directory')
        for path in self.package.rglob('*'):
            name = path.relative_to(self.package).as_posix()
            observed = FILES.capture(path, False, self.cache)
            if observed['directory']:
                require(observed['mode'] == 0o700 and name in ('candidate', 'rollback', 'evidence', 'isolated'),
                        'unknown delta directory')
            else:
                require(name in expected and observed['sha256'] == expected.pop(name) and observed['mode'] == 0o600,
                        'delta file mismatch')
        require(not expected, 'incomplete package')

    def inventory(self):
        current = {}
        for name, reference in self.records.items():
            observed = FILES.capture(self.target(name), False, self.cache)
            require(not observed['directory'] and observed['gid'] == 0 and observed['mode'] == int(reference['mode'], 8),
                    'unexpected installed file permissions')
            if name not in self.targets.values():
                require(observed['sha256'] == reference['sha256'] and observed['bytes'] == reference['bytes'],
                        'predecessor or unchanged anchor changed: ' + name)
            current[name] = observed
        return current

    def prepare(self):
        require(FILES.capture(self.head) is None, 'previous LHIF deployment still marked')
        original = self.inventory()
        for key, name in self.targets.items():
            require(original[name]['sha256'] == self.manifest['files']['rollback/' + key] == self.records[name]['sha256'],
                    'not the exact v11 predecessor')
        work = self.parent / ('preparing-lhif-' + str(uuid.uuid4()))
        work.mkdir(mode=0o700)
        seeds = {}
        for key in ORDER:
            BUILD.write(work / key, self.payload('candidate/' + key))
            seeds[key] = FILES.capture(work / key, False)
            require(original[self.targets[key]]['dev'] == seeds[key]['dev'], 'cross-filesystem exchange prohibited')
        BUILD.write(work / 'receipt', self.receipt)
        BUILD.write(work / 'plan.json', BUILD.canonical({'before': original, 'seeds': seeds, 'boot': self.boot, 'delta': DELTA}))
        FILES.sync_directory(work)
        self.boundary()
        FILES.rename(work, self.state)
        FILES.sync_directory(self.parent)

    def position(self):
        self.boundary()
        require(FILES.capture(self.state, False)['mode'] == 0o700, 'unsafe transaction state')
        plan = BUILD.read_json(BUILD.read(self.state / 'plan.json'))
        require(plan['boot'] == self.boot and plan['delta'] == DELTA, 'foreign plan')
        current = self.inventory()
        flags = []
        for key in ORDER:
            name = self.targets[key]
            old, new = plan['before'][name], plan['seeds'][key]
            require(old['sha256'] == self.records[name]['sha256'] and new['sha256'] == self.manifest['files']['candidate/' + key] and
                    old['mode'] == new['mode'] == 0o600 and old['gid'] == new['gid'] == 0, 'corrupt swap plan')
            pair = current.pop(name), FILES.capture(self.state / key, False, self.cache)
            require(pair in ((old, new), (new, old)), 'foreign or replaced swap file')
            flags.append(pair == (new, old))
        require(all(plan['before'][name] == observed for name, observed in current.items()), 'anchor inode changed')
        moved = sum(flags)
        require(flags == [True] * moved + [False] * (len(ORDER) - moved), 'non-prefix deployment')
        published = FILES.capture(self.head) is not None
        receipt = self.head if published else self.state / 'receipt'
        require((not published or moved == len(ORDER)) and
                (not published or FILES.capture(self.state / 'receipt') is None) and
                FILES.capture(receipt, False)['mode'] == 0o600 and BUILD.read(receipt) == self.receipt,
                'publication marker does not match the exchange')
        return moved, published

    def publish(self, forward):
        pending = self.state / 'receipt'
        FILES.rename(pending if forward else self.head, self.head if forward else pending)
        FILES.sync_directory(self.parent)
        FILES.sync_directory(self.state)
        self.checkpoint('head')

    def run(self, *, rollback=False):
        with self.locked():
            self.verify_tree()
            if FILES.capture(self.state) is None:
                require(not rollback, 'no recorded transaction to roll back')
                self.prepare()
            moved, published = self.position()
            if rollback and published:
                self.publish(False)
                moved, published = self.position()
            target = 0 if rollback else len(ORDER)
            while moved != target:
                key = ORDER[moved - 1 if rollback else moved]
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
            require(self.position() == (target, not rollback), 'deployment proof incomplete')
            return self.manifest['source' if rollback else 'candidate']
