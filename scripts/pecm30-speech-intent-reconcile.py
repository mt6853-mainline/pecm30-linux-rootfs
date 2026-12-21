#!/usr/bin/env python3
"""Retire one dead-boot speech owner intent with a durable receipt, once per boot."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat


SERIAL = 'PECM30TEST000001'
JOURNAL = Path('var/lib/pecm30-speech-owner')
ARCHIVE = Path('var/lib/pecm30-speech-intent-reconcile')
SCHEMA = 'pecm30-native-speech-owner-v1'
OWNER = 0
RECORD = re.compile(r"^\{'schema': <'" + SCHEMA + r"'>, 'binding': <'([^']+)'>, 'epoch': <uint32 (\d+)>, "
                    r"'generation': <uint32 (\d+)>, 'owner': <'([0-9a-f-]{36})'>, 'sequence': <uint64 (\d+)>, "
                    r"'phase': <'([a-z-]+)'>, 'call-id': <uint64 (\d+)>, 'transaction-id': <uint64 (\d+)>, "
                    r"'kernel-phase': <uint32 (\d+)>, 'kernel-flags': <uint32 (\d+)>, 'last-ack-id': <uint32 (\d+)>, "
                    r"'expected-call-id': <uint64 (\d+)>, 'expected-transaction-id': <uint64 (\d+)>")
ROUTE_TAIL = ", 'route-before-write': <{"
BINDING = re.compile(r'^([0-9a-f-]{36}):([A-Z0-9]+):(\d+):(\d+):(\d+)$')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def boot_id(root):
    return (root / 'proc/sys/kernel/random/boot_id').read_text().strip()


def serials(root):
    return [item.split('=', 1)[1] for item in (root / 'proc/cmdline').read_text().split()
            if item.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]


def trusted(path, mode, directory=False):
    metadata = path.lstat()
    require(not stat.S_ISLNK(metadata.st_mode) and metadata.st_uid == OWNER, 'untrusted ownership: ' + str(path))
    require(stat.S_IMODE(metadata.st_mode) == mode, 'untrusted mode: ' + str(path))
    if directory:
        require(stat.S_ISDIR(metadata.st_mode), 'not a directory: ' + str(path))
    else:
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1, 'not a single regular file: ' + str(path))
    return metadata


def lock_free(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return True
    finally:
        os.close(descriptor)


def holders(proc, targets):
    found = []
    for process in proc.iterdir():
        if not process.name.isdigit():
            continue
        try:
            entries = list((process / 'fd').iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                target = Path(os.readlink(entry))
            except OSError:
                continue
            if target in targets:
                found.append((int(process.name), str(target)))
    return found


def starttime(proc, pid):
    try:
        fields = (proc / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    return int(fields[19])


def plan(root, proc, boot, serial):
    journal = root / JOURNAL
    trusted(journal, 0o700, directory=True)
    require({entry.name for entry in journal.iterdir()} <= {'intent', 'owner.lock'}, 'unexpected journal entries')
    intent = journal / 'intent'
    metadata = trusted(intent, 0o600)
    data = intent.read_bytes()
    text = data.decode('ascii')
    record = RECORD.match(text)
    require(record, 'unknown speech owner intent format')
    tail = text[record.end():]
    require(tail == '}' or (tail.startswith(ROUTE_TAIL) and tail.endswith('>}') and len(tail) <= 6000),
            'unknown speech owner intent format')
    binding = BINDING.match(record.group(1))
    require(binding, 'malformed speech owner binding')
    bound_boot, bound_serial, pid, started, generation = binding.groups()
    require(bound_serial == serial and serials(root) == [serial], 'wrong handset identity')
    require(bound_boot != boot, 'intent belongs to the running boot; use the normal release path')
    require(record.group(3) == generation and int(record.group(5)) >= 2, 'binding and record disagree')
    phase = record.group(6)
    require(phase in ('channel-idle', 'call-idle') and record.group(9) == '0' and
            (phase != 'channel-idle' or (record.group(7) == '0' and record.group(8) == '0')),
            'intent records an active call; retain it')
    lock = journal / 'owner.lock'
    lock_metadata = trusted(lock, 0o600)
    require(not lock_metadata.st_size, 'ownership lock is not empty')
    require(lock_free(lock), 'ownership lock is held by a live process')
    stale = starttime(proc, int(pid))
    require(stale is None or stale != int(started), 'recorded speech owner is still alive')
    busy = holders(proc, {intent, lock, root / 'dev/ccci_aud'})
    require(not busy, 'a process still holds speech ownership: ' + repr(busy))
    return dict(journal=journal, intent=intent, data=data, record=record, metadata=metadata,
                binding=record.group(1), bound_boot=bound_boot, pid=int(pid), starttime=int(started))


def resolve_boot(argument, root):
    current = boot_id(root)
    require(argument in ('current', current), 'wrong boot')
    return current


def reconcile(root, proc, boot, serial):
    found = plan(root, proc, boot, serial)
    archive = root / ARCHIVE / boot
    require(not os.path.lexists(archive), 'already reconciled in this boot')
    archive.mkdir(mode=0o700, parents=True)
    trusted(archive, 0o700, directory=True)
    receipt = dict(schema='pecm30-speech-intent-reconcile-v1', boot=boot, serial=serial,
                   reason='dead-boot intent refused by the cold speech platform; no live owner process',
                   intent=dict(sha256=digest(found['data']), bytes=len(found['data']),
                               binding=found['binding'], boot=found['bound_boot'], pid=found['pid'],
                               starttime=found['starttime'], text=found['data'].decode('ascii')),
                   checks=dict(journal_trusted=True, lock_free=True, owner_dead=True, no_holder_fd=True,
                               phase_idle=True, foreign_boot=True))
    path = archive / 'receipt.json'
    with path.open('x') as output:
        json.dump(receipt, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    path.chmod(0o600)
    os.rename(found['intent'], archive / 'intent')
    for directory in (root / ARCHIVE, found['journal']):
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    require(not os.path.lexists(found['intent']), 'intent still present')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    os.umask(0o077)
    require(os.geteuid() == 0 and dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    options.boot = resolve_boot(options.boot, Path('/'))
    found = plan(Path('/'), Path('/proc'), options.boot, SERIAL) if options.check else None
    if found is not None:
        print(json.dumps(dict(binding=found['binding'], bytes=len(found['data'])), sort_keys=True))
    else:
        print(json.dumps(reconcile(Path('/'), Path('/proc'), options.boot, SERIAL)['checks'], sort_keys=True))
