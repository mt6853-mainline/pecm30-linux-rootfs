#!/usr/bin/env python3
"""Audit the captured early wake as a separate physical CCIF proof, never as a full RTC-window pass."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASE = Path('/var/lib/pecm30-radio-sleep-series-20261210')
CYCLE = BASE / BOOT_ID / '01-30s'
PM_SOURCE = Path('/var/lib/pecm30-scp-template-20261210/pm-test.py')
PM_HASH = '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055'
RUNNER_HASH = 'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92'
HASHES = {'result.json': 'a72eb30f42a2a0c7944444e2d6259aa8f5230a071fd44d356891c2799f2f49bd',
          'before.json': 'd9f1fc275bfed2aed1312776e60fad9b45825f095b677b8a9dfec96e344fb2fb',
          'after.json': '5bc097d13d596756f78088c13300d89b7834c81e8fb72c0d20ef7bccf625656f',
          'armed.json': '4f789b574ba7d16fe94ee8ffc28b0bc1060bc2242d21078e408241cebf53488e',
          'dmesg.log': '1e5bec80090b266b62df62fc69ad9ce08bf0b85a46ab7a59c8e2b8fc97727080',
          'interrupts.txt': '01a1cd4a28ca87dd0080b03ecf5ab8d8a32af1903ac4ae45f0ba8109e9d4b83b'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(record, before, after, armed, dmesg, interrupts, pm, requested_seconds=30):
    if requested_seconds not in (30, 60, 120, 300):
        raise ValueError('only reviewed bounded RTC requests may be audited')
    if (record['boot_id'] != BOOT_ID or record['manifest_sha256'] != pm.MANIFEST_HASH or
            record['state'] != 'failed-no-retry' or record['requested_window_verified'] is not False or
            record['requested_alarm_seconds'] != requested_seconds or record['wake_irq_after'] != 223 or
            record.get('mem_returned') is not True):
        raise ValueError('only a stopped cycle with the explicit requested duration is in scope')
    start, finish = record['clock_before'], record['clock_after']
    elapsed = ((finish['boottime_ns'] - start['boottime_ns']) -
               (finish['monotonic_ns'] - start['monotonic_ns']))
    if elapsed != record['observed_suspended_ns'] or not 1_000_000_000 <= elapsed < (armed['remaining_seconds'] - 2) * 1_000_000_000:
        raise ValueError('the current cycle must prove real sleep and a distinct early wake')
    if (record['RTC_child_IRQ_after'] != record['RTC_child_IRQ_before'] or
            record['RTC_child_IRQ_before'] != armed['RTC_child_IRQ_before'] or
            record['alarm_after'] != str(armed['alarm_epoch'])):
        raise ValueError('RTC must still be armed and its child interrupt unchanged')
    if not re.search(r'^\s*223:\s+.*\bMT_SYSIRQ\s+194\s+Level\s+pecm30-md-ccif\s*$', interrupts, re.M):
        raise ValueError('recorded IRQ223 is not the normal MD CCIF hardware source')
    pm.verify(before, after, 'core')
    begin = start['monotonic_ns'] / 1e9 - 0.25
    end = finish['monotonic_ns'] / 1e9 + 0.25
    lines = []
    for line in dmesg.splitlines():
        timestamp = re.match(r'^\[\s*([0-9]+\.[0-9]+)\]', line)
        if timestamp and begin <= float(timestamp[1]) <= end:
            lines.append(line)
    current = '\n'.join(lines)
    if ('PM: suspend entry (deep)' not in current or 'PM: suspend exit' not in current or
            'suspend debug: Waiting' in current):
        raise ValueError('this cycle must contain actual deep entry/exit, not older or debug-stage logs')
    payloads = re.findall(r'pecm30-md-loader: at rx ch=10 seq=[0-9]+ len=([0-9]+)', current)
    if not payloads or max(map(int, payloads)) < 16:
        raise ValueError('no actual post-resume MD receive packet in this cycle')
    return {'boot_id': BOOT_ID, 'manifest_sha256': pm.MANIFEST_HASH,
            'state': 'physical-normal-CCIF-wake-and-native-owners-verified',
            'real_physical_MD_wake_verified': True, 'requested_RTC_window_verified': False,
            'requested_alarm_seconds': requested_seconds,
            'observed_suspended_ns': elapsed, 'kernel_wakeup_irq': 223, 'sysirq_hwirq': 194,
            'RTC_child_IRQ_unchanged': record['RTC_child_IRQ_after'],
            'RTC_alarm_still_armed_at_return': True, 'max_current_cycle_AT_rx_bytes': max(map(int, payloads)),
            'native_owner_and_original_boot_records_unchanged': True,
            'hardware_access': False, 'memory_written': False, 'data_enabled': False}


def classify(path, pm):
    for name, expected in HASHES.items():
        if digest(path / name) != expected:
            raise ValueError('frozen cycle evidence changed: ' + name)
    if digest(path.parents[1] / 'runner.py') != RUNNER_HASH:
        raise ValueError('the actual reviewed RTC-only runner changed')
    records = [json.loads((path / name).read_text()) for name in ('result.json', 'before.json', 'after.json', 'armed.json')]
    result = verify(*records, (path / 'dmesg.log').read_text(), (path / 'interrupts.txt').read_text(), pm)
    result['input_sha256'] = HASHES
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--evidence', type=Path, default=CYCLE)
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'evidence_read': False}))
        return
    if digest(PM_SOURCE) != PM_HASH:
        raise ValueError('accepted callback/owner verifier changed')
    specification = importlib.util.spec_from_file_location('ccif_wake_pm', PM_SOURCE)
    pm = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(pm)
    print(json.dumps(classify(arguments.evidence, pm), indent=2))


if __name__ == '__main__':
    main()
