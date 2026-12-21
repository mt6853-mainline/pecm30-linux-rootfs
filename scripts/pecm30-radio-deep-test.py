#!/usr/bin/env python3
"""One 15-second RTC-protected real deep cycle after all four accepted online-MD debug stages."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
SOURCE = Path('/var/lib/pecm30-scp-template-20261210/pm-test.py')
SOURCE_HASH = '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055'
BASE = Path('/var/lib/pecm30-scp-template-20261210')
CPU_ONLINE = '/sys/devices/system/cpu/online'
MEM_SLEEP = '/sys/power/mem_sleep'


def load_pm():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('accepted single-write PM helper changed')
    specification = importlib.util.spec_from_file_location('online_md_pm', SOURCE)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def clocks():
    return {'monotonic_ns': time.monotonic_ns(), 'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)}


def rtc_interrupts(text):
    lines = [line for line in text.splitlines() if line.split() and line.split()[-1] == 'mt6397-rtc']
    if len(lines) != 1 or ':' not in lines[0]:
        raise ValueError('a unique RTC child IRQ, not the shared PMIC IRQ, is required')
    counts = []
    for value in lines[0].split(':', 1)[1].split():
        if not value.isdecimal():
            break
        counts.append(int(value))
    if not counts:
        raise ValueError('RTC child interrupt counters are absent')
    return sum(counts)


def idle_policy(hardware, pm):
    if (pm.selected(hardware.read(pm.PM_TEST)) != 'none' or
            pm.selected(hardware.read(MEM_SLEEP)) != 'deep' or hardware.read(CPU_ONLINE) != '0-7'):
        raise ValueError('real deep requires debug none, selected deep and all eight CPUs online')


def run(boot_id, hardware=None, pm=None, base=BASE, execute=False):
    if boot_id != BOOT_ID:
        raise ValueError('only the accepted repaired boot may enter this one deep cycle')
    pm = pm or load_pm()
    if pm.BOOT_ID != boot_id:
        raise ValueError('debug acceptance and real deep are bound to different boots')
    hardware = hardware or pm.Hardware()
    hardware.guard()
    idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another RTC alarm is armed; leave it untouched')
    parent = pm.BASE / boot_id
    with (parent / 'test.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for stage in pm.STAGES:
            record = json.loads((parent / stage / 'result.json').read_text())
            if (record['boot_id'] != boot_id or record['manifest_sha256'] != pm.MANIFEST_HASH or
                    record['state'] != 'pm-test-' + stage + '-verified-not-real-sleep'):
                raise ValueError('all four real debug stages on this exact boot/package are required')
        core = json.loads((parent / 'core/after.json').read_text())
        before = hardware.snapshot()
        before['parameters'] = hardware.idle()
        if before['invariants'] != core['invariants'] or any(
                before['parameters'][name] != core['parameters'][name] for name in pm.COUNTERS):
            raise ValueError('owners or PM counters changed since core acceptance')
        destination = base / ('deep-rtc-15s-' + boot_id)
        if destination.exists():
            raise FileExistsError('real deep has already been attempted; no retry')
        if not execute:
            return {'boot_id': boot_id, 'state': 'all-debug-stages-and-real-deep-preflight-passed',
                    'real_sleep_requested': False, 'data_enabled': False}
        destination.mkdir(mode=0o700)
        result = {'boot_id': boot_id, 'manifest_sha256': pm.MANIFEST_HASH, 'state': 'attempted-once-no-retry',
                  'real_sleep_verified': False, 'data_enabled': False, 'requested_alarm_seconds': 15}
        owned_alarm = None
        failure = None
        try:
            pm.save(destination / 'before.json', before)
            irq_before = rtc_interrupts(hardware.read('/proc/interrupts'))
            idle_policy(hardware, pm)
            if hardware.read(pm.ALARM) not in ('', '0'):
                raise ValueError('another RTC owner appeared during preflight')
            os.sync()
            owned_alarm = int(hardware.read('/sys/class/rtc/rtc0/since_epoch')) + 15
            pm.save(destination / 'alarm-ownership.json', {'epoch': owned_alarm, 'previous': ''})
            hardware.write(pm.ALARM, owned_alarm)
            if hardware.read(pm.ALARM) != str(owned_alarm):
                raise ValueError('RTC alarm readback mismatch')
            count = hardware.command(['timeout', '10', 'cat', '/sys/power/wakeup_count'], timeout=15)
            if not count.isdecimal():
                raise ValueError('invalid wakeup counter')
            hardware.write('/sys/power/wakeup_count', count)
            idle_policy(hardware, pm)
            remaining = owned_alarm - int(hardware.read('/sys/class/rtc/rtc0/since_epoch'))
            if hardware.read(pm.ALARM) != str(owned_alarm) or not 8 <= remaining <= 15:
                raise ValueError('RTC guard no longer covers a bounded real sleep')
            pm.save(destination / 'armed.json', {'alarm_epoch': owned_alarm, 'remaining_seconds': remaining,
                                               'RTC_child_IRQ_before': irq_before, 'wakeup_count': count})
            start = clocks()
            result['mem_requested'] = True
            hardware.write('/sys/power/state', 'mem')
            finish = clocks()
            suspend_ns = ((finish['boottime_ns'] - start['boottime_ns']) -
                          (finish['monotonic_ns'] - start['monotonic_ns']))
            irq_after = rtc_interrupts(hardware.read('/proc/interrupts'))
            result.update(mem_returned=True, clock_before=start, clock_after=finish,
                          observed_suspended_ns=suspend_ns, RTC_child_IRQ_before=irq_before,
                          RTC_child_IRQ_after=irq_after, alarm_after=hardware.read(pm.ALARM))
            if suspend_ns < max(5, remaining - 2) * 1_000_000_000:
                raise ValueError('CLOCK_BOOTTIME minus CLOCK_MONOTONIC does not prove the requested real sleep')
            if irq_after <= irq_before or result['alarm_after'] not in ('', '0'):
                raise ValueError('RTC child alarm delivery is not confirmed after real suspend')
            idle_policy(hardware, pm)
            after = hardware.after(before)
            pm.save(destination / 'after.json', after)
            pm.verify(before, after, 'core')
            if hardware.read(CPU_ONLINE) != '0-7':
                raise ValueError('all eight CPUs did not recover')
            result.update(state='online-MD-deep-RTC-and-native-owners-verified', real_sleep_verified=True)
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            if owned_alarm is not None:
                try:
                    alarm = hardware.read(pm.ALARM)
                    if alarm == str(owned_alarm):
                        hardware.write(pm.ALARM, '0')
                    elif alarm not in ('', '0'):
                        raise ValueError('another RTC owner appeared; its alarm is not cleared')
                    if hardware.read(pm.ALARM) not in ('', '0'):
                        raise ValueError('own RTC alarm cleanup did not finish')
                except BaseException as error:
                    failure = failure or error
                    result.update(state='failed-cleanup-no-retry', real_sleep_verified=False, cleanup_error=str(error))
            try:
                (destination / 'dmesg.log').write_text(hardware.command(['dmesg']) + '\n')
                (destination / 'interrupts.txt').write_text(hardware.read('/proc/interrupts') + '\n')
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-evidence-no-retry', real_sleep_verified=False, evidence_error=str(error))
            pm.save(destination / 'result.json', result)
        if failure is not None:
            raise failure
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--boot')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'real_sleep_requested': False, 'data_enabled': False}))
        return
    if arguments.boot != BOOT_ID:
        parser.error('--boot must explicitly name the accepted repaired boot')
    print(json.dumps(run(arguments.boot, execute=arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
