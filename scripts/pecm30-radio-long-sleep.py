#!/usr/bin/env python3
"""Continue the verified RTC cycle once, distinguishing full windows from physical MD wakeups."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASE = Path('/var/lib/pecm30-radio-long-sleep-20261210')
PREDECESSOR = Path('/var/lib/pecm30-radio-suspend-rx-20261210') / BOOT_ID / 'sleep-60s'
PREDECESSOR_HASHES = {
    'result.json': '10266c006c55fba46348c148906943b2c4475e6669138508467b5ba39c5fcea3',
    'after.json': '92bac8014f952742508b6ed907bfc8d7feb26fdb040fd4474013b90aa86d89af',
}
BACKEND = Path('/var/lib/pecm30-radio-sleep-series-20261210/runner.py')
BACKEND_HASH = 'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92'
PROOF = BASE / 'ccif-wake-proof.py'
PROOF_HASH = 'be1667599f53f492146bf4b02bf5c229022835fb388ff113378eff27eb12cdf8'
PLAN = (120, 300)
EARLY_WAKE = 'woke before the requested RTC window; stop, do not retry or count a full-window pass'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def modules():
    if digest(BACKEND) != BACKEND_HASH or digest(PROOF) != PROOF_HASH:
        raise ValueError('accepted RTC/backend implementation changed')
    series = load('long_sleep_backend', BACKEND)
    single, pm = series.accepted()
    return series, single, pm, load('long_sleep_physical_proof', PROOF)


def baseline(pm):
    for name, expected in PREDECESSOR_HASHES.items():
        if digest(PREDECESSOR / name) != expected:
            raise ValueError('accepted second RTC cycle evidence changed: ' + name)
    result = json.loads((PREDECESSOR / 'result.json').read_text())
    if (result['boot_id'] != BOOT_ID or result['manifest_sha256'] != pm.MANIFEST_HASH or
            result['state'] != 'online-MD-RTC-window-and-native-owners-verified' or
            result['requested_alarm_seconds'] != 60 or result['requested_window_verified'] is not True or
            result['real_sleep_verified'] is not True):
        raise ValueError('a full second RTC window on the accepted boot/package is required')
    return json.loads((PREDECESSOR / 'after.json').read_text())


def physical_wake(directory, seconds, pm, proof):
    names = ('result.json', 'before.json', 'after.json', 'armed.json')
    records = [json.loads((directory / name).read_text()) for name in names]
    if records[0].get('error') != EARLY_WAKE or any(
            name in records[0] for name in ('cleanup_error', 'evidence_error')):
        raise ValueError('only a fully captured early-window refusal may be classified as an MD wake')
    report = proof.verify(*records, (directory / 'dmesg.log').read_text(),
                          (directory / 'interrupts.txt').read_text(), pm, requested_seconds=seconds)
    report['input_sha256'] = {name: digest(directory / name) for name in
                             (*names, 'dmesg.log', 'interrupts.txt')}
    pm.save(directory / 'physical-wake-proof.json', report)
    return records[2], records[0]


def run(boot_id, execute=False, hardware=None, accepted=None, base=BASE):
    if boot_id != BOOT_ID:
        raise ValueError('only the accepted current boot may continue the sleep plan')
    series, single, pm, proof = accepted or modules()
    if any(module.BOOT_ID != boot_id for module in (series, single, pm, proof)):
        raise ValueError('all accepted implementations must name the same boot')
    hardware = hardware or pm.Hardware()
    hardware.guard()
    single.idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another RTC alarm owner exists')
    parent = pm.BASE / boot_id
    with (parent / 'test.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = baseline(pm)
        before = hardware.snapshot()
        before['parameters'] = hardware.idle()
        series.continuous(before, previous, pm)
        if hardware.read(pm.PARAMETERS / 'at_rx_dump') != '0':
            raise ValueError('an external receive trace owner exists')
        destination = base / boot_id
        if destination.exists():
            raise FileExistsError('the continuation has already been attempted; no retry')
        if not execute:
            return {'state': 'second-RTC-cycle-continuation-preflight-passed',
                    'sleep_requested': False, 'plan_seconds': PLAN, 'data_enabled': False}
        destination.mkdir(mode=0o700)
        result = {'boot_id': boot_id, 'manifest_sha256': pm.MANIFEST_HASH,
                  'state': 'attempted-once-no-retry', 'plan_seconds': PLAN,
                  'completed_cycles': [], 'all_requested_RTC_windows_verified': False,
                  'data_enabled': False}
        pm.save(destination / 'attempt.json', result)
        predecessor_hash = PREDECESSOR_HASHES['result.json']
        try:
            for index, seconds in enumerate(PLAN, 1):
                before = hardware.snapshot()
                before['parameters'] = hardware.idle()
                series.continuous(before, previous, pm)
                directory = destination / f'{index:02d}-{seconds}s'
                try:
                    after, record = series.cycle(single, pm, hardware, before, seconds,
                                                 directory, predecessor_hash)
                    wake = 'RTC-full-window'
                except ValueError:
                    after, record = physical_wake(directory, seconds, pm, proof)
                    wake = 'physical-normal-CCIF-early-window'
                series.native_progress(hardware, pm, directory)
                result['completed_cycles'].append({
                    'requested_seconds': seconds, 'observed_suspended_ns': record['observed_suspended_ns'],
                    'wake': wake, 'full_RTC_window_verified': record['requested_window_verified'],
                    'result_sha256': digest(directory / 'result.json'),
                    'native_progress_sha256': digest(directory / 'native-progress.json')})
                pm.save(directory / 'accepted-outcome.json', result['completed_cycles'][-1])
                predecessor_hash = digest(directory / 'accepted-outcome.json')
                previous = after
            complete = all(cycle['full_RTC_window_verified'] for cycle in result['completed_cycles'])
            result['all_requested_RTC_windows_verified'] = complete
            result['state'] = ('both-RTC-windows-and-fresh-native-recovery-verified' if complete else
                               'physical-wake-recovery-verified-long-RTC-windows-still-incomplete')
        except BaseException as error:
            result.update(state='continuation-stopped-no-retry', error=str(error))
            raise
        finally:
            pm.save(destination / 'result.json', result)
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
        parser.error('--boot must explicitly name the current accepted boot')
    def interrupted(signum, frame):
        raise InterruptedError(f'continuation interrupted by signal {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    print(json.dumps(run(arguments.boot, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
