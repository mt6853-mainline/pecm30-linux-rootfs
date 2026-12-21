#!/usr/bin/env python3
"""Validate actual managed CCIF ownership; never request a source clock or reset hardware."""

import argparse
import json
import mmap
import os
from pathlib import Path
import struct
import time
import uuid


SERIAL = 'PECM30TEST000001'
POLICY = 'ccif-publication-managed-v1'
OWNER = Path('/sys/module/pecm30_md_resource_owner')
MD = Path('/sys/module/pecm30_md_loader')
OWNER_FIELDS = ('available', 'pinned', 'client_ready', 'generation', 'released_generation', 'stage',
                'last_error', 'fault_events', 'clock_enables', 'rail_enables', 'release_attempted',
                'source_users', 'source_pending', 'source_error', 'source_awake',
                'source_requests_on', 'source_requests_off')
MD_FIELDS = ('resource_generation', 'md_src_lock_en', 'md_src_held', 'md_src_error', 'md_exceptions',
             'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault', 'at_tty_tx_cancelled_bytes',
             'service_irq', 'svc_irq_active')


def identity():
    serials = {token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))}
    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if os.geteuid() or serials != {SERIAL} or str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError('managed source policy requires root on the fixed target')
    return boot_id


def snapshot():
    owner = {name: (OWNER / 'parameters' / name).read_text().strip() for name in OWNER_FIELDS}
    owner['refcnt'] = (OWNER / 'refcnt').read_text().strip()
    return {'owner': owner, 'MD': {name: (MD / 'parameters' / name).read_text().strip() for name in MD_FIELDS},
            'modules': {name: (Path('/sys/module') / name / 'initstate').read_text().strip()
                        for name in ('pecm30_md_resource_owner', 'pecm30_md_loader')}}


def validate(observed):
    owner, driver = observed['owner'], observed['MD']
    expected = {'available': 'Y', 'pinned': 'Y', 'client_ready': 'Y', 'stage': '6',
                'clock_enables': '4095', 'rail_enables': '3', 'last_error': '0', 'fault_events': '0',
                'release_attempted': 'N', 'source_error': '0', 'refcnt': '2'}
    if any(owner[name] != value for name, value in expected.items()):
        raise ValueError('actual managed resource ownership or fault state changed')
    generation = int(owner['generation'])
    if (generation <= 0 or int(owner['released_generation']) != generation - 1 or
            driver['resource_generation'] != str(generation)):
        raise ValueError('actual managed MD and owner generations differ')
    if (owner['source_pending'] not in ('Y', 'N') or owner['source_awake'] not in ('Y', 'N') or
            owner['source_users'] not in ('0', '1') or driver['md_src_held'] not in ('0', '1') or
            int(owner['source_requests_on']) <= 0 or int(owner['source_requests_off']) <= 0):
        raise ValueError('actual completed managed source traffic or holder state is unproved')
    expected_driver = {name: '0' for name in ('md_src_error', 'md_exceptions', 'svc_irq_fault', 'svc_pm_fault',
                                           'at_tty_tx_fault', 'at_tty_tx_cancelled_bytes')}
    expected_driver.update(md_src_lock_en='1', service_irq='Y', svc_irq_active='Y')
    if (any(driver[name] != value for name, value in expected_driver.items()) or
            any(value != 'live' for value in observed['modules'].values())):
        raise ValueError('managed source policy, live provider or actual transport health changed')


def idle(observed):
    owner, driver = observed['owner'], observed['MD']
    return (owner['source_pending'] == 'N' and owner['source_awake'] == 'N' and owner['source_users'] == '0' and
            owner['source_requests_on'] == owner['source_requests_off'] and driver['md_src_held'] == '0')


def source_status():
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with mmap.mmap(descriptor.fileno(), 4096, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ,
                       offset=0x10006000) as region:
            return struct.unpack_from('<I', region, 0x430)[0]


def observe(phase='startup-health', reader=snapshot, read_source=source_status):
    if phase not in ('startup-health', 'online-idle'):
        raise ValueError('unknown managed source observation phase')
    boot_id = identity()
    deadline = time.monotonic() + 8
    while True:
        before = reader()
        validate(before)
        if phase == 'startup-health':
            return {'boot_id': boot_id, 'policy': POLICY, 'phase': phase, **before}
        if idle(before):
            status = read_source()
            after = reader()
            validate(after)
            if before == after and idle(after):
                if status & 1:
                    raise ValueError('stable idle owner still has physical source REQ asserted')
                return {'boot_id': boot_id, 'policy': POLICY, 'phase': phase, 'SPM_source': status, **after}
        if time.monotonic() >= deadline:
            raise TimeoutError('managed source did not provide a stable idle acceptance snapshot')
        time.sleep(0.01)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--startup-health', action='store_true')
    action.add_argument('--online-idle', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.startup_health or arguments.online_idle):
        print(json.dumps({'hardware_access': False, 'source_request_sent': False}))
        return
    if arguments.expect_boot_id is None:
        parser.error('--expect-boot-id is required for standalone observation')
    if identity() != arguments.expect_boot_id:
        raise ValueError('standalone source observation boot changed')
    print(json.dumps(observe('online-idle' if arguments.online_idle else 'startup-health'), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
