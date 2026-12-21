#!/usr/bin/env python3
"""One RTC-protected logind devices-debug cycle, preserving persistent sleep masks and hardware owners."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('logind-devices-v12-' + BOOT_ID)
FACTORY = BASE / 'observe-tools-v12/pecm30-ereg-lease-recovered-live.py'
FACTORY_HASH = '4da47b44683280bd928bf006cc90cbc0e414dab1f8ba9b57e63280c47b895cb0'
RUNTIME = Path('/run/pecm30-logind-devices-v12')
CONTROL = Path('/run/systemd/system.control')
TARGETS = ('sleep.target', 'suspend.target')
TIMER = 'pecm30-logind-devices-cleanup-v12-5521'
OWNER_PID = '68345'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('frozen logind dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def command(arguments, timeout=30):
    return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def property_value(unit, name):
    return command(['systemctl', 'show', unit, '-p', name, '--value'])


def protected_directory(path):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or not stat.S_ISDIR(metadata.st_mode) or metadata.st_mode & 0o022:
            raise ValueError('untrusted logind evidence/runtime directory')


def mask_identity(path):
    metadata = path.lstat()
    if metadata.st_uid or not stat.S_ISLNK(metadata.st_mode) or os.readlink(path) != '/dev/null':
        raise ValueError('persistent sleep mask is not the original protected symlink')
    return {'device': metadata.st_dev, 'inode': metadata.st_ino, 'target': os.readlink(path)}


def prepare_targets(core, runtime=RUNTIME, control=CONTROL, persistent=Path('/etc/systemd/system'),
                    vendor=Path('/usr/lib/systemd/system')):
    runtime.mkdir(mode=0o700)
    control.mkdir(mode=0o755, exist_ok=True)
    protected_directory(runtime)
    protected_directory(control)
    if runtime.stat().st_dev != control.stat().st_dev:
        raise ValueError('temporary targets must share the private runtime filesystem')
    ownership = {'boot_id': BOOT_ID, 'targets': {}}
    for name in TARGETS:
        target = control / name
        if target.exists() or target.is_symlink():
            raise ValueError('a higher-priority runtime target already exists')
        mask = mask_identity(persistent / name)
        original = vendor / name
        metadata = original.lstat()
        if metadata.st_uid or not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o022:
            raise ValueError('vendor sleep target is untrusted')
        data = original.read_bytes()
        saved = runtime / name
        descriptor = os.open(saved, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        ownership['targets'][name] = {'sha256': digest(saved), 'inode': saved.stat().st_ino, 'mask': mask}
    core.save(runtime / 'target-ownership.json', ownership)
    return ownership


def expose_targets(ownership, runtime=RUNTIME, control=CONTROL, persistent=Path('/etc/systemd/system')):
    for name, record in ownership['targets'].items():
        saved = runtime / name
        if digest(saved) != record['sha256'] or saved.stat().st_ino != record['inode']:
            raise ValueError('private temporary target changed before publication')
        if mask_identity(persistent / name) != record['mask']:
            raise ValueError('persistent sleep mask changed before the bounded test')
        os.link(saved, control / name, follow_symlinks=False)


def remove_targets(ownership, runtime=RUNTIME, control=CONTROL, persistent=Path('/etc/systemd/system')):
    errors = []
    for name, record in ownership['targets'].items():
        try:
            target = control / name
            if target.exists() or target.is_symlink():
                metadata = target.lstat()
                if (metadata.st_uid or not stat.S_ISREG(metadata.st_mode) or
                        metadata.st_ino != record['inode'] or metadata.st_dev != (runtime / name).stat().st_dev or
                        digest(target) != record['sha256']):
                    raise ValueError('runtime target now belongs to another owner; not removed')
                target.unlink()
            if mask_identity(persistent / name) != record['mask']:
                raise ValueError('original persistent sleep mask changed')
        except (OSError, ValueError) as error:
            errors.append(str(error))
    if errors:
        raise ValueError('; '.join(errors))


def cleanup():
    factory = load('logind_cleanup_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    if device.radio.identity() != BOOT_ID:
        raise ValueError('cleanup boot/serial mismatch')
    ownership = json.loads((RUNTIME / 'target-ownership.json').read_text())
    if ownership['boot_id'] != BOOT_ID or set(ownership['targets']) != set(TARGETS):
        raise ValueError('temporary target ownership changed')
    remove_targets(ownership)
    command(['systemctl', 'daemon-reload'])
    for name in TARGETS:
        if property_value(name, 'LoadState') != 'masked':
            raise ValueError('persistent sleep mask was not exposed again')
    if (property_value('systemd-suspend.service', 'ActiveState') not in ('inactive', 'failed') or
            command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                     'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false'):
        raise ValueError('sleep transition is still live; preserve devices debug stage and RTC guard')
    if (EVIDENCE / 'PM-ownership.json').is_file():
        selected = pm.selected(reader.read(pm.PM_TEST))
        if selected == 'devices':
            reader.write(pm.PM_TEST, 'none')
        elif selected != 'none':
            raise ValueError('PM debug stage belongs to another owner')
    if (EVIDENCE / 'alarm-ownership.json').is_file():
        alarm_owner = json.loads((EVIDENCE / 'alarm-ownership.json').read_text())
        alarm = reader.read(pm.ALARM)
        if alarm == str(alarm_owner['epoch']):
            reader.write(pm.ALARM, '0')
        elif alarm not in ('', '0'):
            raise ValueError('RTC alarm belongs to another owner; not cleared')
    if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
        raise ValueError('PM/RTC cleanup not complete')
    (EVIDENCE / 'cleanup-verified').touch(exist_ok=True)


def native_resume(journal):
    sleeping = journal.find('system is about to suspend')
    ready = journal.find('ready to sleep; dropping inhibitor', sleeping)
    resuming = journal.find('system is resuming', ready)
    readback = journal.find('native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged', resuming)
    if min(sleeping, ready, resuming, readback) < 0 or 'native EREG policy operation failed:' in journal:
        raise ValueError('new native sleep/resume/actual EREG5 sequence missing or failed')
    return {'native_EREG_post_resume_readback': 5, 'sleep_notification_seen': True, 'resume_notification_seen': True}


def modem_snapshot(device):
    listing = json.loads(device.command(['mmcli', '-L', '-J']))['modem-list']
    matches = []
    for path in listing:
        if not path.startswith('/org/freedesktop/ModemManager1/Modem/') or not path.rpartition('/')[2].isdecimal():
            raise ValueError('unexpected modem object path')
        modem = json.loads(device.command(['mmcli', '-m', path, '-J']))['modem']
        generic = modem['generic']
        if generic['physdev'] == '/sys/devices/platform/pecm30-modem' and generic['plugin'] == 'PECM30':
            matches.append(modem)
    if len(matches) != 1:
        raise ValueError('one native PECM30 modem object is required after full resume')
    modem = matches[0]
    generic, network = modem['generic'], modem['3gpp']
    if (generic['state'] != 'registered' or generic['bearers'] or
            generic['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
            not set(generic['access-technologies']) & {'lte', '5gnr'} or
            network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
        raise ValueError('new modem is not registered home/attached without data')
    return modem


def capture(core, device, pm, reader, before):
    reader.guard()
    parameters = reader.parameters()
    if any(parameters[name] != expected for name, expected in pm.EXPECTED.items()):
        raise ValueError('transport/PM cleanup fault after logind resume')
    owners = {}
    for unit in before['invariants']['owners']:
        owners[unit] = dict(line.split('=', 1) for line in command(
            ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
    core.validate_owner(device.owner(), 'online2')
    return {'parameters': parameters, 'modem': modem_snapshot(device),
            'stats': {path.name: reader.read(path) for path in Path('/sys/power/suspend_stats').iterdir()},
            'invariants': {'owners': owners, 'records': device.records(),
                           'persistent_owner': {'instance': before['invariants']['persistent_owner']['instance'], **device.owner()}}}


def preflight(core, device, pm, reader):
    before = reader.snapshot()
    if (before['invariants']['owners']['ModemManager']['MainPID'] != OWNER_PID or
            before['parameters']['svc_pm_attempts'] != '10' or before['stats']['success'] != '10' or
            before['modem']['dbus-path'] != '/org/freedesktop/ModemManager1/Modem/0'):
        raise ValueError('recorded post-crash pre-sleep predecessor changed')
    if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another PM/RTC owner exists')
    if reader.read('/sys/power/mem_sleep') != 's2idle [deep]' or reader.read('/sys/devices/system/cpu/online') != '0-7':
        raise ValueError('current kernel memory mode or CPUs changed')
    if property_value('systemd-suspend.service', 'ActiveState') != 'inactive':
        raise ValueError('a system suspend action is already live')
    if command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                'org.freedesktop.login1.Manager', 'PreparingForSleep']) != 'b false':
        raise ValueError('logind already owns a sleep transition')
    paths = command(['systemd-analyze', 'unit-paths']).splitlines()
    if paths.index(str(CONTROL)) >= paths.index('/etc/systemd/system'):
        raise ValueError('runtime test targets cannot shadow the persistent masks')
    for name in TARGETS:
        mask_identity(Path('/etc/systemd/system') / name)
        if property_value(name, 'LoadState') != 'masked' or (CONTROL / name).exists() or (CONTROL / name).is_symlink():
            raise ValueError('another runtime target override exists')
    if EVIDENCE.exists() or RUNTIME.exists():
        raise FileExistsError('this logind debug cycle was already prepared; do not replay')
    return before


def run(execute=False):
    factory = load('logind_radio_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    with device.lock():
        before = preflight(core, device, pm, reader)
        if not execute:
            return {'state': 'one-logind-devices-debug-preflight-passed', 'sleep_requested': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        ownership = prepare_targets(core)
        result = {'state': 'attempted-once-no-retry', 'boot_id': BOOT_ID, 'real_sleep': False,
                  'data_enabled': False, 'MD_reset': False, 'MM_restart': False, 'persistent_masks_removed': False}
        failure = None
        cursor = json.loads(command(['journalctl', '-b', '_PID=' + OWNER_PID, '-n', '1', '-o', 'json']))['__CURSOR']
        core.save(EVIDENCE / 'journal-cursor.json', {'cursor': cursor})
        try:
            command(['systemd-run', '--unit=' + TIMER, '--on-active=120s', '--timer-property=AccuracySec=1s',
                     '/usr/bin/python3', str(Path(__file__).resolve()), '--cleanup', '--expect-boot-id', BOOT_ID])
            core.save(EVIDENCE / 'PM-ownership.json', {'original': 'none', 'stage': 'devices'})
            reader.write(pm.PM_TEST, 'devices')
            if pm.selected(reader.read(pm.PM_TEST)) != 'devices':
                raise ValueError('devices debug selection not read back')
            alarm = int(reader.read('/sys/class/rtc/rtc0/since_epoch')) + 90
            core.save(EVIDENCE / 'alarm-ownership.json', {'epoch': alarm, 'previous': ''})
            reader.write(pm.ALARM, alarm)
            if reader.read(pm.ALARM) != str(alarm):
                raise ValueError('RTC fallback not read back')
            expose_targets(ownership)
            command(['systemctl', 'daemon-reload'])
            for name in TARGETS:
                if property_value(name, 'FragmentPath') != str(CONTROL / name) or property_value(name, 'LoadState') != 'loaded':
                    raise ValueError('bounded runtime target was not loaded')
            if command(['busctl', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                        'org.freedesktop.login1.Manager', 'CanSuspend']) != 's "yes"':
                raise ValueError('logind does not admit the bounded suspend request')
            os.sync()
            if reader.read(pm.ALARM) != str(alarm) or alarm - int(reader.read('/sys/class/rtc/rtc0/since_epoch')) < 40:
                raise ValueError('RTC does not cover the guarded logind debug cycle')
            (EVIDENCE / 'logind-request-attempt').touch(exist_ok=False)
            core.save(EVIDENCE / 'clock-before.json', {'monotonic_ns': time.monotonic_ns(),
                       'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)})
            command(['busctl', '--timeout=100s', 'call', 'org.freedesktop.login1', '/org/freedesktop/login1',
                     'org.freedesktop.login1.Manager', 'Suspend', 'b', 'false'], timeout=110)
            deadline = time.monotonic() + 45
            while True:
                count = reader.read(core.PARAMETERS / 'svc_pm_attempts')
                active = property_value('systemd-suspend.service', 'ActiveState')
                preparing = command(['busctl', 'get-property', 'org.freedesktop.login1', '/org/freedesktop/login1',
                                     'org.freedesktop.login1.Manager', 'PreparingForSleep'])
                if count != '10' and active in ('inactive', 'failed') and preparing == 'b false':
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('original logind action did not become terminal; no second request')
                time.sleep(0.25)
            core.save(EVIDENCE / 'clock-after.json', {'monotonic_ns': time.monotonic_ns(),
                       'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)})
            if property_value('systemd-suspend.service', 'Result') != 'success':
                raise ValueError('systemd-suspend action did not complete successfully')
            journal_helper = load('logind_sleep_invocation_journal', Path(__file__).with_name('pecm30-logind-radio-journal.py'),
                                  'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee')
            sleep_journal = command(['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor,
                                     '--no-pager', '-o', 'json'])
            (EVIDENCE / 'systemd-sleep.jsonl').write_text(sleep_journal + '\n')
            invocation = journal_helper.invocation_from_journal(sleep_journal)
            result['systemd_sleep_invocation'] = invocation
            cleanup()
            deadline = time.monotonic() + 65
            while True:
                try:
                    after = capture(core, device, pm, reader, before)
                    pm.verify(before, after, 'devices')
                    journal = command(['journalctl', '-b', '_PID=' + OWNER_PID, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
                    result.update(native_resume(journal))
                    break
                except (ValueError, OSError, subprocess.SubprocessError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(1)
            if after['modem']['dbus-path'] == before['modem']['dbus-path']:
                raise ValueError('default full remove/rescan did not create a new modem object')
            if int(after['parameters']['at_tty_tx_sent_bytes']) <= int(before['parameters']['at_tty_tx_sent_bytes']):
                raise ValueError('no new native AT TX after the logind cycle')
            core.save(EVIDENCE / 'after.json', after)
            (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
            result.update(state='logind-devices-debug-full-MM-recreate-and-post-resume-EREG5-verified',
                          modem_before=before['modem']['dbus-path'], modem_after=after['modem']['dbus-path'])
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            try:
                cleanup()
                command(['systemctl', 'stop', TIMER + '.timer'])
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-cleanup-no-retry', cleanup_error=str(error))
            for name, arguments in (('kernel.log', ['dmesg']), ('MM.log', ['journalctl', '-b', '_PID=' + OWNER_PID, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat']),
                                    ('systemd-suspend.log', ['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])):
                try:
                    (EVIDENCE / name).write_text(command(arguments) + '\n')
                except BaseException as error:
                    result[name + '_error'] = str(error)
            core.save(EVIDENCE / 'result.json', result)
        if failure is not None:
            raise failure
        return result


def main():
    def interrupted(signum, frame):
        raise InterruptedError('logind devices controller interrupted: ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--cleanup', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.cleanup)):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the current V12 boot')
    if arguments.cleanup:
        cleanup()
    else:
        print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
