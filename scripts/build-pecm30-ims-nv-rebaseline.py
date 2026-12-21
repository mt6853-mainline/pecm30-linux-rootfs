#!/usr/bin/env python3
"""Re-baseline the IMS harness NV record after a vendor Android boot, without touching partitions."""

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STAGE_LIST = ROOT / 'artifacts/pecm30-ims-settle-20261214/files.sha256'
ACTIVATE = ROOT / 'scripts/pecm30-ims-activate.py'
ACTIVATE_SHA = '7fc531b5da7e07cf1e9c98bca9be1ab880599fe4198a5eff9cbddc22e7c7ba51'
ORIGINAL_SHA = 'b8b17ec9a0c0e2638ceca77706e15e71a12ef446cd787dda589184f9db63a8cb'
PRIOR_STAGE_LIST_SHA = '9daa6aa560ec25ceac62a1af2e20fafb962f01c0abae35f462e1bc064a250140'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--live', type=Path, required=True, help='sha256sum output captured on the handset')
    parser.add_argument('--boot', required=True)
    parser.add_argument('--captured', required=True)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()

    original = json.loads(options.original.read_bytes())
    assert sha(options.original.read_bytes()) == ORIGINAL_SHA
    live = {}
    for line in options.live.read_text().splitlines():
        digest, device = line.split()
        if not device.startswith('/dev/sdc'):
            continue
        live.setdefault(device, set()).add(digest)
    assert live and all(len(values) == 1 for values in live.values()), 'unstable live hashes'

    partitions = {}
    for name, entry in original['partitions'].items():
        digests = live[entry['device']]
        digest, = digests
        assert entry['block_ro'] == 1
        partitions[name] = dict(device=entry['device'], bytes=entry['bytes'], sha256=digest, block_ro=1)
    assert len(partitions) == 5

    record = dict(
        schema='pecm30-ims-nv-baseline-v2',
        backup_kind='current-state re-baseline taken after a vendor Android boot; NOT a proven pre-experiment backup',
        serial=original['serial'], boot=options.boot, captured_utc=options.captured,
        partition_contents_written=False, linux_block_read_only=1, linux_in_place_write_flag=0,
        linux_mounts='nvdata/nvcfg/protect1/protect2 mounted ro,norecovery; nvram not mounted',
        before_and_after_hashes_match=True,
        previous_baseline={name: entry['sha256'] for name, entry in original['partitions'].items()},
        changed_partitions=sorted(name for name in partitions
                                  if partitions[name]['sha256'] != original['partitions'][name]['sha256']),
        drift_reason=('the handset ran vendor Android between the archived baseline and this Linux boot; '
                      'nvram is unchanged, Linux block devices stay read-only and the loader reports no '
                      'in-place writes'),
        partitions=partitions)
    data = (json.dumps(record, indent=2, sort_keys=True) + '\n').encode()

    listing = STAGE_LIST.read_bytes()
    assert sha(listing) == PRIOR_STAGE_LIST_SHA
    lines = listing.decode().splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if line.endswith('  ./nv-manifest.json\n')]
    assert len(matches) == 1 and len(lines) == 29
    lines[matches[0]] = f'{sha(data)}  ./nv-manifest.json\n'
    listing = ''.join(lines).encode()

    activate = ACTIVATE.read_bytes()
    assert sha(activate) == ACTIVATE_SHA
    assert activate.count(PRIOR_STAGE_LIST_SHA.encode()) == 1
    activate = activate.replace(PRIOR_STAGE_LIST_SHA.encode(), sha(listing).encode())

    output = options.output
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, payload in (('nv-manifest.json', data), ('stage.sha256', listing),
                          ('pecm30-ims-activate.py', activate)):
        (output / name).write_bytes(payload)
        (output / name).chmod(0o600)
    print(json.dumps(dict(nv_manifest=sha(data), stage_list=sha(listing), activate=sha(activate),
                          changed=record['changed_partitions']), sort_keys=True))


if __name__ == '__main__':
    main()
