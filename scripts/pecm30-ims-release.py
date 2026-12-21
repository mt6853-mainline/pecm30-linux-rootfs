#!/usr/bin/env python3
"""Fixed-inventory IMS release validation and crash-recoverable filesystem transaction primitives."""

from contextlib import contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import time
import uuid


BASELINE = '33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5'
SERIAL = 'PECM30TEST000001'
BASE = '/var/lib/pecm30-radio-startup'
PLUGIN = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
RULE = '/etc/udev/rules.d/78-mm-pecm30-native.rules'
HELPER = '/usr/local/lib/pecm30-cellular-mm/pecm30-ims-shutdown.py'
DROPIN = '/etc/systemd/system/ModemManager.service.d/40-pecm30-ims-stop.conf'
MASK = '/etc/systemd/system/ModemManager.service'
OLD_RULE = 'f1f183155fe44d18ac88800b6cbc6fac71c1bac400f0836f49929664acb6e734'
TARGETS = (PLUGIN, RULE, HELPER, DROPIN)
PROFILE = {'activation': 'explicit-only', 'transport': 'existing-seven-anchor-native-MM-DLCI58',
           'interface': 'org.freedesktop.ModemManager1.Modem.Pecm30.Ims', 'business_validated': False}


def fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError('duplicate JSON field')
        result[name] = value
    return result


def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=fields)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protected(path, *, missing=False):
    for current in (path, *path.parents):
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if current == path and missing:
                continue
            raise
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('untrusted release path: ' + str(current))
        if current == path and stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1:
            raise ValueError('release file has multiple links')


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def atomic_bytes(path, data, mode=0o600):
    protected(path, missing=True)
    temporary = path.with_name('.pecm30-ims-' + str(uuid.uuid4()))
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()


def save(path, value):
    atomic_bytes(path, (json.dumps(value, indent=2, sort_keys=True) + '\n').encode())


def file_hash(path):
    protected(path, missing=True)
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError('expected regular release file')
    return digest(path)


def exchange(first, second):
    protected(first)
    protected(second)
    if first.stat().st_dev != second.stat().st_dev:
        raise ValueError('bundle exchange requires the same filesystem')
    library = ctypes.CDLL(None, use_errno=True)
    rename = library.renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    sync_directory(first.parent)
    sync_directory(second.parent)


def verify_tree(directory, inventory):
    for name, expected in inventory.items():
        relative = Path(name.lstrip('/'))
        if '..' in relative.parts or not relative.parts or '\\' in name:
            raise ValueError('noncanonical package path')
        path = directory / relative
        protected(path)
        if not path.is_file() or digest(path) != expected:
            raise ValueError('release asset mismatch: ' + name)


def verify_package(source, expected):
    protected(source / 'package.json')
    if digest(source / 'package.json') != expected:
        raise ValueError('explicit package digest mismatch')
    package = read_json(source / 'package.json')
    if (package['version'] != 1 or package['serial'] != SERIAL or package['baseline'] != BASELINE or
            package['profile'] != PROFILE or set(package['installed']) != set(TARGETS) or
            set(package['old_installed']) != set(TARGETS)):
        raise ValueError('unexpected IMS release identity/inventory')
    old = read_json(source / 'accepted-bundle.json')
    if digest(source / 'accepted-bundle.json') != BASELINE:
        raise ValueError('accepted baseline changed')
    expected_old = {PLUGIN: old['installed_files'][PLUGIN], RULE: OLD_RULE, HELPER: None, DROPIN: None}
    if package['old_installed'] != expected_old:
        raise ValueError('unsupported installed predecessor')
    verify_tree(source, package['files'])
    candidate = read_json(source / 'bundle/bundle.json')
    if package['candidate'] != digest(source / 'bundle/bundle.json'):
        raise ValueError('candidate bundle digest mismatch')
    wanted = json.loads(json.dumps(old))
    wanted['files']['pecm30-radio-boot.py'] = digest(source / 'bundle/pecm30-radio-boot.py')
    wanted['installed_files'].update(package['installed'])
    wanted['ims_control'] = PROFILE
    if candidate != wanted:
        raise ValueError('IMS bundle changed unrelated firmware, modules or startup policy')
    verify_tree(source / 'bundle', candidate['files'])
    verify_tree(source / 'install', candidate['installed_files'])
    return package


class FileTransaction:
    targets = TARGETS
    baseline = BASELINE
    package_verifier = staticmethod(verify_package)

    def __init__(self, source, package_hash, state, root=Path('/'), checkpoint=None):
        self.source = source
        self.package_hash = package_hash
        self.package = self.package_verifier(source, package_hash)
        self.state = state
        self.root = root
        self.base = root / BASE.lstrip('/')
        self.other = state / 'other-bundle'
        self.checkpoint = checkpoint or (lambda phase: None)

    def target(self, name):
        if name not in self.targets:
            raise ValueError('unmanaged installed path')
        return self.root / name.lstrip('/')

    def prepare(self, runtime):
        if digest(self.base / 'bundle.json') != self.baseline:
            raise ValueError('only the accepted complete bundle may be upgraded')
        old = read_json(self.base / 'bundle.json')
        verify_tree(self.base, old['files'])
        verify_tree(self.root, old['installed_files'])
        for name, expected in self.package['old_installed'].items():
            if file_hash(self.target(name)) != expected:
                raise ValueError('installed predecessor changed: ' + name)
        self.state.mkdir(mode=0o700)
        protected(self.state)
        (self.state / 'backup').mkdir(mode=0o700)
        modes = {}
        for index, name in enumerate(self.targets):
            target = self.target(name)
            modes[name] = stat.S_IMODE(target.stat().st_mode) if target.exists() else None
            if target.exists():
                shutil.copyfile(target, self.state / 'backup' / str(index))
                (self.state / 'backup' / str(index)).chmod(0o600)
                with (self.state / 'backup' / str(index)).open('rb') as backup:
                    os.fsync(backup.fileno())
        for path in self.base.rglob('*'):
            protected(path)
        shutil.copytree(self.base, self.other)
        for name in ('pecm30-radio-boot.py', 'bundle.json'):
            atomic_bytes(self.other / name, (self.source / 'bundle' / name).read_bytes())
        copied = list(self.other.rglob('*'))
        for path in copied:
            if path.is_file():
                with path.open('rb') as stream:
                    os.fsync(stream.fileno())
        for directory in reversed([self.other, *[path for path in copied if path.is_dir()]]):
            sync_directory(directory)
        save(self.state / 'journal.json', {'version': 1, 'package': self.package_hash, 'runtime': runtime,
                                         'modes': modes, 'phase': 'prepared', 'mask': None})
        sync_directory(self.state / 'backup')
        sync_directory(self.state)
        sync_directory(self.state.parent)

    def journal(self):
        protected(self.state / 'journal.json')
        result = read_json(self.state / 'journal.json')
        if result['version'] != 1 or result['package'] != self.package_hash or set(result['modes']) != set(self.targets):
            raise ValueError('transaction belongs to a different release')
        return result

    def record(self, **values):
        current = self.journal()
        current.update(values)
        save(self.state / 'journal.json', current)

    @contextmanager
    def lock(self, timeout=0, global_scope=False):
        directory = self.state.parent if global_scope else self.state
        protected(directory)
        path = directory / ('deployment.lock' if global_scope else 'lock')
        protected(path, missing=True)
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or stat.S_IMODE(metadata.st_mode) != 0o600:
                raise ValueError('unsafe transaction lock')
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
            yield
        finally:
            os.close(descriptor)

    def known(self):
        self.journal()
        for name in self.targets:
            if file_hash(self.target(name)) not in (self.package['old_installed'][name], self.package['installed'][name]):
                raise ValueError('unrecognized installed file; no overwrite: ' + name)
        observed = (digest(self.base / 'bundle.json'), digest(self.other / 'bundle.json'))
        if observed not in ((self.baseline, self.package['candidate']), (self.package['candidate'], self.baseline)):
            raise ValueError('unrecognized bundle exchange state')
        for directory in (self.base, self.other):
            manifest = read_json(directory / 'bundle.json')
            verify_tree(directory, manifest['files'])
        old = read_json(self.source / 'accepted-bundle.json')
        verify_tree(self.root, {name: value for name, value in old['installed_files'].items() if name not in self.targets})

    def installed_mode(self, name):
        return 0o644 if name in (RULE, DROPIN) else 0o600

    def apply(self):
        self.known()
        self.record(phase='applying')
        for name in self.targets:
            self.known()
            atomic_bytes(self.target(name), (self.source / 'install' / name.lstrip('/')).read_bytes(),
                         self.installed_mode(name))
            self.checkpoint('installed:' + name)
        if digest(self.base / 'bundle.json') == self.baseline:
            exchange(self.base, self.other)
            self.checkpoint('exchanged')
        self.verify(True)
        self.record(phase='applied')

    def verify(self, candidate):
        expected = self.package['candidate'] if candidate else self.baseline
        if digest(self.base / 'bundle.json') != expected:
            raise ValueError('active bundle version is inconsistent')
        manifest = read_json(self.base / 'bundle.json')
        verify_tree(self.base, manifest['files'])
        verify_tree(self.root, manifest['installed_files'])
        for name in self.targets:
            expected = self.package['installed' if candidate else 'old_installed'][name]
            if file_hash(self.target(name)) != expected:
                raise ValueError('installed IMS release is inconsistent')

    def restore(self):
        self.known()
        journal = self.journal()
        for index, name in enumerate(self.targets):
            expected = self.package['old_installed'][name]
            if expected is not None and digest(self.state / 'backup' / str(index)) != expected:
                raise ValueError('rollback backup changed')
        self.record(phase='restoring')
        for index, name in enumerate(self.targets):
            self.known()
            target = self.target(name)
            if self.package['old_installed'][name] is None:
                if target.exists():
                    target.unlink()
                    sync_directory(target.parent)
            else:
                atomic_bytes(target, (self.state / 'backup' / str(index)).read_bytes(), journal['modes'][name])
            self.checkpoint('restored:' + name)
        if digest(self.base / 'bundle.json') == self.package['candidate']:
            exchange(self.base, self.other)
            self.checkpoint('restored-bundle')
        self.verify(False)
        self.record(phase='restored')
