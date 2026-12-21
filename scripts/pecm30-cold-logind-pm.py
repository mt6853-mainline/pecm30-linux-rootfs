#!/usr/bin/env python3
"""Run one standard logind PM chain on the actual source-managed cold boot, without data or resets."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-source-coldboot-20261210')
EVIDENCE = BASE / ('logind-pm-v1-' + BOOT_ID)
FACTORY = BASE / 'observe-v1/pecm30-source-cold-state.py'
FACTORY_HASH = '58880a975d1980c66ebfb5b9e69b6cff9084bea9ed4ae3ec66d04f04afe1b185'
BACKEND = Path('/var/lib/pecm30-creg-state-20261210/logind-tools-v16/pecm30-logind-radio-test.py')
BACKEND_HASH = 'b07c1f382babc239780e975de125bf2f8ca67d3b45e10571adef02a40f7e72ab'
JOURNAL = BACKEND.with_name('pecm30-logind-radio-journal.py')
JOURNAL_HASH = 'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee'
DEEP = Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-deep-test.py')
DEEP_HASH = 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250'
PLAN = ('devices', 'platform', 'processors', 'core', 'rtc-30s', 'rtc-120s')
DYNAMIC_SOURCE = {'source_requests_on', 'source_requests_off', 'source_users', 'source_pending', 'source_awake'}
TARGETS = ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('frozen cold-logind dependency changed: ' + path.name)
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def context(stage):
    if stage not in PLAN:
        raise ValueError('only the fixed cold-logind stages are allowed')
    return {'stage': stage, 'debug': 'none' if stage.startswith('rtc-') else stage,
            'seconds': {'rtc-30s': 30, 'rtc-120s': 120}.get(stage, 90),
            'directory': EVIDENCE / stage,
            'runtime': Path('/run/pecm30-cold-logind-v1-' + stage + '-' + BOOT_ID[:8]),
            'timer': 'pecm30-cold-logind-cleanup-v1-' + stage + '-' + BOOT_ID[:8]}


def clocks():
    return {'monotonic_ns': time.monotonic_ns(), 'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)}


def identity(factory, device, native=True):
    radio = device.radio
    if radio.identity() != BOOT_ID or digest(factory.BASE / 'bundle.json') != factory.MANIFEST_HASH:
        raise ValueError('actual cold boot or installed bundle changed')
    radio.verify_bundle()
    for name, expected in factory.RECORDS.items():
        if digest(factory.BASE / name) != expected:
            raise ValueError('actual cold startup record changed')
    for name, expected in factory.MODULES.items():
        if (Path('/sys/module') / name).stat().st_ino != expected:
            raise ValueError('actual cold provider incarnation changed')
    if not native:
        return
    radio.data_guard()
    for unit, (pid, starttime) in factory.OWNERS.items():
        for name, expected in (('MainPID', pid), ('NRestarts', '0'), ('ActiveState', 'active')):
            if device.command(['systemctl', 'show', unit, '-p', name, '--value']) != expected:
                raise ValueError('original cold native process changed')
        if Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19] != starttime:
            raise ValueError('original cold native process starttime changed')
    routes = json.loads(device.command(['ip', '-j', 'route', 'show', 'default']))
    if not routes or any(route.get('dev') != 'wlan0' for route in routes):
        raise ValueError('WLAN must remain the only default route')


def dependencies():
    factory = load('cold_logind_factory', FACTORY, FACTORY_HASH)
    backend = load('cold_logind_owned_targets', BACKEND, BACKEND_HASH)
    backend.BOOT_ID = BOOT_ID
    journal = load('cold_logind_actual_journal', JOURNAL, JOURNAL_HASH)
    deep = load('cold_logind_RTC_interrupt', DEEP, DEEP_HASH)
    core, device, pm, initial_reader = factory.hardware()

    class Reader(pm.Hardware):
        def snapshot(self):
            identity(factory, device)
            self.guard()
            if (self.read('/sys/devices/system/cpu/online') != '0-7' or
                    pm.selected(self.read('/sys/power/mem_sleep')) != 'deep'):
                raise ValueError('all CPUs or selected deep mode changed')
            source = device.radio.load_startup().SOURCE_POLICY.observe('online-idle')
            if source['owner']['generation'] != '1' or int(source['owner']['source_requests_on']) < 9029:
                raise ValueError('actual cold source generation or completed history changed')
            parameters = self.parameters()
            if any(parameters[name] != expected for name, expected in pm.EXPECTED.items()):
                raise ValueError('transport health or PM cleanup failed')
            modem = backend.modem_snapshot(device)
            quality = modem['generic']['signal-quality']
            if quality['recent'] != 'yes' or int(quality['value']) <= 0:
                raise ValueError('fresh positive signal has not recovered')
            return {'parameters': parameters, 'source': source, 'modem': modem,
                    'stats': {path.name: self.read(path) for path in Path('/sys/power/suspend_stats').iterdir()},
                    'invariants': {'owners': factory.OWNERS, 'modules': factory.MODULES, 'records': factory.RECORDS,
                                   'resources': {name: value for name, value in source['owner'].items()
                                                 if name not in DYNAMIC_SOURCE}}}

    return factory, core, device, pm, initial_reader, Reader(), backend, journal, deep


def continuous(pm, previous, current):
    if (current['invariants'] != previous['invariants'] or current['stats'] != previous['stats'] or
            current['modem']['dbus-path'] != previous['modem']['dbus-path'] or
            any(current['parameters'][name] != previous['parameters'][name] for name in pm.COUNTERS) or
            int(current['source']['owner']['source_requests_on']) < int(previous['source']['owner']['source_requests_on'])):
        raise ValueError('unrecorded PM, modem, resource or source-history change between stages')


def quiescent(pm, reader, backend):
    if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another PM/RTC owner exists')
    if backend.property_value('systemd-suspend.service', 'ActiveState') != 'inactive':
        raise ValueError('another systemd sleep action is live')
    if backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                        'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false':
        raise ValueError('logind already owns a sleep transition')
    for name in TARGETS:
        backend.mask_identity(Path('/etc/systemd/system') / name)
        target = backend.CONTROL / name
        if backend.property_value(name, 'LoadState') != 'masked' or target.exists() or target.is_symlink():
            raise ValueError('persistent masks or runtime sleep-target ownership changed')


def cleanup(factory, device, pm, reader, backend, current):
    identity(factory, device, native=False)
    owner_path = current['runtime'] / 'target-ownership.json'
    device.radio.protected(owner_path)
    ownership = json.loads(owner_path.read_text())
    if ownership['boot_id'] != BOOT_ID or set(ownership['targets']) != set(backend.TARGETS):
        raise ValueError('temporary target ownership record changed')
    backend.remove_targets(ownership, runtime=current['runtime'], control=backend.CONTROL)
    backend.command(['systemctl', 'daemon-reload'])
    if any(backend.property_value(name, 'LoadState') != 'masked' for name in TARGETS):
        raise ValueError('persistent sleep masks did not become effective again')
    if (backend.property_value('systemd-suspend.service', 'ActiveState') not in ('inactive', 'failed') or
            backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                             'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false'):
        raise ValueError('sleep transition is live; retain PM selection and RTC protection')
    policy_path = current['directory'] / 'PM-ownership.json'
    if policy_path.is_file():
        if json.loads(policy_path.read_text()) != {'original': 'none', 'stage': current['debug']}:
            raise ValueError('owned PM selection record changed')
        selected = pm.selected(reader.read(pm.PM_TEST))
        if selected not in ('none', current['debug']):
            raise ValueError('foreign PM selection; not changed')
        if selected != 'none':
            reader.write(pm.PM_TEST, 'none')
    alarm_path = current['directory'] / 'alarm-ownership.json'
    if alarm_path.is_file():
        alarm = reader.read(pm.ALARM)
        owner = json.loads(alarm_path.read_text())
        if alarm == str(owner['epoch']):
            reader.write(pm.ALARM, '0')
        elif alarm not in ('', '0'):
            raise ValueError('foreign RTC alarm; not cleared')
    quiescent(pm, reader, backend)
    (current['directory'] / 'cleanup-verified').touch(exist_ok=True)


def observation(pm, reader, deep):
    try:
        wake = {'irq': reader.read('/sys/power/pm_wakeup_irq'), 'errno': None}
    except OSError as error:
        wake = {'irq': None, 'errno': error.errno}
    return {'clock': clocks(), 'RTC_child_IRQ': deep.rtc_interrupts(reader.read('/proc/interrupts')),
            'alarm': reader.read(pm.ALARM), 'wake_irq': wake,
            'transport': {name: int(reader.read(pm.PARAMETERS / name)) for name in
                          ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events')}}


def verify(pm, backend, journal_helper, before, after, current, mm_journal, sleep_journal, returned, armed):
    pm.verify(before, after, 'core' if current['debug'] == 'none' else current['debug'])
    if any(after['stats'][name] != value for name, value in before['stats'].items() if name != 'success'):
        raise ValueError('kernel failure history changed')
    if (before['modem']['dbus-path'] == after['modem']['dbus-path'] or
            int(after['parameters']['at_tty_tx_sent_bytes']) <= int(before['parameters']['at_tty_tx_sent_bytes']) or
            int(after['source']['owner']['source_requests_on']) <= int(before['source']['owner']['source_requests_on'])):
        raise ValueError('new modem object and actual managed native traffic are unproved')
    native = backend.native_resume(mm_journal)
    invocation = journal_helper.invocation_from_journal(sleep_journal)
    suspended_ns = ((returned['clock']['boottime_ns'] - armed['clock']['boottime_ns']) -
                    (returned['clock']['monotonic_ns'] - armed['clock']['monotonic_ns']))
    result = {**native, 'systemd_sleep_invocation': invocation, 'observed_suspended_ns': suspended_ns,
              'real_sleep_verified': False, 'RTC_full_window_verified': False}
    if current['debug'] == 'none':
        if suspended_ns < max(5, armed['remaining_seconds'] - 10) * 1_000_000_000:
            raise ValueError('real RTC window ended early; preserve evidence, do not retry')
        if returned['RTC_child_IRQ'] <= armed['RTC_child_IRQ'] or returned['alarm'] not in ('', '0'):
            raise ValueError('actual RTC child alarm delivery is unproved')
        result.update(real_sleep_verified=True, RTC_full_window_verified=True)
    return result


def cycle(factory, core, device, pm, reader, backend, journal_helper, deep, previous, stage, predecessor):
    current = context(stage)
    before = reader.snapshot()
    continuous(pm, previous, before)
    quiescent(pm, reader, backend)
    if current['directory'].exists() or current['runtime'].exists():
        raise FileExistsError('this cold-logind stage was already prepared; no replay')
    current['directory'].mkdir(mode=0o700)
    core.save(current['directory'] / 'before.json', before)
    ownership = backend.prepare_targets(core, runtime=current['runtime'], control=backend.CONTROL)
    pid = factory.OWNERS['ModemManager'][0]
    cursor = json.loads(backend.command(['journalctl', '-b', '_PID=' + pid, '-n', '1', '-o', 'json']))['__CURSOR']
    core.save(current['directory'] / 'journal-cursor.json', {'cursor': cursor})
    result = {'state': 'attempted-once-no-retry', 'boot_id': BOOT_ID, 'manifest_sha256': factory.MANIFEST_HASH,
              'stage': stage, 'predecessor_sha256': predecessor, 'real_sleep_verified': False,
              'RTC_full_window_verified': False, 'data_enabled': False, 'MD_reset': False, 'MM_restart': False}
    failure = None
    after = None
    try:
        backend.command(['systemd-run', '--unit=' + current['timer'], '--on-active=' + str(current['seconds'] + 120) + 's',
                         '--timer-property=AccuracySec=1s', '/usr/bin/python3', str(Path(__file__).resolve()),
                         '--cleanup-stage', stage, '--expect-boot-id', BOOT_ID])
        core.save(current['directory'] / 'PM-ownership.json', {'original': 'none', 'stage': current['debug']})
        if current['debug'] != 'none':
            reader.write(pm.PM_TEST, current['debug'])
        os.sync()
        alarm = int(reader.read('/sys/class/rtc/rtc0/since_epoch')) + current['seconds']
        core.save(current['directory'] / 'alarm-ownership.json', {'epoch': alarm, 'previous': ''})
        reader.write(pm.ALARM, alarm)
        if reader.read(pm.ALARM) != str(alarm) or pm.selected(reader.read(pm.PM_TEST)) != current['debug']:
            raise ValueError('owned RTC or PM selection was not read back')
        backend.expose_targets(ownership, runtime=current['runtime'], control=backend.CONTROL)
        backend.command(['systemctl', 'daemon-reload'])
        for name in backend.TARGETS:
            if (backend.property_value(name, 'LoadState') != 'loaded' or
                    backend.property_value(name, 'FragmentPath') != str(backend.CONTROL / name)):
                raise ValueError('private runtime sleep target was not loaded')
        if backend.command(['busctl', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                            'org.freedesktop.login1.Manager', 'CanSuspend']) != 's "yes"':
            raise ValueError('logind does not admit the bounded sleep action')
        armed = observation(pm, reader, deep)
        armed['remaining_seconds'] = alarm - int(reader.read('/sys/class/rtc/rtc0/since_epoch'))
        if (armed['alarm'] != str(alarm) or not current['seconds'] - 10 <= armed['remaining_seconds'] <= current['seconds'] or
                pm.selected(reader.read(pm.PM_TEST)) != current['debug']):
            raise ValueError('RTC protection or owned PM stage changed before request')
        core.save(current['directory'] / 'armed.json', armed)
        (current['directory'] / 'logind-request-attempt').touch(exist_ok=False)
        backend.command(['busctl', '--timeout=100s', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                         'org.freedesktop.login1.Manager', 'Suspend', 'b', 'false'], timeout=110)
        deadline = time.monotonic() + 45
        while True:
            active = backend.property_value('systemd-suspend.service', 'ActiveState')
            preparing = backend.command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                                         'org.freedesktop.login1.Manager', 'PreparingForSleep'])
            if (reader.read(pm.PARAMETERS / 'svc_pm_attempts') != before['parameters']['svc_pm_attempts'] and
                    active in ('inactive', 'failed') and preparing == 'b false'):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError('original sleep action is not terminal; no duplicate request')
            time.sleep(0.25)
        returned = observation(pm, reader, deep)
        core.save(current['directory'] / 'returned.json', returned)
        if backend.property_value('systemd-suspend.service', 'Result') != 'success':
            raise ValueError('systemd suspend returned a failure')
        cleanup(factory, device, pm, reader, backend, current)
        deadline = time.monotonic() + 75
        while True:
            try:
                after = reader.snapshot()
                break
            except (ValueError, OSError, subprocess.SubprocessError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        core.save(current['directory'] / 'after.json', after)
        mm_journal = backend.command(['journalctl', '-b', '_PID=' + pid, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
        sleep_journal = backend.command(['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor,
                                         '--no-pager', '-o', 'json'])
        (current['directory'] / 'native-MM.log').write_text(mm_journal + '\n')
        (current['directory'] / 'systemd-sleep.jsonl').write_text(sleep_journal + '\n')
        result.update(verify(pm, backend, journal_helper, before, after, current, mm_journal, sleep_journal, returned, armed))
        result.update(state='cold-source-standard-logind-' + stage + '-verified',
                      modem_before=before['modem']['dbus-path'], modem_after=after['modem']['dbus-path'])
    except BaseException as error:
        failure = error
        result.update(state='failed-no-retry', error=str(error))
    finally:
        try:
            cleanup(factory, device, pm, reader, backend, current)
            backend.command(['systemctl', 'stop', current['timer'] + '.timer'])
        except BaseException as error:
            failure = failure or error
            result.update(state='failed-cleanup-no-retry', cleanup_error=str(error))
        for name, arguments in (('kernel.log', ['dmesg']), ('native-final.log', ['journalctl', '-b', '_PID=' + pid,
                                 '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])):
            try:
                (current['directory'] / name).write_text(backend.command(arguments) + '\n')
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-evidence-no-retry', evidence_error=str(error))
        try:
            core.save(current['directory'] / 'final-parameters.json', reader.parameters())
        except BaseException as error:
            failure = failure or error
            result.update(state='failed-evidence-no-retry', parameters_error=str(error))
        core.save(current['directory'] / 'result.json', result)
    if failure is not None:
        raise failure
    return after


def run(factory, core, device, pm, initial_reader, reader, backend, journal_helper, deep, execute=False):
    with device.lock():
        initial_reader.snapshot()
        previous = reader.snapshot()
        quiescent(pm, reader, backend)
        if EVIDENCE.exists():
            raise FileExistsError('this cold-logind campaign was already attempted; no replay')
        if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
            raise ValueError('insufficient persistent evidence headroom')
        if not execute:
            return {'state': 'actual-cold-source-logind-preflight-passed', 'sleep_requested': False, 'plan': PLAN}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', previous)
        result = {'state': 'attempted-once-stop-on-first-failure', 'boot_id': BOOT_ID,
                  'manifest_sha256': factory.MANIFEST_HASH, 'completed': [], 'data_enabled': False,
                  'MD_reset': False, 'MM_restart': False, 'real_sleep_windows': []}
        try:
            predecessor = digest(FACTORY.parent / 'new-boot-accepted.json')
            for stage in PLAN:
                previous = cycle(factory, core, device, pm, reader, backend, journal_helper, deep,
                                 previous, stage, predecessor)
                result['completed'].append(stage)
                predecessor = digest(context(stage)['directory'] / 'result.json')
                if stage.startswith('rtc-'):
                    result['real_sleep_windows'].append(stage)
            core.save(EVIDENCE / 'after.json', previous)
            result.update(state='actual-cold-managed-source-logind-debug-and-two-RTC-windows-verified',
                          final_PM_success=previous['stats']['success'])
            return result
        except BaseException as error:
            result.update(state='failed-stop-no-retry-no-later-stage', error=str(error))
            raise
        finally:
            core.save(EVIDENCE / 'result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--cleanup-stage', choices=PLAN)
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.cleanup_stage)):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual source-managed cold boot')
    components = dependencies()
    if arguments.cleanup_stage:
        factory, core, device, pm, initial_reader, reader, backend, journal_helper, deep = components
        cleanup(factory, device, pm, reader, backend, context(arguments.cleanup_stage))
        return
    print(json.dumps(run(*components, execute=arguments.execute), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    def interrupted(signum, frame):
        raise InterruptedError('cold-logind controller interrupted: ' + str(signum))
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    main()
