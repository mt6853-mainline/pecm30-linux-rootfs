#!/usr/bin/env python3
"""Immutable-plan speech file transactions. The CLI never installs or operates hardware."""

from contextlib import contextmanager
import ctypes
import fcntl
import grp
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import uuid


BUILDER_SHA = 'bdb5c9864f0908c3b17e2549a043241b193db628b1a950c48333b6d062b6380e'
BASE = '/var/lib/pecm30-radio-startup'
STATE_PARENT = '/var/lib/pecm30-ims-cold-upgrades'
MEDIA_BEFORE = {
    '/usr/local/bin/pecm30-audio-jack': ('fd3af37ef25bf5c105d59dee55b60ba93e7750bc8b3ad1a564c665ff8edc377a', 0o755),
    '/usr/share/wireplumber/scripts/monitors/alsa.lua': ('732e9093a22abe85bf8c4d4386920f29c5f9bf49c18212295ce1aecf24d39cbf', 0o644),
}
ANCHORS = {
    '/usr/share/wireplumber/wireplumber.conf': '9a886bc8b4e7f2bced130cfd57312658ff983596b1c81c2124f46652894b3a53',
    '/usr/lib/systemd/system/ModemManager.service': '5dc77fc78a3e766f0f651943b7787ee091538ef4f0d963ff8b375fbb1fcd8305',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_builder():
    path = Path(__file__).with_name('build-pecm30-speech-cold-payload.py')
    for component in (*reversed(path.parents), path):
        metadata = component.lstat()
        require(metadata.st_uid in (0, os.geteuid()) and not metadata.st_mode & 0o022 and
                not stat.S_ISLNK(metadata.st_mode), 'unsafe speech transaction dependency')
    content = path.read_bytes()
    require(path.stat().st_nlink == 1 and hashlib.sha256(content).hexdigest() == BUILDER_SHA,
            'speech payload verifier changed before import')
    specification = importlib.util.spec_from_file_location('speech_cold_payload_files', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


BUILD = load_builder()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def rename(first, second, exchange=False):
    BUILD.protected(first)
    BUILD.protected(second, missing=True)
    library = ctypes.CDLL(None, use_errno=True)
    operation = library.renameat2
    operation.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    operation.restype = ctypes.c_int
    if operation(-100, os.fsencode(first), -100, os.fsencode(second), 2 if exchange else 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def capture(path, missing=True, content_cache=None):
    BUILD.protected(path, missing=missing)
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        require(missing, 'missing speech transaction object')
        return None
    directory = stat.S_ISDIR(metadata.st_mode)
    require(metadata.st_uid == 0 and not metadata.st_mode & 0o022 and
            not metadata.st_mode & (0o4000 if directory else 0o6000),
            'speech file object must remain root-owned and non-shared-writable')
    require(directory or stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1, 'unsafe speech file object type')
    result = {'dev': metadata.st_dev, 'ino': metadata.st_ino, 'mode': stat.S_IMODE(metadata.st_mode),
              'uid': metadata.st_uid, 'gid': metadata.st_gid, 'directory': directory}
    if not directory:
        require('security.capability' not in os.listxattr(path),
                'speech file transaction refuses executable file capabilities')
        fingerprint = (metadata.st_dev, metadata.st_ino, metadata.st_uid, metadata.st_gid, metadata.st_mode,
                       metadata.st_nlink, metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)
        cached = content_cache.get(fingerprint) if content_cache is not None and metadata.st_size > 65536 else None
        if cached is None:
            content = BUILD.read(path)
            cached = (BUILD.digest(content), len(content))
        after = path.lstat()
        require(fingerprint == (after.st_dev, after.st_ino, after.st_uid, after.st_gid, after.st_mode,
                                 after.st_nlink, after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'speech file changed during capture')
        if content_cache is not None and metadata.st_size > 65536:
            content_cache[fingerprint] = cached
        result.update(sha256=cached[0], bytes=cached[1], mtime_ns=metadata.st_mtime_ns)
    return result


def tree(directory, expected, content_cache=None):
    BUILD.protected(directory)
    files = {str(path.relative_to(directory)) for path in directory.rglob('*') if not path.is_dir()}
    require(files == set(expected) | {'bundle.json'}, 'unknown radio bundle member')
    directories = {str(parent) for name in files for parent in Path(name).parents if str(parent) != '.'}
    require({str(path.relative_to(directory)) for path in directory.rglob('*') if path.is_dir()} == directories,
            'unknown radio bundle directory')
    result = {'.': capture(directory, False)}
    for path in sorted(directory.rglob('*')):
        result[str(path.relative_to(directory))] = capture(path, False, content_cache)
    for name, identity in expected.items():
        require(result[name].get('sha256') == identity, 'radio bundle content changed')
    return result


class ColdSpeechTransaction:
    def __init__(self, payload, identity, transaction, expected_boot, *, root=Path('/'), guard=None, checkpoint=None):
        require(os.geteuid() == 0, 'speech cold file operations require root')
        require(str(uuid.UUID(transaction)) == transaction and str(uuid.UUID(expected_boot)) == expected_boot,
                'explicit canonical transaction and current boot IDs are required')
        require(callable(guard), 'a fresh physical/NV/media guard is required; no implicit live deployment')
        self.payload = BUILD.protected(Path(payload).absolute())
        BUILD.verify(self.payload, identity)
        self.identity, self.boot = identity, expected_boot
        self.transaction = transaction
        self.root = BUILD.protected(Path(root).absolute())
        self.parent = self.root / STATE_PARENT.lstrip('/')
        self.state = self.parent / transaction
        self.head = self.parent / 'speech-active.json'
        self.guard, self.checkpoint = guard, checkpoint or (lambda phase: None)
        self.manifest = BUILD.read_json(BUILD.read(self.payload / 'speech-payload.json', identity))
        self.floor = BUILD.read_json(BUILD.read(self.payload / 'prerequisite/apn/nv-floor/bundle/bundle.json'))
        self.candidate = BUILD.read_json(BUILD.read(self.payload / 'candidate/bundle/bundle.json'))
        self.base = self.target(BASE)
        self.plan = None
        self.lock_descriptor = None
        self.audio_gid = grp.getgrnam('audio').gr_gid
        self.bundle_cache = {}

    def target(self, name):
        require(name.startswith('/') and name != '/' and '/' + BUILD.relative(name[1:]) == name,
                'noncanonical speech installation target')
        return self.root / name[1:]

    def boundary(self):
        proof = self.guard()
        require(type(proof) is dict and proof.get('boot') == self.boot and proof.get('serial') == BUILD.SERIAL and
                proof.get('original_nv_readonly') is True and proof.get('media_quiescent') is True and
                proof.get('user_managers_masked') is True, 'speech cold guard did not prove the current physical scope')
        if self.lock_descriptor is not None:
            current = os.fstat(self.lock_descriptor)
            named = (self.parent / 'deployment.lock').lstat()
            require(current.st_ino == named.st_ino and current.st_dev == named.st_dev and
                    current.st_uid == 0 and current.st_gid == 0 and stat.S_IMODE(current.st_mode) == 0o600 and
                    stat.S_ISREG(current.st_mode) and current.st_nlink == 1 and current.st_size == 0,
                    'global cold file lock was replaced')
        return proof

    @contextmanager
    def locked(self):
        self.boundary()
        parent = capture(self.parent, False)
        require(parent['directory'] and parent['mode'] == 0o700 and parent['gid'] == 0, 'unsafe cold state parent')
        path = self.parent / 'deployment.lock'
        BUILD.protected(path, missing=True)
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            self.lock_descriptor = descriptor
            self.boundary()
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            self.lock_descriptor = None
            os.close(descriptor)

    def quiet_directories(self):
        for name, allowed in (('/var/lib/pecm30-speech-owner', {'owner.lock'}),
                              ('/var/lib/pecm30-speech-media', {'owner.lock'}),
                              ('/run/pecm30-audio', {'route.lock'})):
            path = self.target(name)
            metadata = capture(path)
            if metadata is None:
                continue
            specification = self.manifest['runtime_directories'][name]
            group = self.audio_gid if specification['group'] == 'audio' else 0
            require(metadata['directory'] and metadata['mode'] == int(specification['mode'], 8) and metadata['gid'] == group,
                    'unsafe existing speech ownership directory')
            require({entry.name for entry in path.iterdir()} <= allowed, 'unknown or interrupted speech ownership marker')
            for entry in path.iterdir():
                metadata = capture(entry, False)
                mode = 0o600 if name.endswith('-owner') else 0o640
                require(not metadata['directory'] and metadata['bytes'] == 0 and metadata['mode'] == mode and metadata['gid'] == group,
                        'unsafe speech ownership lock')
                descriptor = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(descriptor)

    def desired_files(self):
        result = {}
        for name, specification in self.manifest['installed_files'].items():
            content = BUILD.read(self.payload / 'candidate/install' / name.lstrip('/'), specification['sha256'])
            result[name] = (content, int(specification['mode'], 8), 0)
        for name, specification in self.manifest['runtime_files'].items():
            if not name.startswith('/run/'):
                result[name] = (b'', int(specification['mode'], 8), self.audio_gid)
        return result

    def seed_file(self, path, content, mode, group):
        BUILD.write(path, content)
        os.chown(path, 0, group)
        path.chmod(mode)
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return capture(path, False)

    def prepare(self):
        require(capture(self.head) is None, 'another speech cold transaction owns the deployment head')
        self.quiet_directories()
        expected_floor = BUILD.digest(BUILD.read(self.payload / 'prerequisite/apn/nv-floor/bundle/bundle.json'))
        require(BUILD.digest(BUILD.read(self.base / 'bundle.json')) == expected_floor,
                'the persistent NV-protection floor must be installed first')
        original_tree = tree(self.base, self.floor['files'], self.bundle_cache)
        desired = self.desired_files()
        anchors = {}
        before_files = {}
        for name, (content, mode, group) in desired.items():
            before = capture(self.target(name))
            expected = self.floor['installed_files'].get(name)
            if name in MEDIA_BEFORE:
                expected, old_mode = MEDIA_BEFORE[name]
                require(before is not None and before['mode'] == old_mode and before['gid'] == 0, 'media predecessor mode changed')
            if name == '/var/lib/pecm30-speech-media/owner.lock':
                require(before is None or before['sha256'] == BUILD.digest(b'') and before['mode'] == mode and before['gid'] == group,
                        'unknown public media owner lock')
            else:
                require((before or {}).get('sha256') == expected, 'unexpected installed speech predecessor: ' + name)
                require(before is None or before['gid'] == 0, 'installed speech predecessor group changed')
            before_files[name] = before
        for name, expected in ANCHORS.items():
            metadata = capture(self.target(name), False)
            require(metadata.get('sha256') == expected and metadata['mode'] == 0o644 and metadata['gid'] == 0,
                    'base WP or MM service anchor changed')
            anchors[name] = metadata
        work = self.state.with_name(self.state.name + '.prepare')
        require(not work.exists() and not work.is_symlink(), 'interrupted private preparation must not be overwritten')
        work.mkdir(mode=0o700)
        for name in ('files', 'directories', 'markers'):
            (work / name).mkdir(mode=0o700)
        device = self.parent.stat().st_dev
        require(self.base.stat().st_dev == device, 'radio bundle and durable state must share a filesystem')
        directories = {str(parent) for name in desired for parent in Path(name).parents if str(parent) != '/'}
        directories |= {name for name in self.manifest['runtime_directories'] if not name.startswith('/run/')}
        directory_records = {}
        for index, name in enumerate(sorted(directories, key=lambda value: (value.count('/'), value))):
            specification = self.manifest['runtime_directories'].get(name)
            mode = int(specification['mode'], 8) if specification else 0o755
            group = self.audio_gid if specification and specification['group'] == 'audio' else 0
            before = capture(self.target(name))
            if before is not None:
                require(before['directory'] and before['dev'] == device, 'persistent speech parent is not on the durable filesystem')
                if specification:
                    require(before['mode'] == mode and before['gid'] == group, 'existing speech directory policy changed')
                directory_records[name] = {'before': before, 'after': None, 'seed': None}
                continue
            seed = 'directories/' + str(index)
            (work / seed).mkdir(mode=0o700)
            os.chown(work / seed, 0, group)
            (work / seed).chmod(mode)
            sync_directory(work / seed)
            directory_records[name] = {'before': None, 'after': capture(work / seed, False), 'seed': seed}
        operations = {}
        for index, (name, (content, mode, group)) in enumerate(desired.items()):
            before = before_files[name]
            if before is not None and all(before[key] == value for key, value in
                                          (('sha256', BUILD.digest(content)), ('mode', mode), ('gid', group))):
                anchors[name] = before
                continue
            require(before is None or before['dev'] == device, 'persistent speech file spans filesystems')
            seed = 'files/' + str(index)
            after = self.seed_file(work / seed, content, mode, group)
            operations[name] = {'before': before, 'after': after, 'seed': seed}
        bundle = work / 'bundle'
        bundle.mkdir(mode=0o700)
        for name in (*self.candidate['files'], 'bundle.json'):
            BUILD.write(bundle / name, BUILD.read(self.payload / 'candidate/bundle' / name))
        for directory in sorted((path for path in bundle.rglob('*') if path.is_dir()), reverse=True):
            sync_directory(directory)
        sync_directory(bundle)
        markers = {}
        for name in ('head', 'rollback', 'applied', 'restored'):
            content = BUILD.canonical({'payload': self.identity, 'transaction': self.transaction, 'kind': name})
            seed = 'markers/' + name
            markers[name] = {'seed': seed, 'after': self.seed_file(work / seed, content, 0o600, 0)}
        plan = {'schema': 'pecm30-speech-cold-file-plan-v1', 'payload': self.identity, 'transaction': self.transaction,
                'prepared_boot': self.boot, 'audio_gid': self.audio_gid, 'directories': directory_records,
                'files': operations, 'anchors': anchors, 'markers': markers,
                'bundle': {'before': original_tree, 'after': tree(bundle, self.candidate['files'], self.bundle_cache)}}
        content = BUILD.canonical(plan)
        BUILD.write(work / 'plan.json', content)
        BUILD.write(work / 'plan.sha256', (BUILD.digest(content) + '\n').encode())
        for name in ('files', 'directories', 'markers', ''):
            sync_directory(work / name)
        self.boundary()
        self.checkpoint('prepared-private')
        rename(work, self.state)
        self.checkpoint('published-plan')
        sync_directory(self.parent)

    def load_plan(self):
        metadata = capture(self.state, False)
        require(metadata['directory'] and metadata['mode'] == 0o700 and metadata['gid'] == 0, 'unsafe private speech transaction')
        for name in ('plan.json', 'plan.sha256'):
            metadata = capture(self.state / name, False)
            require(metadata['mode'] == 0o600 and metadata['gid'] == 0 and not metadata['directory'], 'unsafe immutable speech plan file')
        for name in ('files', 'directories', 'markers'):
            metadata = capture(self.state / name, False)
            require(metadata['mode'] == 0o700 and metadata['gid'] == 0 and metadata['directory'], 'unsafe private speech seed directory')
        content = BUILD.read(self.state / 'plan.json')
        require(BUILD.read(self.state / 'plan.sha256') == (BUILD.digest(content) + '\n').encode(), 'immutable speech plan seal mismatch')
        self.plan = BUILD.read_json(content)
        require(set(self.plan) == {'schema', 'payload', 'transaction', 'prepared_boot', 'audio_gid', 'directories',
                                   'files', 'anchors', 'markers', 'bundle'} and
                self.plan['schema'] == 'pecm30-speech-cold-file-plan-v1' and self.plan['payload'] == self.identity and
                self.plan['transaction'] == self.transaction and self.plan['audio_gid'] == self.audio_gid,
                'speech transaction plan belongs to another payload or ownership policy')
        desired = self.desired_files()
        require(set(self.plan['files']) | set(self.plan['anchors']) == set(desired) | set(ANCHORS) and
                not set(self.plan['files']) & set(self.plan['anchors']), 'speech file plan inventory changed')
        indexes = {name: index for index, name in enumerate(desired)}
        for name, record in self.plan['files'].items():
            require(record['seed'] == 'files/' + str(indexes[name]) and record['after']['directory'] is False and
                    record['after']['uid'] == 0 and record['after']['sha256'] == BUILD.digest(desired[name][0]) and
                    record['after']['mode'] == desired[name][1] and record['after']['gid'] == desired[name][2], 'speech file plan target changed')
            expected = self.floor['installed_files'].get(name)
            if name in MEDIA_BEFORE:
                expected = MEDIA_BEFORE[name][0]
            if name == '/var/lib/pecm30-speech-media/owner.lock':
                expected = BUILD.digest(b'') if record['before'] is not None else None
            require((record['before'] or {}).get('sha256') == expected, 'speech file plan predecessor changed')
        for name, metadata in self.plan['anchors'].items():
            expected = ANCHORS[name] if name in ANCHORS else BUILD.digest(desired[name][0])
            require(metadata.get('sha256') == expected and metadata['directory'] is False and metadata['uid'] == 0,
                    'unchanged speech plan anchor content changed')
        directories = {str(parent) for name in desired for parent in Path(name).parents if str(parent) != '/'}
        directories |= {name for name in self.manifest['runtime_directories'] if not name.startswith('/run/')}
        require(set(self.plan['directories']) == directories, 'speech directory plan inventory changed')
        for index, name in enumerate(sorted(directories, key=lambda value: (value.count('/'), value))):
            record = self.plan['directories'][name]
            if record['before'] is None:
                specification = self.manifest['runtime_directories'].get(name)
                mode = int(specification['mode'], 8) if specification else 0o755
                group = self.audio_gid if specification and specification['group'] == 'audio' else 0
                require(record['seed'] == 'directories/' + str(index) and record['after']['mode'] == mode and
                        record['after']['uid'] == 0 and record['after']['gid'] == group and record['after']['directory'] is True,
                        'speech directory plan publication changed')
            else:
                require(record['after'] is None and record['seed'] is None and record['before']['directory'] is True and
                        record['before']['uid'] == 0, 'speech directory plan predecessor changed')
        require(set(self.plan['markers']) == {'head', 'rollback', 'applied', 'restored'}, 'speech plan markers changed')
        for name, record in self.plan['markers'].items():
            content = BUILD.canonical({'payload': self.identity, 'transaction': self.transaction, 'kind': name})
            require(record['seed'] == 'markers/' + name and record['after']['sha256'] == BUILD.digest(content) and
                    record['after']['mode'] == 0o600 and record['after']['uid'] == record['after']['gid'] == 0 and
                    record['after']['directory'] is False, 'speech transaction marker binding changed')

    def marker(self, name):
        record = self.plan['markers'][name]
        target = self.head if name == 'head' else self.state / (name + '.marker')
        seed = self.state / BUILD.relative(record['seed'])
        first, second = capture(seed), capture(target)
        require((first, second) in ((record['after'], None), (None, record['after'])), 'unknown speech transaction marker or head')
        return second is not None

    def publish_marker(self, name):
        if not self.marker(name):
            self.boundary()
            record = self.plan['markers'][name]
            target = self.head if name == 'head' else self.state / (name + '.marker')
            source = self.state / record['seed']
            rename(source, target)
            self.checkpoint('marker:' + name)
            sync_directory(source.parent)
            sync_directory(target.parent)

    def positions(self):
        self.boundary()
        self.quiet_directories()
        allowed = {'plan.json', 'plan.sha256', 'files', 'directories', 'markers', 'bundle',
                   'rollback.marker', 'applied.marker', 'restored.marker'}
        require({entry.name for entry in self.state.iterdir()} <= allowed, 'unknown private speech transaction entry')
        for directory, names in (
                ('files', {Path(record['seed']).name for record in self.plan['files'].values()}),
                ('directories', {Path(record['seed']).name for record in self.plan['directories'].values() if record['seed']}),
                ('markers', set(self.plan['markers']))):
            require({entry.name for entry in (self.state / directory).iterdir()} <= names,
                    'unknown private speech transaction seed')
        for name, expected in self.plan['anchors'].items():
            require(capture(self.target(name), False) == expected, 'unchanged speech predecessor anchor changed')
        results = {}
        for name, record in self.plan['directories'].items():
            target = capture(self.target(name))
            if record['before'] is not None:
                require(target == record['before'], 'speech parent directory identity changed')
                continue
            seed = capture(self.state / record['seed'])
            require((target, seed) in ((None, record['after']), (record['after'], None)), 'unknown speech directory publication')
            results[name] = target is not None
            if target is not None:
                allowed = {Path(entry).name for entry in (*self.plan['directories'], *self.desired_files()) if str(Path(entry).parent) == name}
                require({entry.name for entry in self.target(name).iterdir()} <= allowed, 'foreign entry in a transaction-created speech directory')
            else:
                require(not any((self.state / record['seed']).iterdir()), 'unpublished speech directory is not empty')
        for name, record in self.plan['files'].items():
            target, seed = capture(self.target(name)), capture(self.state / record['seed'])
            require((target, seed) in ((record['before'], record['after']), (record['after'], record['before'])),
                    'unknown speech file exchange or metadata: ' + name)
            results[name] = target == record['after']
        base_hash = BUILD.digest(BUILD.read(self.base / 'bundle.json'))
        before_hash = self.plan['bundle']['before']['bundle.json']['sha256']
        after_hash = self.plan['bundle']['after']['bundle.json']['sha256']
        require(base_hash in (before_hash, after_hash), 'unknown speech radio bundle version')
        results['bundle'] = base_hash == after_hash
        for directory, expected, inventory in (
                (self.base, self.plan['bundle']['after' if results['bundle'] else 'before'], self.candidate['files'] if results['bundle'] else self.floor['files']),
                (self.state / 'bundle', self.plan['bundle']['before' if results['bundle'] else 'after'], self.floor['files'] if results['bundle'] else self.candidate['files'])):
            require(tree(directory, inventory, self.bundle_cache) == expected, 'speech bundle inode or metadata changed')
        return results

    def move_file(self, name, record, forward):
        positions = self.positions()
        if positions[name] == forward:
            return
        source, target = self.state / record['seed'], self.target(name)
        if record['before'] is not None:
            rename(source, target, exchange=True)
        else:
            rename(source if forward else target, target if forward else source)
        self.checkpoint(('installed:' if forward else 'restored:') + name)
        sync_directory(source.parent)
        sync_directory(target.parent)

    def ordered_files(self):
        def order(name):
            if name in self.manifest['runtime_files']:
                return (0, name)
            if name.startswith('/usr/lib/tmpfiles.d/'):
                return (2, name)
            return (1, name)
        return [(name, self.plan['files'][name]) for name in sorted(self.plan['files'], key=order)]

    def run(self, rollback=False):
        with self.locked():
            if not self.state.exists():
                work = self.state.with_name(self.state.name + '.prepare')
                if work.exists() or work.is_symlink():
                    target = self.state
                    try:
                        self.state = BUILD.protected(work)
                        self.load_plan()
                        require(not any(self.positions().values()) and
                                not any(self.marker(name) for name in self.plan['markers']),
                                'unpublished speech preparation is not pristine')
                    finally:
                        self.state = target
                    self.boundary()
                    rename(work, target)
                    sync_directory(target.parent)
                else:
                    require(not rollback, 'cannot roll back an unknown speech transaction')
                    self.prepare()
            self.load_plan()
            current = self.positions()
            reversing = self.marker('rollback')
            applied = self.marker('applied')
            if self.marker('restored'):
                require(rollback and reversing, 'a reverted speech transaction cannot be reapplied')
                require(not any(current.values()), 'restored speech marker is inconsistent')
                self.release_head()
                return {'phase': 'restored', 'payload': self.identity, 'NV_floor_retained': True}
            require(not applied or reversing or all(current.values()), 'applied speech marker is inconsistent')
            require(self.marker('head') or not (applied or reversing or any(current.values())),
                    'a changed speech transaction cannot reclaim a missing head')
            self.publish_marker('head')
            if rollback:
                self.publish_marker('rollback')
                for name, record in reversed(self.ordered_files()):
                    self.move_file(name, record, False)
                if self.positions()['bundle']:
                    rename(self.base, self.state / 'bundle', exchange=True)
                    self.checkpoint('restored-bundle')
                    sync_directory(self.base.parent)
                    sync_directory(self.state)
                for name, record in reversed(list(self.plan['directories'].items())):
                    if record['before'] is None and capture(self.target(name)) is not None:
                        self.positions()
                        require(not any(self.target(name).iterdir()), 'rollback cannot remove a nonempty speech directory')
                        rename(self.target(name), self.state / record['seed'])
                        self.checkpoint('restored-directory:' + name)
                        sync_directory(self.target(name).parent)
                        sync_directory(self.state / 'directories')
                require(not any(self.positions().values()), 'speech rollback is incomplete')
                self.publish_marker('restored')
                self.release_head()
                return {'phase': 'restored', 'payload': self.identity, 'NV_floor_retained': True}
            require(not self.marker('rollback'), 'speech rollback intent forbids resuming installation')
            for name, record in self.plan['directories'].items():
                if record['before'] is None and capture(self.target(name)) is None:
                    self.positions()
                    rename(self.state / record['seed'], self.target(name))
                    self.checkpoint('directory:' + name)
                    sync_directory(self.target(name).parent)
                    sync_directory(self.state / 'directories')
            for name, record in self.ordered_files():
                self.move_file(name, record, True)
            if not self.positions()['bundle']:
                rename(self.base, self.state / 'bundle', exchange=True)
                self.checkpoint('exchanged-bundle')
                sync_directory(self.base.parent)
                sync_directory(self.state)
            require(all(self.positions().values()), 'speech installation is incomplete')
            self.publish_marker('applied')
            return {'phase': 'installed-inactive', 'payload': self.identity, 'speech_enabled': False,
                    'hardware_started': False, 'runtime_tmpfiles_on_normal_boot_required': True}

    def release_head(self):
        if self.marker('head'):
            self.boundary()
            rename(self.head, self.state / self.plan['markers']['head']['seed'])
            self.checkpoint('released-head')
            sync_directory(self.parent)
            sync_directory(self.state / 'markers')


if __name__ == '__main__':
    print(json.dumps({'install': False, 'execute_cli': False, 'hardware_access': False,
                      'required': 'explicit verified payload, durable NV floor, fresh masked-boot/NV/media guard and maintenance authorization'}))
