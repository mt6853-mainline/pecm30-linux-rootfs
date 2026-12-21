#!/usr/bin/python3
"""Install the PECM30 boot self-heal and automatic-IMS-registration units (device side, root only)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time


TOOLS = Path('/var/lib/pecm30-ims-boot-tools')
UNITS = Path('/etc/systemd/system')
FILES = ('pecm30-ims-boot-register.py', 'pecm30-ims-native-register.py', 'pecm30-speech-intent-reconcile.py')
UNITTARGETS = ('pecm30-ims-boot-register.service', 'pecm30-ims-speech-intent-reconcile.service')
ENABLE = {'pecm30-ims-boot-register.service': 'multi-user.target',
          'pecm30-ims-speech-intent-reconcile.service': 'sysinit.target'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trusted(path, mode):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and info.st_uid == 0, 'untrusted owner: ' + str(path))
    require(stat.S_IMODE(info.st_mode) == mode, 'untrusted mode: ' + str(path))


def read_sums(stage):
    lines = (stage / 'SHA256SUMS').read_text().splitlines()
    table = {}
    for line in lines:
        value, name = line.split('  ', 1)
        require(len(value) == 64 and name not in table, 'malformed staging manifest')
        table[name] = value
    require(sorted(table) == sorted(FILES + UNITTARGETS), 'staging manifest does not match the expected set')
    return table


def systemctl(*arguments):
    return subprocess.run(['/usr/bin/systemctl', *arguments], capture_output=True, text=True).check_returncode()


def install(stage, table):
    if TOOLS.exists():
        require(TOOLS.is_dir() and not TOOLS.is_symlink() and TOOLS.stat().st_uid == 0, 'unsafe tool directory')
        require(stat.S_IMODE(TOOLS.stat().st_mode) == 0o700, 'tool directory mode changed')
    else:
        TOOLS.mkdir(mode=0o700)
    for name in FILES:
        source, target = stage / name, TOOLS / name
        require(digest(source) == table[name], 'staging digest mismatch: ' + name)
        temporary = target.with_name(target.name + '.new')
        shutil.copyfile(source, temporary)
        temporary.chmod(0o700)
        os.replace(temporary, target)
        require(digest(target) == table[name], 'installed digest mismatch: ' + name)
    manifest = dict(schema='pecm30-ims-boot-tools-v1',
                    installed_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                    files={name: digest(TOOLS / name) for name in FILES},
                    units={name: table[name] for name in UNITTARGETS})
    path = TOOLS / 'manifest.json'
    temporary = path.with_name(path.name + '.new')
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    temporary.chmod(0o600)
    os.replace(temporary, path)
    for name in UNITTARGETS:
        source, target = stage / name, UNITS / name
        require(digest(source) == table[name], 'staging digest mismatch: ' + name)
        temporary = target.with_name(target.name + '.new')
        shutil.copyfile(source, temporary)
        temporary.chmod(0o644)
        os.replace(temporary, target)
        require(digest(target) == table[name], 'installed digest mismatch: ' + name)
    subprocess.run(['/usr/bin/systemctl', 'daemon-reload'], check=True)
    for name, wanted in ENABLE.items():
        subprocess.run(['/usr/bin/systemctl', 'enable', '--quiet', name], check=True)
    return manifest


def verify():
    table = {}
    for name in ('pecm30-ims-boot-register.service', 'pecm30-ims-speech-intent-reconcile.service'):
        output = subprocess.run(['/usr/bin/systemctl', 'show', name, '-p', 'Before', '-p', 'After',
                                 '-p', 'UnitFileState', '-p', 'ExecStart'], capture_output=True, text=True,
                                check=True).stdout
        table[name] = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
    require('ModemManager.service' in table['pecm30-ims-speech-intent-reconcile.service']['Before'],
            'reconcile unit is not ordered before ModemManager')
    require(table['pecm30-ims-speech-intent-reconcile.service']['UnitFileState'] == 'enabled',
            'reconcile unit not enabled')
    require(table['pecm30-ims-boot-register.service']['UnitFileState'] == 'enabled',
            'boot register unit not enabled')
    require('--boot current' in table['pecm30-ims-speech-intent-reconcile.service']['ExecStart'],
            'reconcile unit does not resolve the current boot')
    return table


def rollback():
    for name in UNITTARGETS:
        subprocess.run(['/usr/bin/systemctl', 'disable', '--quiet', name], check=False)
        target = UNITS / name
        if target.exists():
            target.unlink()
    subprocess.run(['/usr/bin/systemctl', 'daemon-reload'], check=True)
    if TOOLS.exists():
        shutil.rmtree(TOOLS)
    return dict(removed=list(UNITTARGETS), tools=str(TOOLS))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--rollback', action='store_true')
    options = parser.parse_args()
    require(os.geteuid() == 0, 'root is required')
    os.umask(0o077)
    if options.rollback:
        print(json.dumps(rollback(), sort_keys=True))
        return
    require(options.stage is not None, 'a staging directory is required')
    stage = options.stage.resolve()
    trusted(stage, 0o700)
    table = read_sums(stage)
    manifest = install(stage, table)
    print(json.dumps(dict(manifest=manifest, units=verify()), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
