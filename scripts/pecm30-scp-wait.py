#!/usr/bin/env python3
"""Wait for the original bounded SHM_INIT transaction; never transmit or acknowledge."""

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import stat
import struct
import time
import uuid


FIELDS = ("async_shm", "shm_init_pending", "shm_init_ok", "shm_init_error",
          "shm_tx_consumed", "shm_init_elapsed_ms")
SCP = Path("/sys/module/pecm30_scp_probe/parameters")
MD = Path("/sys/module/pecm30_md_loader/parameters")


def snapshot_identity():
    serials = {token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))}
    if os.geteuid() or serials != {'PECM30TEST000001'}:
        raise ValueError('CCISM snapshot requires root on the fixed target')
    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError('invalid target boot ID')
    status = {name: (MD / name).read_text().strip() for name in
              ('ccism_hs2_seen', 'md_exceptions', 'ccism_done')}
    if status['ccism_hs2_seen'] != 'Y' or status['md_exceptions'] != '0' or status['ccism_done'] not in ('0', '1'):
        raise ValueError('CCISM snapshot requires a valid HS2/no-exception baseline')
    return boot_id, status


def protected_evidence(directory):
    if not directory.is_absolute():
        raise ValueError('snapshot evidence path must be absolute')
    for component in (directory, *directory.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('CCISM evidence must be root-owned, protected and non-symlink')


def read_ccism():
    descriptor = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
    try:
        with mmap.mmap(descriptor, 0x8000, offset=0x8e0bd000, access=mmap.ACCESS_READ) as region:
            return region[:]
    finally:
        os.close(descriptor)


def snapshot_ccism(evidence, reader=read_ccism):
    boot_id, status = snapshot_identity()
    protected_evidence(evidence.parent)
    if evidence.suffix != '.json':
        raise ValueError('CCISM metadata must use a .json destination')
    binary = evidence.with_suffix('.bin')
    if evidence.exists() or binary.exists():
        raise FileExistsError('CCISM phase evidence already exists')
    started = time.monotonic_ns()
    payload = reader()
    if len(payload) != 0x8000:
        raise ValueError('incomplete CCISM memory snapshot')
    if snapshot_identity() != (boot_id, status):
        raise ValueError('boot or MD readiness changed during CCISM snapshot')
    result = {'boot_id': boot_id, 'state': 'readonly-AP-CCISM-phase-snapshot', 'MD': status,
              'phase': evidence.stem, 'started_monotonic_ns': started, 'finished_monotonic_ns': time.monotonic_ns(),
              'base': '0x8e0bd000', 'size': len(payload), 'nonzero': sum(bool(value) for value in payload),
              'sha256': hashlib.sha256(payload).hexdigest(),
              'header_words': [hex(value) for value in struct.unpack_from('<8I', payload)],
              'MMIO_written': False, 'IPC_sent': False}
    with binary.open('xb') as destination:
        destination.write(payload)
    with evidence.open('x') as destination:
        destination.write(json.dumps(result, indent=2) + '\n')
    return result


def snapshot(parameters=SCP):
    return {name: (parameters / name).read_text().strip() for name in FIELDS}


def wait_ready(evidence, parameters=SCP, modem=MD, timeout=610,
               now=time.monotonic, sleep=time.sleep):
    deadline = now() + timeout
    with evidence.open("x") as output:
        while True:
            status = snapshot(parameters)
            status["ccism_hs2_seen"] = (modem / "ccism_hs2_seen").read_text().strip()
            status["md_exceptions"] = (modem / "md_exceptions").read_text().strip()
            output.write(json.dumps(status) + "\n")
            output.flush()
            if status["ccism_hs2_seen"] != "Y" or status["md_exceptions"] != "0":
                raise ValueError("MD readiness lost during SHM_INIT reception")
            if status["async_shm"] != "Y" or status["shm_tx_consumed"] != "Y":
                raise ValueError("original asynchronous SHM_INIT transmit not proven")
            if status["shm_init_pending"] == "N":
                if (status["shm_init_ok"] == "Y" and status["shm_init_error"] == "0" and
                        0 <= int(status["shm_init_elapsed_ms"]) < 600000):
                    return status
                raise ValueError(f"SHM_INIT reception failed: {status}")
            if status["shm_init_pending"] != "Y":
                raise ValueError("invalid SHM_INIT pending state")
            if now() >= deadline:
                raise TimeoutError("SHM_INIT userspace deadline; caller must cancel receiver")
            sleep(min(1, max(0, deadline - now())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    capture = parser.add_mutually_exclusive_group()
    capture.add_argument('--capture-ccism', action='store_true')
    capture.add_argument('--snapshot-only', action='store_true')
    arguments = parser.parse_args()
    try:
        if arguments.snapshot_only:
            result = snapshot_ccism(arguments.evidence)
        else:
            result = wait_ready(arguments.evidence)
            if arguments.capture_ccism:
                result['ccism_before_md_notify'] = snapshot_ccism(arguments.evidence.with_name('ccism-before-md-notify.json'))
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"SHM_INIT stopped without replay: {error}\n")


if __name__ == "__main__":
    main()
