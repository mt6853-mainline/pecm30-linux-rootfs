#!/usr/bin/env python3
"""Continue the sealed devices cycle through standard logind debug stages and one RTC deep window."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('logind-series-v14-' + BOOT_ID)
FACTORY = BASE / 'logind-tools-v13/pecm30-logind-radio-live.py'
FACTORY_HASH = 'cacb68ef7e8711d26442faa9f6e962a456287199c1b88712e3055daa57ec5094'
PREDECESSOR = BASE / ('logind-devices-witness-v13-' + BOOT_ID)
PLAN = ('platform', 'processors', 'core', 'rtc-30s')
CAMPAIGN = 'v14'
INITIAL_PM = '11'
INITIAL_NOIRQ = '8'
PREDECESSOR_STATE = 'one-logind-devices-full-MM-recreate-and-actual-resume-EREG5-independently-verified'
BACKEND_HASH = 'b07c1f382babc239780e975de125bf2f8ca67d3b45e10571adef02a40f7e72ab'
JOURNAL_HASH = 'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee'
DEEP_HASH = 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen standard-sleep dependency changed: ' + path.name)
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def configure_campaign(name):
    global CAMPAIGN, INITIAL_PM, INITIAL_NOIRQ, PREDECESSOR_STATE, PREDECESSOR, EVIDENCE, PLAN, FACTORY, FACTORY_HASH
    FACTORY = BASE / 'logind-tools-v13/pecm30-logind-radio-live.py'
    FACTORY_HASH = 'cacb68ef7e8711d26442faa9f6e962a456287199c1b88712e3055daa57ec5094'
    if name == 'v14':
        INITIAL_PM, INITIAL_NOIRQ = '11', '8'
        PREDECESSOR_STATE = 'one-logind-devices-full-MM-recreate-and-actual-resume-EREG5-independently-verified'
        PREDECESSOR = BASE / ('logind-devices-witness-v13-' + BOOT_ID)
        PLAN = ('platform', 'processors', 'core', 'rtc-30s')
    elif name == 'v15':
        INITIAL_PM, INITIAL_NOIRQ = '12', '9'
        PREDECESSOR_STATE = 'one-logind-platform-and-actual-resume-EREG5-independently-verified'
        PREDECESSOR = BASE / ('logind-platform-witness-v14-' + BOOT_ID)
        PLAN = ('processors', 'core', 'rtc-30s')
    elif name == 'v16':
        INITIAL_PM, INITIAL_NOIRQ = '15', '12'
        PREDECESSOR_STATE = 'standard-logind-debug-chain-and-one-real-RTC-deep-verified'
        PREDECESSOR = BASE / ('logind-series-v15-' + BOOT_ID)
        FACTORY = BASE / 'logind-tools-v15/pecm30-logind-series-live.py'
        FACTORY_HASH = '3404aae5ea133c8a00f599a764975eac2c2c33264f702988eb44d9384a2eb7a8'
        PLAN = ('rtc-120s', 'rtc-300s')
    else:
        raise ValueError('only the sealed devices or independently witnessed platform continuation is allowed')
    CAMPAIGN = name
    EVIDENCE = BASE / ('logind-series-' + name + '-' + BOOT_ID)


def context(stage):
    if stage not in PLAN:
        raise ValueError('only the fixed new logind continuation stages are allowed')
    durations = {'rtc-30s': 30, 'rtc-120s': 120, 'rtc-300s': 300}
    return {'stage': stage, 'debug': 'none' if stage in durations else stage,
            'seconds': durations.get(stage, 90),
            'directory': EVIDENCE / stage,
            'runtime': Path('/run/pecm30-logind-' + CAMPAIGN + '-' + stage + '-' + BOOT_ID[:8]),
            'timer': 'pecm30-logind-' + CAMPAIGN + '-cleanup-' + stage + '-' + BOOT_ID[:8]}


def clocks():
    return {'monotonic_ns': time.monotonic_ns(), 'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)}


def optional_wake_irq(reader):
    try:
        value = reader.read('/sys/power/pm_wakeup_irq')
    except OSError as error:
        return {'irq': None, 'errno': error.errno}
    return {'irq': int(value) if value.isdecimal() else None, 'errno': None}


def physical_transport(reader, pm):
    return {name: int(reader.read(pm.PARAMETERS / name)) for name in
            ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events')}


def continuous(pm, previous, current):
    if (current['invariants'] != previous['invariants'] or
            current['modem']['dbus-path'] != previous['modem']['dbus-path'] or
            any(current['parameters'][name] != previous['parameters'][name] for name in pm.COUNTERS) or
            any(current['stats'][name] != previous['stats'][name] for name in ('success', 'fail'))):
        raise ValueError('unrecorded PM, modem-object or hardware-owner change between stages')


def quiescent(backend, reader, pm, current):
    if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another PM/RTC owner exists')
    if reader.read('/sys/power/mem_sleep') != 's2idle [deep]' or reader.read('/sys/devices/system/cpu/online') != '0-7':
        raise ValueError('selected deep mode or online CPUs changed')
    if backend.property_value('systemd-suspend.service', 'ActiveState') != 'inactive':
        raise ValueError('another systemd suspend action remains live')
    if backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                        'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false':
        raise ValueError('logind is already preparing a sleep action')
    for name in backend.TARGETS:
        backend.mask_identity(Path('/etc/systemd/system') / name)
        target = backend.CONTROL / name
        if backend.property_value(name, 'LoadState') != 'masked' or target.exists() or target.is_symlink():
            raise ValueError('another runtime sleep-target owner exists')
    if current['directory'].exists() or current['runtime'].exists():
        raise FileExistsError('this explicit logind stage was already prepared; no replay')


def cleanup_context(core, device, pm, reader, backend, current):
    if device.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('cleanup target boot/serial/manifest changed')
    owner_path = current['runtime'] / 'target-ownership.json'
    device.radio.protected(owner_path)
    ownership = json.loads(owner_path.read_text())
    if ownership['boot_id'] != BOOT_ID or set(ownership['targets']) != set(backend.TARGETS):
        raise ValueError('temporary target ownership record changed')
    backend.remove_targets(ownership, runtime=current['runtime'], control=backend.CONTROL)
    backend.command(['systemctl', 'daemon-reload'])
    if any(backend.property_value(name, 'LoadState') != 'masked' for name in backend.TARGETS):
        raise ValueError('persistent masks did not become effective again')
    if (backend.property_value('systemd-suspend.service', 'ActiveState') not in ('inactive', 'failed') or
            backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                             'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false'):
        raise ValueError('sleep action is still live; retain debug selection and RTC guard')
    if (current['directory'] / 'PM-ownership.json').is_file():
        policy = json.loads((current['directory'] / 'PM-ownership.json').read_text())
        if policy != {'original': 'none', 'stage': current['debug']}:
            raise ValueError('debug-selection ownership record changed')
        selected = pm.selected(reader.read(pm.PM_TEST))
        if selected not in (current['debug'], 'none'):
            raise ValueError('PM selection belongs to another owner; not changed')
        if selected != 'none':
            reader.write(pm.PM_TEST, 'none')
    alarm_path = current['directory'] / 'alarm-ownership.json'
    if alarm_path.is_file():
        owner = json.loads(alarm_path.read_text())
        alarm = reader.read(pm.ALARM)
        if alarm == str(owner['epoch']):
            reader.write(pm.ALARM, '0')
        elif alarm not in ('', '0'):
            raise ValueError('RTC alarm is now owned by someone else; not cleared')
    if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
        raise ValueError('PM selection/RTC cleanup was not verified')
    (current['directory'] / 'cleanup-verified').touch(exist_ok=True)


def verify_returned_sleep(observation):
    elapsed = ((observation['after']['boottime_ns'] - observation['before']['boottime_ns']) -
               (observation['after']['monotonic_ns'] - observation['before']['monotonic_ns']))
    if elapsed < max(5, observation['remaining_seconds'] - 10) * 1_000_000_000:
        raise ValueError('real RTC window ended too early; stop without retry or full-window credit')
    if observation['RTC_child_IRQ_after'] <= observation['RTC_child_IRQ_before'] or observation['alarm_after'] not in ('', '0'):
        raise ValueError('RTC alarm delivery is not proved at the actual systemd return, before modem reprobe')
    return elapsed


def verify_resume(pm, backend, before, after, current, journal):
    pm.verify(before, after, 'core' if current['debug'] == 'none' else current['debug'])
    if before['modem']['dbus-path'] == after['modem']['dbus-path']:
        raise ValueError('standard full-MM remove/rescan did not create a new modem object')
    if int(after['parameters']['at_tty_tx_sent_bytes']) <= int(before['parameters']['at_tty_tx_sent_bytes']):
        raise ValueError('no new native AT TX accompanied resume')
    signal_quality = after['modem']['generic']['signal-quality']
    if signal_quality['recent'] != 'yes' or int(signal_quality['value']) <= 0:
        raise ValueError('fresh positive signal quality has not recovered')
    return backend.native_resume(journal)


def cycle(core, device, pm, reader, backend, journal_helper, deep, previous, stage, predecessor_hash):
    current = context(stage)
    before = backend.capture(core, device, pm, reader, previous)
    continuous(pm, previous, before)
    quiescent(backend, reader, pm, current)
    current['directory'].mkdir(mode=0o700)
    core.save(current['directory'] / 'before.json', before)
    core.save(current['directory'] / 'predecessor.json', {'sha256': predecessor_hash, 'stage': stage})
    ownership = backend.prepare_targets(core, runtime=current['runtime'], control=backend.CONTROL)
    cursor = json.loads(backend.command(['journalctl', '-b', '_PID=68345', '-n', '1', '-o', 'json']))['__CURSOR']
    core.save(current['directory'] / 'journal-cursor.json', {'cursor': cursor})
    result = {'boot_id': BOOT_ID, 'manifest_sha256': MANIFEST_HASH, 'stage': stage, 'state': 'attempted-once-no-retry',
              'real_sleep_verified': False, 'RTC_full_window_verified': False, 'data_enabled': False,
              'MM_restart': False, 'MD_reset': False, 'SCP_reset': False, 'predecessor_sha256': predecessor_hash}
    failure = None
    after = None
    try:
        backend.command(['systemd-run', '--unit=' + current['timer'], '--on-active=150s', '--timer-property=AccuracySec=1s',
                         '/usr/bin/python3', str(Path(__file__).resolve()), '--campaign', CAMPAIGN,
                         '--cleanup-stage', stage, '--expect-boot-id', BOOT_ID])
        core.save(current['directory'] / 'PM-ownership.json', {'original': 'none', 'stage': current['debug']})
        if current['debug'] != 'none':
            reader.write(pm.PM_TEST, current['debug'])
        if pm.selected(reader.read(pm.PM_TEST)) != current['debug']:
            raise ValueError('owned PM debug selection was not read back')
        os.sync()
        alarm = int(reader.read('/sys/class/rtc/rtc0/since_epoch')) + current['seconds']
        core.save(current['directory'] / 'alarm-ownership.json', {'epoch': alarm, 'previous': ''})
        reader.write(pm.ALARM, alarm)
        if reader.read(pm.ALARM) != str(alarm):
            raise ValueError('bounded RTC protection was not read back')
        backend.expose_targets(ownership, runtime=current['runtime'], control=backend.CONTROL)
        backend.command(['systemctl', 'daemon-reload'])
        for name in backend.TARGETS:
            if (backend.property_value(name, 'LoadState') != 'loaded' or
                    backend.property_value(name, 'FragmentPath') != str(backend.CONTROL / name)):
                raise ValueError('this stage did not load its owned runtime target')
        if backend.command(['busctl', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                            'org.freedesktop.login1.Manager', 'CanSuspend']) != 's "yes"':
            raise ValueError('logind did not admit this bounded action')
        remaining = alarm - int(reader.read('/sys/class/rtc/rtc0/since_epoch'))
        if (reader.read(pm.ALARM) != str(alarm) or pm.selected(reader.read(pm.PM_TEST)) != current['debug'] or
                not current['seconds'] - 10 <= remaining <= current['seconds']):
            raise ValueError('RTC or selected stage changed before the single logind request')
        observation = {'remaining_seconds': remaining, 'RTC_child_IRQ_before': deep.rtc_interrupts(reader.read('/proc/interrupts')),
                       'physical_transport_before': physical_transport(reader, pm), 'before': clocks()}
        (current['directory'] / 'logind-request-attempt').touch(exist_ok=False)
        backend.command(['busctl', '--timeout=100s', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                         'org.freedesktop.login1.Manager', 'Suspend', 'b', 'false'], timeout=110)
        deadline = time.monotonic() + 45
        while True:
            count = reader.read(core.PARAMETERS / 'svc_pm_attempts')
            active = backend.property_value('systemd-suspend.service', 'ActiveState')
            preparing = backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                                         'org.freedesktop.login1.Manager', 'PreparingForSleep'])
            if count != before['parameters']['svc_pm_attempts'] and active in ('inactive', 'failed') and preparing == 'b false':
                break
            if time.monotonic() >= deadline:
                raise TimeoutError('the original sleep action is not terminal; no duplicate request')
            time.sleep(0.25)
        observation.update(after=clocks(), RTC_child_IRQ_after=deep.rtc_interrupts(reader.read('/proc/interrupts')),
                           alarm_after=reader.read(pm.ALARM), wake_irq_observation=optional_wake_irq(reader),
                           physical_transport_after=physical_transport(reader, pm))
        core.save(current['directory'] / 'returned-observation.json', observation)
        result['observed_suspended_ns'] = ((observation['after']['boottime_ns'] - observation['before']['boottime_ns']) -
                                         (observation['after']['monotonic_ns'] - observation['before']['monotonic_ns']))
        if backend.property_value('systemd-suspend.service', 'Result') != 'success':
            raise ValueError('systemd sleep action returned a failure')
        cleanup_context(core, device, pm, reader, backend, current)
        deadline = time.monotonic() + 70
        while True:
            try:
                after = backend.capture(core, device, pm, reader, before)
                journal = backend.command(['journalctl', '-b', '_PID=68345', '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
                native = verify_resume(pm, backend, before, after, current, journal)
                sleep_journal = backend.command(['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor,
                                                 '--no-pager', '-o', 'json'])
                invocation = journal_helper.invocation_from_journal(sleep_journal)
                break
            except (ValueError, OSError, subprocess.SubprocessError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        core.save(current['directory'] / 'after.json', after)
        (current['directory'] / 'new-MM.log').write_text(journal + '\n')
        (current['directory'] / 'systemd-sleep.jsonl').write_text(sleep_journal + '\n')
        result.update(hardware_and_native_resume_verified=True, systemd_sleep_invocation=invocation,
                      modem_before=before['modem']['dbus-path'], modem_after=after['modem']['dbus-path'], **native)
        if (reader.read('/sys/power/mem_sleep') != 's2idle [deep]' or
                reader.read('/sys/devices/system/cpu/online') != '0-7'):
            raise ValueError('selected deep mode or CPUs did not recover')
        if current['debug'] == 'none':
            result['observed_suspended_ns'] = verify_returned_sleep(observation)
            result.update(real_sleep_verified=True, RTC_full_window_verified=True,
                          state='standard-logind-RTC-deep-and-fresh-native-EREG5-verified')
        else:
            result['state'] = 'standard-logind-' + stage + '-debug-and-fresh-native-EREG5-verified'
    except BaseException as error:
        failure = error
        result.update(state='failed-no-retry', error=str(error))
    finally:
        try:
            cleanup_context(core, device, pm, reader, backend, current)
            backend.command(['systemctl', 'stop', current['timer'] + '.timer'])
        except BaseException as error:
            failure = failure or error
            result.update(state='failed-cleanup-no-retry', cleanup_error=str(error))
        for filename, arguments in (('kernel.log', ['dmesg']),
                                    ('MM-final.log', ['journalctl', '-b', '_PID=68345', '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])):
            try:
                (current['directory'] / filename).write_text(backend.command(arguments) + '\n')
            except BaseException as error:
                result[filename + '_error'] = str(error)
        core.save(current['directory'] / 'result.json', result)
    if failure is not None:
        raise failure
    return after, result


def preflight(core, device, pm, reader, backend):
    proof = json.loads((PREDECESSOR / 'result.json').read_text())
    if proof['state'] != PREDECESSOR_STATE:
        raise ValueError('the exact independently verified standard-debug predecessor is absent')
    if CAMPAIGN == 'v16':
        rtc = json.loads((PREDECESSOR / 'rtc-30s/result.json').read_text())
        if (proof['completed'] != ['processors', 'core', 'rtc-30s'] or rtc['real_sleep_verified'] is not True or
                rtc['RTC_full_window_verified'] is not True or rtc['native_EREG_post_resume_readback'] != 5):
            raise ValueError('the actual standard short-RTC window and its native recovery are unproved')
    elif proof['real_sleep'] is not False or proof['native_EREG_post_resume_readback'] != 5:
        raise ValueError('the exact independent debug/native witness is absent')
    accepted = json.loads((PREDECESSOR / 'after.json').read_text())
    before = reader.snapshot() if CAMPAIGN in ('v14', 'v16') else backend.capture(core, device, pm, reader, accepted)
    continuous(pm, accepted, before)
    if (before['stats']['success'] != INITIAL_PM or before['stats']['fail'] != '0' or
            before['parameters']['svc_pm_attempts'] != INITIAL_PM or before['parameters']['svc_pm_noirq_count'] != INITIAL_NOIRQ or
            before['invariants']['owners']['ModemManager']['MainPID'] != '68345'):
        raise ValueError('the sealed campaign PM and native process baseline changed')
    quiescent(backend, reader, pm, context(PLAN[0]))
    if EVIDENCE.exists():
        raise FileExistsError('this standard sleep continuation was already attempted; no replay')
    if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
        raise ValueError('insufficient evidence/cleanup headroom')
    return before


def run(core, device, pm, reader, backend, journal_helper, deep, execute=False, executor=cycle):
    with device.lock():
        previous = preflight(core, device, pm, reader, backend)
        if not execute:
            return {'state': 'standard-logind-new-debug-and-RTC-series-preflight-passed', 'sleep_requested': False, 'plan': PLAN}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', previous)
        result = {'state': 'attempted-once-stop-on-first-failure', 'boot_id': BOOT_ID, 'completed': [],
                  'campaign': CAMPAIGN, 'data_enabled': False, 'MD_reset': False, 'MM_restart': False}
        try:
            predecessor = core.digest(PREDECESSOR / 'result.json')
            for stage in PLAN:
                previous, outcome = executor(core, device, pm, reader, backend, journal_helper, deep, previous, stage, predecessor)
                result['completed'].append(stage)
                predecessor = core.digest(context(stage)['directory'] / 'result.json')
            core.save(EVIDENCE / 'after.json', previous)
            result.update(state=('standard-logind-two-long-RTC-windows-and-fresh-native-recovery-verified' if CAMPAIGN == 'v16'
                                 else 'standard-logind-debug-chain-and-one-real-RTC-deep-verified'),
                          final_PM_success=previous['stats']['success'], final_modem=previous['modem']['dbus-path'])
            return result
        except BaseException as error:
            result.update(state='failed-no-retry-no-later-stage', error=str(error))
            raise
        finally:
            core.save(EVIDENCE / 'result.json', result)


def main():
    def interrupted(signum, frame):
        raise InterruptedError('standard-sleep controller interrupted: ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign', choices=('v14', 'v15', 'v16'), default='v14')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--cleanup-stage', choices=('platform', 'processors', 'core', 'rtc-30s', 'rtc-120s', 'rtc-300s'))
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    configure_campaign(arguments.campaign)
    if not any((arguments.execute, arguments.preflight_only, arguments.cleanup_stage)):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False, 'plan': PLAN}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed standard-logind boot')
    factory = load('logind_v14_factory', FACTORY, FACTORY_HASH)
    backend = load('logind_v14_backend', SOURCE / 'pecm30-logind-radio-test.py', BACKEND_HASH)
    core, device, pm, reader = factory.hardware()
    if arguments.cleanup_stage:
        cleanup_context(core, device, pm, reader, backend, context(arguments.cleanup_stage))
        return
    journal_helper = load('logind_v14_journal', SOURCE / 'pecm30-logind-radio-journal.py', JOURNAL_HASH)
    deep = load('logind_v14_RTC', SOURCE / 'pecm30-radio-deep-test.py', DEEP_HASH)
    print(json.dumps(run(core, device, pm, reader, backend, journal_helper, deep, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
