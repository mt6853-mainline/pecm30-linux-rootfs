#!/usr/bin/env python3
"""Fresh debug stages and one traced RTC window after verified native EREG5 ownership."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('EREG-PM-v11b-' + BOOT_ID)
SOURCE = Path(__file__).resolve().parent
FACTORY = BASE / 'observe-tools-v11/pecm30-ereg-filter-live.py'
FACTORY_HASH = '850394957a1fda76c2e3317b7701953474f07a705743faa7907f7e6024d3f229'
MANIFEST_HASH = '67c473c0c167c86f5b417f4cdcf4b91c022fce1c028da2bb3e91083f568eca54'
RADIO = Path('/var/lib/pecm30-radio-startup')
PARAMETER = Path('/sys/module/pecm30_md_loader/parameters/at_rx_dump')
TIMER = 'pecm30-ereg-deep-trace-restore-b-5521dcea'
OLD_FAILURE = Path('/var/lib/pecm30-md-voltage-sync-20261210') / ('PM-generation2-' + BOOT_ID) / ('deep-rtc-15s-' + BOOT_ID) / 'result.json'
OLD_FAILURE_HASH = '8d73e21cdbb92266e87ffe4e9776265b56d5bca421c5a19ec6be86cd9f27c7f2'
CONTROL_FAILURE = BASE / ('EREG-PM-v11-' + BOOT_ID) / 'result.json'
CONTROL_FAILURE_HASH = '65e321313788c0ed810970ff68c12595ea16cc0d997cc371a082b12bcff974fb'
EXPECTED_COUNTERS = {'svc_pm_attempts': '5', 'svc_pm_refused': '0', 'svc_pm_suspends': '5',
                     'svc_pm_resumes': '5', 'svc_pm_noirq_count': '4'}


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen EREG PM dependency changed: ' + path.name)
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def initial_counters(snapshot):
    if (any(snapshot['parameters'][name] != value for name, value in EXPECTED_COUNTERS.items()) or
            snapshot['stats']['success'] != '5' or snapshot['stats']['fail'] != '0'):
        raise ValueError('the recorded four-debug/one-early-wake baseline changed')


def continuous(pm, before, previous):
    if (before['invariants'] != previous['invariants'] or
            any(before['parameters'][name] != previous['parameters'][name] for name in pm.COUNTERS) or
            any(before['stats'][name] != previous['stats'][name] for name in ('success', 'fail'))):
        raise ValueError('unrecorded PM activity or native owner change')


def preflight(core, device, pm, single, hardware):
    hardware.guard()
    single.idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0') or hardware.read(PARAMETER) != '0':
        raise ValueError('another RTC or trace owner exists')
    if EVIDENCE.exists():
        raise FileExistsError('this new EREG PM chain has already been attempted')
    device.radio.protected(CONTROL_FAILURE)
    if hashlib.sha256(CONTROL_FAILURE.read_bytes()).hexdigest() != CONTROL_FAILURE_HASH:
        raise ValueError('preserved pre-PM controller failure changed')
    control = json.loads(CONTROL_FAILURE.read_text())
    if control['completed'] or control['error'] != '[Errno 11] Resource temporarily unavailable':
        raise ValueError('previous controller was not stopped before PM execution')
    device.radio.protected(OLD_FAILURE)
    if hashlib.sha256(OLD_FAILURE.read_bytes()).hexdigest() != OLD_FAILURE_HASH:
        raise ValueError('original early-wake evidence changed')
    failure = json.loads(OLD_FAILURE.read_text())
    if failure['state'] != 'failed-no-retry' or failure.get('real_sleep_verified') or failure['observed_suspended_ns'] >= 1_000_000_000:
        raise ValueError('predecessor is not the preserved early-wake failure')
    cycle_path = BASE / ('EREG-MM-cycle-v11-' + BOOT_ID)
    for filename in ('result.json', 'after.json'):
        device.radio.protected(cycle_path / filename)
    cycle = json.loads((cycle_path / 'result.json').read_text())
    if (cycle['state'] != 'native-MM-stop-restored0-and-new-MM-readback5-verified' or
            cycle['MM_before'] != '54702' or cycle['MM_after'] != '56394' or
            cycle['original_mode_restored'] != 0 or cycle['actual_native_readback'] != 5):
        raise ValueError('native disable/restore and fresh EREG5 predecessor is absent')
    before = hardware.snapshot()
    initial_counters(before)
    if before['invariants'] != json.loads((cycle_path / 'after.json').read_text())['invariants']:
        raise ValueError('owners changed since native EREG restoration/reapply')
    if before['modem']['generic']['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none':
        raise ValueError('original automatic selection is absent')
    modes = json.loads((BASE / ('LTE-NR-EREG-filter-v11-' + BOOT_ID) / 'result.json').read_text())
    if not modes.get('LTE_MM_mode_and_registration_verified') or modes['state'] != 'automatic-boot-MM-LTE-and-NR-roundtrip-verified':
        raise ValueError('native EREG package LTE/NR regression is absent')
    trace = BASE / ('passive-rx-EREG-filter-mode5-' + BOOT_ID)
    if (trace / 'exit-status').read_text().strip() != '0' or not (trace / 'restored').exists():
        raise ValueError('bounded EREG5 native-traffic observation is incomplete')
    for unit in ('pecm30-ereg-filter-modes-5521', 'pecm30-ereg-MM-cycle-5521', 'pecm30-ereg-filter-rx-5521'):
        if hardware.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != '0':
            raise ValueError('a predecessor controller remains live')
    if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
        raise ValueError('insufficient PM evidence headroom')
    return before


def restore_trace():
    if (Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT_ID or
            hashlib.sha256((RADIO / 'bundle.json').read_bytes()).hexdigest() != MANIFEST_HASH):
        raise ValueError('trace restoration target or bundle changed')
    ownership = json.loads((EVIDENCE / 'trace-owner.json').read_text())
    if ownership != {'boot_id': BOOT_ID, 'original': '0', 'generation': 2}:
        raise ValueError('trace ownership record changed')
    if Path('/sys/module/pecm30_md_loader/parameters/resource_generation').read_text().strip() != '2':
        raise ValueError('trace belongs to another MD generation')
    value = PARAMETER.read_text().strip()
    if value == '1':
        PARAMETER.write_text('0\n')
    elif value != '0':
        raise ValueError('trace value is owned by someone else')
    if PARAMETER.read_text().strip() != '0':
        raise ValueError('trace cleanup readback failed')
    (EVIDENCE / 'trace-restored').touch(exist_ok=True)


def arm_trace(core, hardware):
    if hardware.read(PARAMETER) != '0':
        raise ValueError('trace changed before the real RTC window')
    core.save(EVIDENCE / 'trace-owner.json', {'boot_id': BOOT_ID, 'original': '0', 'generation': 2})
    hardware.command(['systemd-run', '--unit=' + TIMER, '--on-active=90s', '--timer-property=AccuracySec=1s',
                      '/usr/bin/python3', str(Path(__file__).resolve()), '--restore-trace', '--expect-boot-id', BOOT_ID])
    hardware.write(PARAMETER, '1')
    if hardware.read(PARAMETER) != '1':
        raise ValueError('bounded trace was not armed')


def run(core, device, pm, single, series, hardware, execute=False):
    before = preflight(core, device, pm, single, hardware)
    if not execute:
        return {'state': 'new-EREG5-PM-chain-preflight-passed', 'sleep_requested': False}
    EVIDENCE.mkdir(mode=0o700)
    core.save(EVIDENCE / 'before.json', before)
    result = {'boot_id': BOOT_ID, 'manifest_sha256': MANIFEST_HASH, 'state': 'attempted-once-no-retry',
              'completed': [], 'new_native_EREG_mode': 5, 'MD_reset': False, 'data_enabled': False}
    failure = None
    try:
        for stage in pm.STAGES:
            continuous(pm, hardware.snapshot(), before)
            pm.run(stage, BOOT_ID, hardware=hardware, base=pm.BASE)
            before = json.loads((pm.BASE / BOOT_ID / stage / 'after.json').read_text())
            result['completed'].append('pm_test=' + stage)
        continuous(pm, hardware.snapshot(), before)
        arm_trace(core, hardware)
        result['deep'] = single.run(BOOT_ID, hardware=hardware, pm=pm, base=EVIDENCE, execute=True)
        result['completed'].append('real-RTC-15s')
        result['native_progress'] = series.native_progress(hardware, pm, EVIDENCE)
        core.save(EVIDENCE / 'after.json', hardware.snapshot())
        result['state'] = 'EREG5-new-debug-chain-real-RTC-and-native-progress-verified'
    except BaseException as error:
        failure = error
        result.update(state='failed-no-automatic-retry', error=str(error))
    finally:
        if (EVIDENCE / 'trace-owner.json').exists():
            try:
                restore_trace()
                hardware.command(['systemctl', 'stop', TIMER + '.timer'])
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-cleanup-no-retry', trace_cleanup_error=str(error))
        try:
            (EVIDENCE / 'dmesg-final.log').write_text(hardware.command(['dmesg']) + '\n')
            (EVIDENCE / 'interrupts-final.txt').write_text(hardware.read('/proc/interrupts') + '\n')
            core.save(EVIDENCE / 'final-health.json', hardware.snapshot())
        except BaseException as error:
            failure = failure or error
            if result['state'] == 'EREG5-new-debug-chain-real-RTC-and-native-progress-verified':
                result['state'] = 'failed-final-observation-no-retry'
            result['final_observation_error'] = str(error)
        core.save(EVIDENCE / 'result.json', result)
    if failure is not None:
        raise failure
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--restore-trace', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only or arguments.restore_trace):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the unchanged EREG5 second lease')
    if arguments.restore_trace:
        restore_trace()
        return
    factory = load('ereg_PM_live', FACTORY, FACTORY_HASH)
    core, device, pm, hardware = factory.hardware()
    pm.BASE = EVIDENCE / 'debug'
    single = load('ereg_PM_deep', SOURCE / 'pecm30-radio-deep-test.py', 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250')
    series = load('ereg_PM_progress', SOURCE / 'pecm30-radio-sleep-series.py', 'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92')
    single.BOOT_ID = BOOT_ID
    with device.lock():
        print(json.dumps(run(core, device, pm, single, series, hardware, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
