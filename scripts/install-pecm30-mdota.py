#!/usr/bin/env python3
"""Install original MDOTA bytes in a fresh radio-masked boot, with explicit rollback."""

import argparse
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile


SOURCE = Path(__file__).resolve().parent
MANIFEST_HASH = 'd086230066ed41ddf504f06e9ed790e0fe716e7fba676cee4dba1ed03e0217cf'
TAR_HASH = 'b75733e6fc00d1a25e1678643d91280c899c30f90137233f2221e5e26f02f7f3'
HANDOFF_HASH = 'ea744a9bc2e1e1e1a433f3473ec7508f4c2c0c489f920f77195a4c341f1077a6'
GATE_HASH = 'eb6b4d7aab1401b7e68945d7c8ea8f44bb910e382cfff8e715a07f329697da24'
STATE = Path('/var/lib/pecm30-mdota-20261211')
TARGET = Path('/vendor/etc/mdota')
TREE = STATE / 'tree'
UNIT = Path('/etc/systemd/system/vendor-etc-mdota.mount')
DROPIN = Path('/etc/systemd/system/pecm30-radio-start.service.d/50-mdota.conf')
UNIT_CONTENT = ('[Unit]\nDescription=Original PECM30 modem OTA assets (read-only)\n'
                'Before=pecm30-radio-start.service\n\n[Mount]\n'
                'What=/var/lib/pecm30-mdota-20261211/tree\nWhere=/vendor/etc/mdota\n'
                'Type=none\nOptions=bind,ro,nosuid,nodev,noexec\n').encode()
DROPIN_CONTENT = ('[Unit]\nRequires=vendor-etc-mdota.mount\n'
                  'After=vendor-etc-mdota.mount\n').encode()


def protected(path, missing=False):
    for component in (*reversed(path.parents), path):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('unprotected path: ' + str(component))


def digest(content):
    return hashlib.sha256(content).hexdigest()


def checked(path, expected):
    protected(path)
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_size > 256 * 1024:
        raise ValueError('unsafe bounded regular input: ' + str(path))
    content = path.read_bytes()
    if digest(content) != expected:
        raise ValueError('pinned input mismatch: ' + str(path))
    return content


def assets():
    manifest = json.loads(checked(SOURCE / 'manifest.json', MANIFEST_HASH))
    checked(SOURCE / 'mdota.tar', TAR_HASH)
    records = manifest['files']
    if manifest['file_count'] != 167 or manifest['total_file_bytes'] != 18136 or len(records) != 167:
        raise ValueError('unexpected MDOTA inventory')
    names = [record['name'] for record in records]
    if len(set(names)) != len(names) or any(not re.fullmatch(r'MTK_[A-Za-z0-9_]+\.(ini|mcfopota|mcfota)', name) for name in names):
        raise ValueError('unsafe MDOTA basename')
    contents = {}
    with tarfile.open(SOURCE / 'mdota.tar', 'r:') as archive:
        members = archive.getmembers()
        expected = {'vendor', 'vendor/etc', 'vendor/etc/mdota', *('vendor/etc/mdota/' + name for name in names)}
        if len(members) != len(expected) or {entry.name for entry in members} != expected:
            raise ValueError('unexpected MDOTA archive entries')
        for entry in members:
            if entry.uid or entry.gid or entry.mtime or entry.pax_headers:
                raise ValueError('unexpected archive metadata')
            if entry.name in ('vendor', 'vendor/etc', 'vendor/etc/mdota'):
                if not entry.isdir() or entry.mode != 0o555:
                    raise ValueError('unsafe archive directory')
                continue
            if not entry.isfile() or entry.mode != 0o444 or entry.size > 18136:
                raise ValueError('unsafe archive asset')
            contents[Path(entry.name).name] = archive.extractfile(entry).read()
    for record in records:
        content = contents[record['name']]
        if len(content) != record['size_bytes'] or digest(content) != record['sha256']:
            raise ValueError('MDOTA bytes differ from original inventory')
    return contents


def gate(boot):
    path = SOURCE / 'install-pecm30-ims-cold.py'
    content = checked(path, GATE_HASH)
    specification = importlib.util.spec_from_file_location('mdota_cold_boot_gate', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    reference = json.loads(checked(SOURCE / 'handoff.json', HANDOFF_HASH))
    runtime = module.inactive_boot(reference, boot)
    overlay = Path('/var/lib/pecm30-md-overlay')
    protected(overlay)
    if any(entry.name.startswith('_vendor_etc_mdota') for entry in overlay.iterdir()):
        raise ValueError('existing MDOTA COW shadow must not be overwritten or ignored')
    return runtime


def command(arguments):
    return subprocess.check_output(arguments, text=True, timeout=30,
                                   env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}).strip()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_new(path, content, mode):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(content)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())
    sync_directory(path.parent)


def record(value):
    temporary = STATE / 'journal.new'
    write_new(temporary, (json.dumps(value, indent=2, sort_keys=True) + '\n').encode(), 0o600)
    os.replace(temporary, STATE / 'journal.json')
    sync_directory(STATE)


def verify_files(contents):
    protected(TREE)
    if set(entry.name for entry in TREE.iterdir()) != set(contents):
        raise ValueError('installed asset inventory changed')
    if stat.S_IMODE(TREE.stat().st_mode) != 0o555:
        raise ValueError('asset directory permissions changed')
    for name, content in contents.items():
        path = TREE / name
        if checked(path, digest(content)) != content or stat.S_IMODE(path.stat().st_mode) != 0o444:
            raise ValueError('installed asset changed')
    for path, content in ((UNIT, UNIT_CONTENT), (DROPIN, DROPIN_CONTENT)):
        checked(path, digest(content))


def verify_mount(contents):
    verify_files(contents)
    mounted = json.loads(command(['findmnt', '-J', '-M', str(TARGET), '-o', 'TARGET,OPTIONS']))['filesystems']
    if len(mounted) != 1 or mounted[0]['target'] != str(TARGET) or \
            not {'ro', 'nosuid', 'nodev', 'noexec'} <= set(mounted[0]['options'].split(',')):
        raise ValueError('MDOTA is not an exact read-only mount')
    if set(entry.name for entry in TARGET.iterdir()) != set(contents):
        raise ValueError('mounted MDOTA inventory changed')
    for name, content in contents.items():
        if (TARGET / name).read_bytes() != content or not os.path.samefile(TREE / name, TARGET / name):
            raise ValueError('mounted source differs from pinned MDOTA tree')
    try:
        descriptor = os.open(TARGET / 'MTK_MD_OTA_CONFIG.ini', os.O_WRONLY | os.O_NOFOLLOW)
    except OSError as error:
        if error.errno != errno.EROFS:
            raise ValueError('root write probe did not prove a read-only mount') from error
    else:
        os.close(descriptor)
        raise ValueError('root can open MDOTA for writing; no registration test allowed')


def install(boot):
    contents = assets()
    runtime = gate(boot)
    for path in (STATE, TARGET, UNIT, DROPIN):
        protected(path, missing=True)
        if path.exists() or path.is_symlink():
            raise ValueError('refuse to replace an existing path: ' + str(path))
    protected(TARGET.parent)
    protected(UNIT.parent)
    parent_created = not DROPIN.parent.exists()
    STATE.mkdir(mode=0o700)
    journal = {'phase': 'prepared', 'boot': boot, 'runtime': runtime, 'manifest': MANIFEST_HASH,
               'tar': TAR_HASH, 'target_previously_absent': True, 'dropin_parent_created': parent_created}
    record(journal)
    TREE.mkdir(mode=0o700)
    for name, content in contents.items():
        write_new(TREE / name, content, 0o444)
    TREE.chmod(0o555)
    sync_directory(TREE)
    TARGET.mkdir(mode=0o555)
    if parent_created:
        DROPIN.parent.mkdir(mode=0o755)
    write_new(UNIT, UNIT_CONTENT, 0o644)
    write_new(DROPIN, DROPIN_CONTENT, 0o644)
    journal['phase'] = 'files-installed'
    record(journal)
    gate(boot)
    command(['systemctl', 'daemon-reload'])
    command(['systemctl', 'start', UNIT.name])
    verify_mount(contents)
    gate(boot)
    journal['phase'] = 'installed-inactive-readonly'
    record(journal)
    return {'phase': journal['phase'], 'files': len(contents), 'bytes': sum(map(len, contents.values())),
            'hardware_started': False, 'NV_partition_written': False, 'IMS_registered': False}


def rollback(boot):
    contents = assets()
    gate(boot)
    protected(STATE / 'journal.json')
    journal = json.loads((STATE / 'journal.json').read_bytes())
    if journal['manifest'] != MANIFEST_HASH or journal['tar'] != TAR_HASH or \
            journal['target_previously_absent'] is not True or journal['phase'] not in (
                'prepared', 'files-installed', 'installed-inactive-readonly'):
        raise ValueError('unknown rollback transaction')
    for path, content in ((UNIT, UNIT_CONTENT), (DROPIN, DROPIN_CONTENT)):
        if path.exists():
            checked(path, digest(content))
    if TREE.exists():
        protected(TREE)
        for path in TREE.iterdir():
            if path.name not in contents:
                raise ValueError('unknown asset blocks rollback')
            checked(path, digest(contents[path.name]))
    mounted = subprocess.run(['findmnt', '-M', str(TARGET)], capture_output=True, timeout=15)
    if mounted.returncode == 0:
        verify_mount(contents)
        command(['systemctl', 'stop', UNIT.name])
    elif mounted.returncode != 1:
        raise ValueError('cannot determine mount state')
    for path in (UNIT, DROPIN):
        if path.exists():
            path.unlink()
    if TARGET.exists():
        protected(TARGET)
        TARGET.rmdir()
    if TREE.exists():
        TREE.chmod(0o700)
        for path in TREE.iterdir():
            path.unlink()
        TREE.rmdir()
    if journal['dropin_parent_created']:
        DROPIN.parent.rmdir()
    command(['systemctl', 'daemon-reload'])
    journal['phase'] = 'restored-inactive'
    journal['rollback_boot'] = boot
    record(journal)
    return {'phase': journal['phase'], 'hardware_started': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--check-assets', action='store_true')
    action.add_argument('--execute', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if arguments.check_assets:
        print(json.dumps({'assets_verified': len(assets()), 'hardware_access': False}))
    elif arguments.execute or arguments.rollback:
        if not arguments.expect_boot_id:
            parser.error('explicit fresh masked boot required')
        print(json.dumps((rollback if arguments.rollback else install)(arguments.expect_boot_id)))
    else:
        print(json.dumps({'install': False, 'hardware_access': False}))


if __name__ == '__main__':
    os.umask(0o077)
    main()
