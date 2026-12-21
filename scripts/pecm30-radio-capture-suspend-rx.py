#!/usr/bin/env python3
"""Capture one new bounded sleep's receive traffic, chained to the verified physical-CCIF wake."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASE = Path('/var/lib/pecm30-radio-suspend-rx-20261210')
SERIES = Path('/var/lib/pecm30-radio-sleep-series-20261210/runner.py')
SERIES_HASH = 'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92'
PREDECESSOR = SERIES.parent / BOOT_ID / '01-30s'
AFTER_HASH = '5bc097d13d596756f78088c13300d89b7834c81e8fb72c0d20ef7bccf625656f'
RESULT_HASH = 'a72eb30f42a2a0c7944444e2d6259aa8f5230a071fd44d356891c2799f2f49bd'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(boot_id, execute=False):
    if boot_id != BOOT_ID:
        raise ValueError('only the current verified physical-wake boot is allowed')
    if (digest(SERIES) != SERIES_HASH or digest(PREDECESSOR / 'after.json') != AFTER_HASH or
            digest(PREDECESSOR / 'result.json') != RESULT_HASH):
        raise ValueError('the immutable verified wake predecessor or backend changed')
    specification = importlib.util.spec_from_file_location('suspend_rx_backend', SERIES)
    series = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(series)
    single, pm = series.accepted()
    hardware = pm.Hardware()
    hardware.guard()
    before = hardware.snapshot()
    before['parameters'] = hardware.idle()
    baseline = json.loads((PREDECESSOR / 'after.json').read_text())
    series.continuous(before, baseline, pm)
    single.idle_policy(hardware, pm)
    if not execute:
        return {'boot_id': boot_id, 'state': 'new-suspend-trace-preflight-passed', 'sleep_requested': False}
    if hardware.read(pm.PARAMETERS / 'at_rx_dump') != '1':
        raise ValueError('bounded receive-only trace is not armed by its restore-protected owner')
    after, result = series.cycle(single, pm, hardware, before, 60,
                                 BASE / BOOT_ID / 'sleep-60s', RESULT_HASH)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--boot')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False}))
        return
    if arguments.boot != BOOT_ID:
        parser.error('--boot must explicitly name the verified current boot')
    print(json.dumps(run(arguments.boot, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
