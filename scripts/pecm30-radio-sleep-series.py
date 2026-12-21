#!/usr/bin/env python3
"""A once-only, continuous online-MD sleep series chained to the accepted real 15-second cycle."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASE = Path('/var/lib/pecm30-radio-sleep-series-20261210')
SINGLE = Path('/var/lib/pecm30-scp-template-20261210/deep-test.py')
SINGLE_HASH = 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250'
INITIAL = SINGLE.parent / ('deep-rtc-15s-' + BOOT_ID)
INITIAL_RESULT_HASH = '04a39d863172ff5bd995a31b6bb2694bcd348ce85da38c891cc4497dee90cfef'
INITIAL_AFTER_HASH = '4b4a3c1659767e0a2b1a8bffeae74f5a58375cefc94cc7eed37ffbb8c434a180'
PLAN = (30, 60, 120, 300)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def accepted():
    if digest(SINGLE) != SINGLE_HASH:
        raise ValueError('accepted real-sleep implementation changed')
    specification = importlib.util.spec_from_file_location('accepted_single_deep', SINGLE)
    single = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(single)
    return single, single.load_pm()


def initial_baseline(pm):
    if digest(INITIAL / 'result.json') != INITIAL_RESULT_HASH or digest(INITIAL / 'after.json') != INITIAL_AFTER_HASH:
        raise ValueError('the accepted first real-sleep evidence changed')
    result = json.loads((INITIAL / 'result.json').read_text())
    if (result['boot_id'] != BOOT_ID or result['manifest_sha256'] != pm.MANIFEST_HASH or
            result['state'] != 'online-MD-deep-RTC-and-native-owners-verified' or result['real_sleep_verified'] is not True):
        raise ValueError('a fully verified real-sleep predecessor is required')
    return json.loads((INITIAL / 'after.json').read_text())


def continuous(before, baseline, pm):
    if before['invariants'] != baseline['invariants']:
        raise ValueError('native owner or original startup evidence changed')
    if (any(before['parameters'][name] != baseline['parameters'][name] for name in pm.COUNTERS) or
            any(before['stats'][name] != baseline['stats'][name] for name in ('success', 'fail'))):
        raise ValueError('unrecorded PM activity broke the accepted evidence chain')


def wake_irq(hardware):
    try:
        value = hardware.read('/sys/power/pm_wakeup_irq')
    except OSError:
        return None
    return int(value) if value.isdecimal() else None


def native_progress(hardware, pm, destination):
    names = ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events',
             'svc_irq_fault', 'at_tty_tx_fault', 'md_exceptions')

    def sample():
        return {'monotonic_ns': time.monotonic_ns(), **{name: int(hardware.read(pm.PARAMETERS / name)) for name in names}}

    before = sample()
    deadline = time.monotonic() + 40
    while True:
        after = sample()
        if any(after[name] for name in ('svc_irq_fault', 'at_tty_tx_fault', 'md_exceptions')):
            raise ValueError('post-resume native transport fault')
        if after['at_rx_pkts'] > before['at_rx_pkts'] and after['at_tty_tx_sent_bytes'] > before['at_tty_tx_sent_bytes']:
            result = {'before': before, 'after': after, 'raw_AT_opened': False, 'commands_sent': False}
            pm.save(destination / 'native-progress.json', result)
            return result
        if time.monotonic() >= deadline:
            pm.save(destination / 'native-progress-timeout.json', {'before': before, 'after': after})
            raise TimeoutError('no complete fresh native TX/physical-RX cycle within 40 seconds')
        time.sleep(1)


def cycle(single, pm, hardware, before, seconds, destination, predecessor_hash):
    if seconds not in PLAN:
        raise ValueError('only the reviewed bounded sleep durations are allowed')
    hardware.guard()
    single.idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another RTC alarm is armed; leave it untouched')
    destination.mkdir(mode=0o700)
    result = {'boot_id': BOOT_ID, 'manifest_sha256': pm.MANIFEST_HASH, 'predecessor_sha256': predecessor_hash,
              'requested_alarm_seconds': seconds, 'state': 'attempted-once-no-retry',
              'requested_window_verified': False, 'real_sleep_verified': False, 'data_enabled': False}
    owned_alarm = None
    failure = None
    after = None
    try:
        pm.save(destination / 'before.json', before)
        irq_before = single.rtc_interrupts(hardware.read('/proc/interrupts'))
        result['wake_irq_before'] = wake_irq(hardware)
        single.idle_policy(hardware, pm)
        if hardware.read(pm.ALARM) not in ('', '0'):
            raise ValueError('another RTC owner appeared during preflight')
        os.sync()
        owned_alarm = int(hardware.read('/sys/class/rtc/rtc0/since_epoch')) + seconds
        pm.save(destination / 'alarm-ownership.json', {'epoch': owned_alarm, 'previous': ''})
        hardware.write(pm.ALARM, owned_alarm)
        if hardware.read(pm.ALARM) != str(owned_alarm):
            raise ValueError('RTC alarm readback mismatch')
        count = hardware.command(['timeout', '10', 'cat', '/sys/power/wakeup_count'], timeout=15)
        if not count.isdecimal():
            raise ValueError('invalid wakeup counter')
        hardware.write('/sys/power/wakeup_count', count)
        single.idle_policy(hardware, pm)
        remaining = owned_alarm - int(hardware.read('/sys/class/rtc/rtc0/since_epoch'))
        if hardware.read(pm.ALARM) != str(owned_alarm) or not seconds - 7 <= remaining <= seconds:
            raise ValueError('RTC guard no longer covers the reviewed sleep window')
        pm.save(destination / 'armed.json', {'alarm_epoch': owned_alarm, 'remaining_seconds': remaining,
                                           'RTC_child_IRQ_before': irq_before, 'wakeup_count': count})
        start = single.clocks()
        hardware.write('/sys/power/state', 'mem')
        finish = single.clocks()
        suspend_ns = ((finish['boottime_ns'] - start['boottime_ns']) -
                      (finish['monotonic_ns'] - start['monotonic_ns']))
        irq_after = single.rtc_interrupts(hardware.read('/proc/interrupts'))
        result.update(mem_returned=True, clock_before=start, clock_after=finish, observed_suspended_ns=suspend_ns,
                      RTC_child_IRQ_before=irq_before, RTC_child_IRQ_after=irq_after,
                      wake_irq_after=wake_irq(hardware), alarm_after=hardware.read(pm.ALARM))
        single.idle_policy(hardware, pm)
        after = hardware.after(before)
        pm.save(destination / 'after.json', after)
        pm.verify(before, after, 'core')
        if suspend_ns < (remaining - 2) * 1_000_000_000:
            raise ValueError('woke before the requested RTC window; stop, do not retry or count a full-window pass')
        if irq_after <= irq_before or result['alarm_after'] not in ('', '0'):
            raise ValueError('RTC child alarm delivery is not confirmed')
        result.update(state='online-MD-RTC-window-and-native-owners-verified',
                      requested_window_verified=True, real_sleep_verified=True)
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
                result.update(state='failed-cleanup-no-retry', requested_window_verified=False,
                              real_sleep_verified=False, cleanup_error=str(error))
        try:
            (destination / 'dmesg.log').write_text(hardware.command(['dmesg']) + '\n')
            (destination / 'interrupts.txt').write_text(hardware.read('/proc/interrupts') + '\n')
        except BaseException as error:
            failure = failure or error
            result.update(state='failed-evidence-no-retry', requested_window_verified=False,
                          real_sleep_verified=False, evidence_error=str(error))
        pm.save(destination / 'result.json', result)
    if failure is not None:
        raise failure
    return after, result


def run(boot_id, execute=False, hardware=None, modules=None, base=BASE):
    if boot_id != BOOT_ID:
        raise ValueError('only the accepted repaired boot may run this series')
    single, pm = modules or accepted()
    if single.BOOT_ID != boot_id or pm.BOOT_ID != boot_id:
        raise ValueError('accepted implementations are bound to another boot')
    hardware = hardware or pm.Hardware()
    hardware.guard()
    single.idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another RTC alarm is armed; leave it untouched')
    parent = pm.BASE / boot_id
    with (parent / 'test.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        baseline = initial_baseline(pm)
        before = hardware.snapshot()
        before['parameters'] = hardware.idle()
        continuous(before, baseline, pm)
        destination = base / boot_id
        if destination.exists():
            raise FileExistsError('series already attempted; no replay or retry')
        if not execute:
            return {'boot_id': boot_id, 'state': 'continuous-predecessor-and-sleep-series-preflight-passed',
                    'plan_seconds': list(PLAN), 'real_sleep_requested': False, 'data_enabled': False}
        base.mkdir(mode=0o700, exist_ok=True)
        destination.mkdir(mode=0o700)
        pm.save(destination / 'plan.json', {'boot_id': boot_id, 'manifest_sha256': pm.MANIFEST_HASH,
                                          'seconds': list(PLAN), 'initial_result_sha256': INITIAL_RESULT_HASH,
                                          'initial_after_sha256': INITIAL_AFTER_HASH})
        result = {'boot_id': boot_id, 'state': 'series-attempted-once-no-retry', 'completed_cycles': [],
                  'data_enabled': False, 'power_measured': False}
        predecessor_hash = INITIAL_RESULT_HASH
        try:
            for index, seconds in enumerate(PLAN, 1):
                before = hardware.snapshot()
                before['parameters'] = hardware.idle()
                continuous(before, baseline, pm)
                cycle_path = destination / f'{index:02d}-{seconds}s'
                baseline, observation = cycle(single, pm, hardware, before, seconds, cycle_path, predecessor_hash)
                native_progress(hardware, pm, cycle_path)
                current = hardware.snapshot()
                continuous(current, baseline, pm)
                result['completed_cycles'].append({'seconds': seconds, 'observed_suspended_ns': observation['observed_suspended_ns'],
                                                   'result_sha256': digest(cycle_path / 'result.json'),
                                                   'after_sha256': digest(cycle_path / 'after.json')})
                predecessor_hash = digest(cycle_path / 'result.json')
                pm.save(destination / f'accepted-{index:02d}.json', result['completed_cycles'][-1])
            result['state'] = 'all-four-online-MD-RTC-windows-and-fresh-native-recovery-verified'
        except BaseException as error:
            result.update(state='series-stopped-no-retry', error=str(error))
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
        print(json.dumps({'hardware_access': False, 'real_sleep_requested': False, 'data_enabled': False}))
        return
    if arguments.boot != BOOT_ID:
        parser.error('--boot must explicitly name the accepted repaired boot')
    print(json.dumps(run(arguments.boot, execute=arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
