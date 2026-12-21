#!/usr/bin/python3 -IB
"""Record the current read-only original-NV baseline for this Linux boot, keeping the prior record."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import time


SERIAL = 'PECM30TEST000001'
TARGET = Path('/var/lib/pecm30-ims-native-baseline.json')
DEVICES = {'nvram': '/dev/sdc24', 'nvdata': '/dev/sdc14', 'nvcfg': '/dev/sdc13',
           'protect1': '/dev/sdc18', 'protect2': '/dev/sdc19'}
BOOT = Path('/proc/sys/kernel/random/boot_id')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hash_device(path):
    hasher = hashlib.sha256()
    with open(path, 'rb', buffering=0) as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
    return hasher.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--reason', required=True)
    options = parser.parse_args()
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    os.umask(0o077)
    boot = BOOT.read_text().strip()
    require(boot == options.boot, 'wrong boot')
    serials = [item.split('=', 1)[1] for item in Path('/proc/cmdline').read_text().split()
               if item.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    require(serials == [SERIAL], 'wrong handset identity')
    partitions = {}
    for name, device in sorted(DEVICES.items()):
        require(int(Path('/sys/class/block', Path(device).name, 'ro').read_text()) == 1, 'NV block not read-only: ' + name)
        partitions[name] = dict(device=device, sha256=hash_device(device), block_ro=1)
    prior = {}
    if TARGET.exists():
        require(stat.S_IMODE(TARGET.stat().st_mode) == 0o600 and TARGET.stat().st_uid == 0, 'untrusted baseline')
        prior = json.loads(TARGET.read_text())
    record = dict(schema='pecm30-ims-native-nv-baseline-v1', serial=SERIAL, boot=boot,
                  recorded_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  reason=options.reason, linux_block_read_only=1,
                  partitions=partitions,
                  previous=(prior or {}).get('partitions'),
                  previous_boot=(prior or {}).get('boot'),
                  changed=sorted(name for name in partitions
                                 if prior and prior['partitions'][name]['sha256'] != partitions[name]['sha256']))
    if TARGET.exists():
        history = TARGET.with_name(TARGET.name + '.previous')
        require(not history.exists(), 'previous baseline already rotated in this boot')
        os.rename(TARGET, history)
    with TARGET.open('x') as output:
        json.dump(record, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    TARGET.chmod(0o600)
    print(json.dumps(dict(boot=boot, changed=record['changed'], baseline_sha256=hashlib.sha256(
        TARGET.read_bytes()).hexdigest()), sort_keys=True))


if __name__ == '__main__':
    main()
