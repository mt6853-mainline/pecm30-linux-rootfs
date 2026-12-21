#!/usr/bin/python3 -IB
"""Phone-local, explicit IMS activation for the a7585fc8 + sync installation."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import sys


MASKED = 'b1ce66a2-02b1-4991-84ef-d06df5a58ee9'
STAGE = Path('/var/lib/pecm30-ims-speech-a7585fc8')
PEER = Path('/var/lib/pecm30-ims-ra-a7585fc8-a04797e3-sync')
CHECK = '14412872678234af0a76fce385096afa979fa466aa8a166c8275667460768da7'
STAGE_LIST = '9daa6aa560ec25ceac62a1af2e20fafb962f01c0abae35f462e1bc064a250140'
PEER_LIST = 'dc16bb51856ad2924b0b7eaf1bfdf8fd4e4b0736a231f8a618ee0f69e68d784a'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(path, digest):
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_uid and not info.st_mode & 0o022, 'untrusted directory')
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_uid and not info.st_mode & 0o022,
            'untrusted file')
    payload = path.read_bytes()
    require(hashlib.sha256(payload).hexdigest() == digest, 'file mismatch: ' + path.name)
    return payload


def verify_files(root, listing, peer=False):
    expected = {}
    for line in listing.decode('ascii').splitlines():
        digest, relative = line.split('  ')
        if peer and relative == 'timeline.py':
            continue
        path = Path(relative)
        require(not path.is_absolute() and '..' not in path.parts, 'unexpected path')
        if peer:
            path = path.relative_to(root.name)
        expected[root / path] = digest
    require(len(expected) == (5 if peer else 29) and
            {path for path in root.rglob('*') if path.is_symlink() or not path.is_dir()} == set(expected),
            'installation differs from signed-off set')
    for path, digest in expected.items():
        pinned(path, digest)


def operate(client, monitor, boot, attempt, ensure):
    started = False
    if not os.path.lexists(attempt):
        session = client['ColdSession'](client['load_reader'](), boot, MASKED)
        session.guard(None)
        profile = client['PROFILES'][session.access]
        if not ensure:
            return dict(state='ready', profile=profile, started=False, registered=False)
        require(not os.path.lexists(attempt), 'attempt changed during preflight')
        session.run(profile)
        started = True
    require((attempt / 'registered').is_file(), 'unconfirmed previous attempt; no automatic retry')
    report = monitor['Registered'](client, boot, MASKED).check()
    return dict(report, state='registered', started=started)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--ensure-once', action='store_true', help='activate IMS only on a clean supported boot')
    options = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    os.umask(0o077)
    base = Path(__file__).parent
    verify_files(STAGE, pinned(base / 'stage.sha256', STAGE_LIST))
    verify_files(PEER, pinned(base / 'peer.sha256', PEER_LIST), peer=True)
    checker = base / 'pecm30-ims-registered-check.py'
    pinned(checker, CHECK)
    monitor = runpy.run_path(str(checker))
    entry = monitor['ENTRY']
    require(entry.parent == PEER, 'incorrect peer')
    pinned(entry, monitor['CLIENT_SHA'])
    client = runpy.run_path(str(entry))
    boot = monitor['BOOT'].read_text().strip()
    require(boot != MASKED and client['STAGE'] == STAGE and client['PEER'] == PEER, 'wrong boot or release')
    attempt = Path('/var/lib', 'pecm30-ims-admission-' + boot)
    print(json.dumps(operate(client, monitor, boot, attempt, options.ensure_once), sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit('IMS could not be verified (' + type(error).__name__ + '); no retry or cleanup performed')
