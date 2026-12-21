#!/usr/bin/env python3
"""Build a local, byte-preserving MDOTA candidate from the pinned current image."""

import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import re
import resource
import stat
import subprocess
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-modem-sim-20261207/vendor-ril/live-vendor.erofs'
SOURCE_SIZE = 389038080
SOURCE_SHA256 = 'a8d147f28916ac676791c6dafdfc4bbc2a111700296e3d738df510d245a093b0'
OUT_ROOT = ROOT / 'out/pecm30-mdota-assets-20261211'
ARTIFACT_ROOT = ROOT / 'artifacts/pecm30-mdota-assets-20261211'
EVIDENCE_ROOT = ROOT / 'artifacts/pecm30-ims-init-chain-20261211'
DUMP = '/usr/bin/dump.erofs'
IMAGE_DIRECTORY = '/etc/mdota'
TARGET_DIRECTORY = '/vendor/etc/mdota'
REQUIRED = frozenset({
    'MTK_MD_OTA_CONFIG.ini',
    'MTK_OPOTA_GENERAL.mcfopota',
    'MTK_OPOTA_SBPID_1.mcfopota',
    'MTK_OTA_CMCC.mcfota',
})
MAX_FILES = 512
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_METADATA_BYTES = 128 * 1024
NAME_PATTERN = re.compile(r'MTK_[A-Za-z0-9_]+\.(?:ini|mcfopota|mcfota)', re.ASCII)
RUN_PATTERN = re.compile(r'[a-z][a-z0-9-]{0,63}', re.ASCII)
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def fingerprint(status):
    return (status.st_dev, status.st_ino, status.st_mode, status.st_nlink,
            status.st_size, status.st_mtime_ns, status.st_ctime_ns)


def digest_bytes(content):
    return hashlib.sha256(content).hexdigest()


def digest_fd(descriptor):
    digest = hashlib.sha256()
    offset = 0
    while offset < SOURCE_SIZE:
        content = os.pread(descriptor, min(1024 * 1024, SOURCE_SIZE - offset), offset)
        if not content:
            raise ValueError('source image was truncated while hashing')
        digest.update(content)
        offset += len(content)
    if os.pread(descriptor, 1, offset):
        raise ValueError('source image grew while hashing')
    return digest.hexdigest()


@contextmanager
def open_directory(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('directory must be absolute without traversal')
    descriptor = os.open('/', DIRECTORY_FLAGS)
    try:
        for component in path.parts[1:]:
            child = os.open(component, DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def private_root(path):
    with open_directory(path.parent) as parent:
        try:
            os.mkdir(path.name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
        descriptor = os.open(path.name, DIRECTORY_FLAGS, dir_fd=parent)
    try:
        status = os.fstat(descriptor)
        if status.st_uid != os.getuid() or stat.S_IMODE(status.st_mode) != 0o700:
            raise ValueError('output root must be owned by this user with mode 0700')
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def new_run(root, name):
    if not RUN_PATTERN.fullmatch(name):
        raise ValueError('run name must be a safe single basename')
    with private_root(root) as parent:
        os.mkdir(name, 0o700, dir_fd=parent)
        descriptor = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
    try:
        yield Path(f'/proc/self/fd/{descriptor}')
    finally:
        os.close(descriptor)


@contextmanager
def new_file(path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                         os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        yield stream


def write_new(path, content):
    with new_file(path) as stream:
        stream.write(content)


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode('utf-8')


def verify_source(descriptor, baseline):
    before = os.fstat(descriptor)
    named = SOURCE.stat(follow_symlinks=False)
    if fingerprint(before) != fingerprint(baseline) or fingerprint(named) != fingerprint(baseline):
        raise ValueError('source image changed or its pathname was replaced')
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise ValueError('source image must be a regular file without hardlinks')
    if before.st_size != SOURCE_SIZE:
        raise ValueError('source image size does not match the current-image pin')
    digest = digest_fd(descriptor)
    if digest != SOURCE_SHA256:
        raise ValueError('source image SHA256 does not match the current-image pin')
    if fingerprint(os.fstat(descriptor)) != fingerprint(baseline):
        raise ValueError('source image changed while hashing')
    if fingerprint(SOURCE.stat(follow_symlinks=False)) != fingerprint(baseline):
        raise ValueError('source image pathname changed while hashing')
    return digest


@contextmanager
def opened_source():
    with open_directory(SOURCE.parent) as parent:
        descriptor = os.open(SOURCE.name, READ_FLAGS, dir_fd=parent)
    try:
        baseline = os.fstat(descriptor)
        verify_source(descriptor, baseline)
        yield descriptor, baseline
    finally:
        os.close(descriptor)


def output_limit(limit):
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def dump_image(descriptor, arguments, limit, scratch):
    with tempfile.TemporaryFile(dir=scratch) as output, tempfile.TemporaryFile(dir=scratch) as errors:
        result = subprocess.run(
            [DUMP, *arguments, f'/proc/self/fd/{descriptor}'],
            stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
            pass_fds=(descriptor,), close_fds=True, timeout=30,
            env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'},
            preexec_fn=partial(output_limit, max(limit, 4096)),
        )
        output.seek(0)
        content = output.read(limit + 1)
        errors.seek(0)
        diagnostics = errors.read(4096)
    if result.returncode or len(content) > limit:
        raise ValueError(f'dump.erofs failed or exceeded output bound: {arguments!r}; '
                         f'rc={result.returncode}; {diagnostics!r}')
    return content


def metadata(text, path, kind):
    if not text.startswith(f'Path : {path}\n'):
        raise ValueError('unexpected dump.erofs inode path')
    size_match = re.search(r'^Size: ([0-9]+)  On-disk size: [0-9]+  ' + kind + r'$', text, re.M)
    inode_match = re.search(r'^NID: ([0-9]+)   Links: ([0-9]+)   Layout:', text, re.M)
    if not size_match or not inode_match:
        raise ValueError(f'expected {kind} inode metadata: {path}')
    return int(size_match[1]), int(inode_match[1]), int(inode_match[2])


def directory_entries(content):
    text = content.decode('ascii')
    directory_size, directory_inode, links = metadata(text, IMAGE_DIRECTORY, 'directory')
    if directory_size > MAX_METADATA_BYTES or links != 2:
        raise ValueError('MDOTA must be a bounded flat directory without subdirectories')
    lines = text.splitlines()
    headers = [index for index, line in enumerate(lines) if line.split() == ['NID', 'TYPE', 'FILENAME']]
    if len(headers) != 1:
        raise ValueError('unexpected dump.erofs directory listing')
    entries = {}
    seen_inodes = set()
    dots = set()
    folded = set()
    for line in lines[headers[0] + 1:]:
        if not line.strip():
            continue
        match = re.fullmatch(r'\s*([0-9]+)\s+([0-9]+)\s+(\S+)', line)
        if not match:
            raise ValueError('malformed directory entry')
        inode, entry_type, name = int(match[1]), int(match[2]), match[3]
        if name in ('.', '..'):
            if entry_type != 2 or name in dots or (name == '.' and inode != directory_inode):
                raise ValueError('invalid directory dot entry')
            dots.add(name)
            continue
        if len(name) > 128 or not NAME_PATTERN.fullmatch(name):
            raise ValueError('unsafe or unexpected MTK asset basename')
        if entry_type != 1:
            raise ValueError('links, nonregular entries and extra directories are forbidden')
        if name.casefold() in folded or inode in seen_inodes:
            raise ValueError('duplicate names or hardlinked inodes are forbidden')
        folded.add(name.casefold())
        seen_inodes.add(inode)
        entries[name] = inode
        if len(entries) > MAX_FILES:
            raise ValueError('MDOTA file count exceeds bound')
    if dots != {'.', '..'} or not REQUIRED.issubset(entries):
        raise ValueError('missing dot entries or required stock assets, including CMCC')
    return entries


def extract_assets(descriptor, scratch):
    listing = dump_image(descriptor, ['--ls', f'--path={IMAGE_DIRECTORY}'], MAX_METADATA_BYTES, scratch)
    entries = directory_entries(listing)
    assets = {}
    total = 0
    for name, expected_inode in sorted(entries.items()):
        path = f'{IMAGE_DIRECTORY}/{name}'
        details = dump_image(descriptor, [f'--path={path}'], MAX_METADATA_BYTES, scratch)
        size, inode, links = metadata(details.decode('ascii'), path, 'regular file')
        if inode != expected_inode or links != 1:
            raise ValueError('asset inode changed or has hardlinks')
        total += size
        if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError('MDOTA file or aggregate size exceeds bound')
        content = dump_image(descriptor, ['--cat', f'--path={path}'], size, scratch)
        if len(content) != size:
            raise ValueError('asset content length differs from inode metadata')
        assets[name] = content
    return assets


def read_evidence():
    records = {}
    documents = {}
    for name in ('device-fs-log.json', 'device-vendor-paths.json'):
        path = EVIDENCE_ROOT / name
        with open_directory(path.parent) as parent:
            descriptor = os.open(path.name, READ_FLAGS, dir_fd=parent)
        try:
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 1024 * 1024:
                raise ValueError('evidence must be a bounded regular file without links')
            content = os.pread(descriptor, before.st_size + 1, 0)
            if len(content) != before.st_size or fingerprint(os.fstat(descriptor)) != fingerprint(before):
                raise ValueError('evidence changed during read')
        finally:
            os.close(descriptor)
        documents[name] = json.loads(content)
        records[name] = {'path': str(path.relative_to(ROOT)), 'sha256': digest_bytes(content)}
    paths = documents['device-vendor-paths.json']['paths']
    if paths[TARGET_DIRECTORY].get('errno') != 2:
        raise ValueError('authoritative evidence does not confirm missing /vendor/etc/mdota')
    return records


def write_tree(work, assets):
    tree = work / 'tree'
    tree.mkdir(mode=0o700)
    for relative in ('vendor', 'vendor/etc', 'vendor/etc/mdota'):
        (tree / relative).mkdir(mode=0o700)
    for name, content in assets.items():
        write_new(tree / 'vendor/etc/mdota' / name, content)


def write_archive(path, assets):
    directories = ('vendor', 'vendor/etc', 'vendor/etc/mdota')
    files = {f'vendor/etc/mdota/{name}': content for name, content in assets.items()}
    with new_file(path) as stream, tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name in sorted((*directories, *files)):
            entry = tarfile.TarInfo(name)
            entry.uid = entry.gid = entry.mtime = 0
            entry.uname = entry.gname = 'root'
            if name in directories:
                entry.type = tarfile.DIRTYPE
                entry.mode = 0o555
                archive.addfile(entry)
            else:
                entry.mode = 0o444
                entry.size = len(files[name])
                archive.addfile(entry, io.BytesIO(files[name]))


def build(name='assets'):
    if not RUN_PATTERN.fullmatch(name):
        raise ValueError('run name must be a safe single basename')
    evidence = read_evidence()
    with opened_source() as (descriptor, baseline), new_run(OUT_ROOT, name) as work:
        with tempfile.TemporaryDirectory(prefix='scratch-', dir=work) as scratch:
            version = dump_image(descriptor, ['-V'], 4096, scratch).decode('ascii').strip()
            assets = extract_assets(descriptor, scratch)
        write_tree(work, assets)
        write_archive(work / 'mdota.tar', assets)
        archive_bytes = (work / 'mdota.tar').read_bytes()
        after_hash = verify_source(descriptor, baseline)
        manifest = {
            'schema': 1,
            'status': 'candidate-not-deployed',
            'local_only': True,
            'source': {
                'path': str(SOURCE.relative_to(ROOT)), 'size_bytes': SOURCE_SIZE,
                'sha256': SOURCE_SHA256, 'sha256_before': SOURCE_SHA256,
                'sha256_after': after_hash, 'identity_size_mtime_ctime_unchanged': True,
                'read_method': 'O_NOFOLLOW regular fd; pass_fds; /proc/self/fd; no Android binaries',
                'provenance': 'already captured current phone vendor EROFS; no other firmware used',
            },
            'mapping': {'image_directory': IMAGE_DIRECTORY, 'candidate_directory': TARGET_DIRECTORY,
                        'local_tree': 'tree/vendor/etc/mdota'},
            'extraction': {'tool': DUMP, 'version': version, 'method': 'bounded --ls, inode checks, --cat',
                           'max_files': MAX_FILES, 'max_file_bytes': MAX_FILE_BYTES,
                           'max_total_bytes': MAX_TOTAL_BYTES, 'contents_interpreted': False},
            'required_files': sorted(REQUIRED),
            'file_count': len(assets),
            'total_file_bytes': sum(map(len, assets.values())),
            'files': [{'name': filename, 'image_path': f'{IMAGE_DIRECTORY}/{filename}',
                       'target_path': f'{TARGET_DIRECTORY}/{filename}', 'size_bytes': len(content),
                       'sha256': digest_bytes(content)} for filename, content in sorted(assets.items())],
            'tar': {'path': 'mdota.tar', 'size_bytes': len(archive_bytes), 'sha256': digest_bytes(archive_bytes),
                    'format': 'ustar', 'uid': 0, 'gid': 0, 'uname': 'root', 'gname': 'root',
                    'file_mode': '0444', 'directory_mode': '0555', 'mtime': 0, 'order': 'ASCII path'},
            'local_permissions': {'directories': '0700', 'files': '0600'},
            'authoritative_read_only_evidence': evidence,
            'limitations': [
                'The captured target evidence shows missing T:\\MTK_* MDOTA accesses and '
                '/vendor/etc/mdota absent (ENOENT). This is a real missing prerequisite; '
                'it is not proven to be the sole registration root cause.',
                'Current runtime values, selected profiles, registration effects and policy applicability are unproven.',
                'Bytes are copied exactly; no INI, MCF, operator or modem policy is interpreted or changed.',
                'Any runtime use must occur before MD initialization in a separately gated maintenance stage.',
                'Candidate only: no deployment, installer, mounts, rootfs changes, auto-start, '
                'device access, services, network or NV writes are implemented.',
            ],
        }
        manifest_content = json_bytes(manifest)
        write_new(work / 'manifest.json', manifest_content)
        checksums = {'manifest.json': digest_bytes(manifest_content), 'mdota.tar': digest_bytes(archive_bytes)}
        checksums.update({f'tree/vendor/etc/mdota/{filename}': digest_bytes(content)
                          for filename, content in assets.items()})
        write_new(work / 'SHA256SUMS', ''.join(f'{digest}  {path}\n' for path, digest in sorted(checksums.items())).encode('ascii'))
    report = {
        'status': manifest['status'], 'output': str((OUT_ROOT / name).relative_to(ROOT)),
        'source_size_bytes': SOURCE_SIZE, 'source_sha256': SOURCE_SHA256,
        'source_sha256_after': after_hash, 'file_count': manifest['file_count'],
        'total_file_bytes': manifest['total_file_bytes'], 'tar_size_bytes': len(archive_bytes),
        'tar_sha256': manifest['tar']['sha256'], 'manifest_sha256': digest_bytes(manifest_content),
    }
    with new_run(ARTIFACT_ROOT, name) as log:
        write_new(log / 'build.json', json_bytes(report))
    return report


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', default='assets', help='new run basename under the fixed output and artifact roots')
    arguments = parser.parse_args()
    try:
        report = build(arguments.name)
    except (ValueError, OSError, KeyError, UnicodeError, subprocess.SubprocessError) as error:
        print(f'local MDOTA build refused: {error}', file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
