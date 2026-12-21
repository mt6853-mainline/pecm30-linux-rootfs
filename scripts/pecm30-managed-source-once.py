#!/usr/bin/env python3
"""One ordered source-managed MD generation, with a separately recorded source-disabled fallback."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
INITIAL_GENERATION = 2
BASE = Path('/var/lib/pecm30-creg-state-20261210/managed-source-v1')
EVIDENCE = BASE / ('attempt-' + BOOT_ID)
SOURCE = BASE.parent / 'source-request-v1/pecm30-source-clock-once.py'
SOURCE_HASH = '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e'
FACTORY = BASE.parent / 'source-success-tools-v1/pecm30-source-clock-state.py'
FACTORY_HASH = '40a844d3cbf121331837f6fe7848375f5af4dcb469fcb32f3fd6f6a19941c172'
PREDECESSOR_RECORDS = {}
RADIO = Path('/var/lib/pecm30-radio-startup')
OWNER = Path('/sys/module/pecm30_md_resource_owner')
MD = Path('/sys/module/pecm30_md_loader/parameters')
RUNTIME = Path('/run/pecm30-gsm-mux')
TIMER = 'pecm30-managed-source-audit-v1-5521'
PROFILES = ('managed', 'fallback')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('frozen managed-source dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def save(path, value):
    with path.open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def source_balance(owner, registers, allow_owned_fault=False):
    source_on, source_off, users = (int(owner[name]) for name in ('source_requests_on', 'source_requests_off', 'source_users'))
    if source_on < source_off or users not in (0, 1) or owner['release_attempted'] != 'N':
        raise ValueError('source counters, users or release ownership are uncertain')
    pending = owner['source_pending'] == 'Y'
    if not pending:
        if source_on != source_off or users or registers['0x10006430'] & 1:
            raise ValueError('unowned or unbalanced source request; not taken over')
        return
    if (not allow_owned_fault or owner['stage'] != '7' or owner['source_error'] != '-110' or
            owner['source_awake'] != 'Y' or source_on == 0 or source_on - source_off not in (0, 1) or
            users != int(source_on == source_off)):
        raise ValueError('pending source request is not the known managed-generation timeout')


def verify_idle(owner, source, registers):
    source.verify_MD_off(registers)
    source.verify_SCP_reset(registers)
    source.verify_source_idle(registers)
    expected = {'available': 'Y', 'stage': '0', 'clock_enables': '0', 'rail_enables': '0',
                'source_touched': '0', 'client_ready': 'N', 'pinned': 'N', 'refcnt': '0',
                'source_awake': 'N', 'source_pending': 'N', 'source_users': '0',
                'release_attempted': 'N', 'last_error': '0'}
    if (any(owner[name] != value for name, value in expected.items()) or
            owner['generation'] != owner['released_generation'] or
            int(owner['generation']) not in (INITIAL_GENERATION, INITIAL_GENERATION + 1)):
        raise ValueError('complete previous-generation release was not established')


def verify_online_owner(owner, context):
    previous = context['released_owner']
    expected = {**previous, 'generation': str(context['generation']), 'stage': '6', 'clock_enables': '4095',
                'rail_enables': '3', 'source_touched': '7', 'client_ready': 'Y', 'pinned': 'Y',
                'refcnt': '2', 'source_awake': 'N', 'source_pending': 'N', 'source_users': '0', 'source_error': '0'}
    if context['source_enabled']:
        expected['source_requests_on'] = owner['source_requests_on']
        expected['source_requests_off'] = owner['source_requests_off']
        if int(owner['source_requests_on']) <= 0 or owner['source_requests_on'] != owner['source_requests_off']:
            raise ValueError('actual managed transport requests are absent or unbalanced')
    else:
        expected.update(source_requests_on='0', source_requests_off='0')
    if owner != expected:
        raise ValueError('new online generation changed retained resources or fault history')


def verify_starting_owner(owner, context):
    if not context['source_enabled']:
        return verify_online_owner(owner, context)
    expected = {**context['released_owner'], 'generation': str(context['generation']), 'stage': '6',
                'clock_enables': '4095', 'rail_enables': '3', 'source_touched': '7', 'client_ready': 'Y',
                'pinned': 'Y', 'refcnt': '2', 'source_error': '0'}
    changing = {'source_requests_on', 'source_requests_off', 'source_users', 'source_pending', 'source_awake'}
    if (any(owner[name] != value for name, value in expected.items() if name not in changing) or
            int(owner['source_requests_on']) <= 0 or int(owner['source_requests_off']) <= 0 or
            owner['source_pending'] not in ('Y', 'N') or owner['source_awake'] not in ('Y', 'N') or
            int(owner['source_users']) not in (0, 1)):
        raise ValueError('managed startup resources, completed source traffic or fault state are invalid')


def hardware():
    source = load('managed_source_frozen_contract', SOURCE, SOURCE_HASH)
    original = source.hardware()
    backend = source.load('managed_source_native_modem', BASE.parent / 'logind-tools-v16/pecm30-logind-radio-test.py',
                          'b07c1f382babc239780e975de125bf2f8ca67d3b45e10571adef02a40f7e72ab')

    class ManagedHardware(type(original)):
        def assets(self):
            self.radio.protected(BASE / 'pins.json')
            pins = json.loads((BASE / 'pins.json').read_text())
            if set(pins) != {'pecm30-managed-source-once.py', 'managed-runtime', 'fallback-runtime', 'pecm30-scp-stop.ko'}:
                raise ValueError('managed-source candidate inventory changed')
            for name, expected in pins.items():
                self.radio.protected(BASE / name)
                if digest(BASE / name) != expected:
                    raise ValueError('managed-source candidate changed')
            if (digest(Path(__file__).resolve()) != pins['pecm30-managed-source-once.py'] or
                    pins['pecm30-scp-stop.ko'] != source.ASSETS['pecm30-scp-stop.ko']):
                raise ValueError('unreviewed managed-source controller or cold-stop helper')
            if self.command(['modinfo', '-F', 'vermagic', str(BASE / 'pecm30-scp-stop.ko')]).split()[0] != os.uname().release:
                raise ValueError('managed-source stop helper kernel mismatch')

        def stable_owner(self):
            deadline = time.monotonic() + 5
            while True:
                before, after = self.owner(), self.owner()
                if before == after and after['source_pending'] == 'N' and after['source_users'] == '0':
                    return after
                if after['source_error'] != '0' or time.monotonic() >= deadline:
                    raise ValueError('balanced source-idle owner snapshot is unavailable')
                time.sleep(0.01)

        def policy(self):
            if self.radio.identity() != BOOT_ID:
                raise ValueError('managed-source target or boot changed')
            self.radio.verify_bundle()
            self.radio.data_guard()
            routes = json.loads(self.command(['ip', '-j', 'route', 'show', 'default']))
            if not routes or any(route.get('dev') != 'wlan0' for route in routes):
                raise ValueError('WLAN must remain the only default route')
            if ('[none]' not in self.read('/sys/power/pm_test') or self.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
                    self.read('/sys/devices/system/cpu/online') != '0-7'):
                raise ValueError('another PM/RTC/CPU owner changed policy')
            for unit in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
                if self.command(['systemctl', 'show', unit, '-p', 'LoadState', '--value']) != 'masked':
                    raise ValueError('automatic sleep policy changed')

        def stop_control(self, phase):
            pid = self.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
            if pid != '0':
                self.command(['systemctl', 'stop', 'ModemManager'], timeout=40)
                journal = self.command(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
                (EVIDENCE / (phase + '-MM-stop.log')).write_text(journal + '\n')
                requested = journal.rfind('native EREG lease requested original mode 0 target 5')
                if requested >= 0 and journal.rfind('native EREG original mode 0 restored on network DLCI3') <= requested:
                    raise ValueError('native EREG0 restoration unproved; do not discard a live or orphan lease')
            if Path('/run/pecm30-ereg/lease').exists():
                raise ValueError('durable EREG lease remains; do not reset or silently discard it')
            self.command(['systemctl', 'stop', 'pecm30-gsm-mux'], timeout=40)
            self.quiescent()

        def start_runtime(self, profile, phase):
            directory = EVIDENCE / phase
            directory.mkdir(mode=0o700)
            arguments = ['sh', str(BASE / (profile + '-runtime')), str(RADIO / 'assets/pecm30-md-loader.ko'),
                         str(directory / 'runtime'), '--cold-scp', str(RADIO / 'assets/pecm30-scp-probe.ko'),
                         str(RADIO / 'assets'), '--ap-owned-imu', '--scp-logger', '--scp-sensor-events']
            with (directory / 'runtime.log').open('x') as output:
                self.startup.run_runtime(arguments, output)

        def retire_native_marker(self, phase):
            marker = RUNTIME / 'cold-recovery-required'
            self.radio.protected(marker)
            if digest(marker) != '24a0752e9410b43e57fda840784a9d7dcebacd15ecbc9a8534e3589223f4ff21':
                raise ValueError('native cold marker does not match the stopped transport')
            retired = RUNTIME / ('retired-' + BASE.name + '-' + phase + '-' + BOOT_ID)
            if retired.exists():
                raise ValueError('native marker retirement was already consumed')
            os.rename(marker, retired)

        def online(self, context, original):
            self.policy()
            owner = self.stable_owner()
            verify_online_owner(owner, context)
            source_balance(owner, self.registers())
            if self.read(MD / 'md_src_lock_en') != str(int(context['source_enabled'])):
                raise ValueError('actual transport source policy differs from the explicit profile')
            fields = ('md_src_error', 'md_src_held', 'md_exceptions', 'svc_irq_fault', 'svc_pm_fault',
                      'at_tty_tx_fault', 'at_tty_tx_cancelled_bytes', 'svc_pm_attempts', 'svc_pm_resumes', 'svc_pm_noirq_count')
            if any(self.read(MD / name) != '0' for name in fields):
                raise ValueError('managed generation has a transport/source fault or unexpected PM epoch')
            if self.read(MD / 'ccism_hs2_seen') != 'Y' or self.read(MD / 'ccism_scp_supported') != 'N':
                raise ValueError('actual HS2 or stock unnegotiated CCISM profile changed')
            stats = {path.name: self.read(path) for path in Path('/sys/power/suspend_stats').iterdir()}
            if stats != original['stats'] or self.records() != original['invariants']['records']:
                raise ValueError('kernel PM history or original startup records changed')
            modem = backend.modem_snapshot(self)
            signal_value = modem['generic']['signal-quality']
            if signal_value['recent'] != 'yes' or int(signal_value['value']) <= 0:
                raise ValueError('new generation fresh positive signal is unproved')
            owners = {unit: dict(line.split('=', 1) for line in self.command(
                ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
                for unit in ('ModemManager', 'pecm30-gsm-mux')}
            if any(fields['ActiveState'] != 'active' or fields['MainPID'] == '0' for fields in owners.values()):
                raise ValueError('new native service owner is not live')
            return {'owner': owner, 'source': self.status(), 'modem': modem, 'owners': owners,
                    'stats': stats, 'records': self.records(), 'native_progress': self.progress(),
                    'MD_source_lock_enabled': self.read(MD / 'md_src_lock_en')}

    return source, ManagedHardware()


def stop_release(source, device, step, phase, allow_fault=False):
    device.policy()
    owner = device.owner()
    generation = int(owner['generation'])
    if generation not in (INITIAL_GENERATION, INITIAL_GENERATION + 1) or owner['available'] != 'Y' or owner['release_attempted'] != 'N':
        raise ValueError('unsupported generation or uncertain resource release')
    step(phase + '-mask-MM', lambda: device.command(['systemctl', 'mask', '--runtime', 'ModemManager']))
    step(phase + '-stop-control-with-native-restore', lambda: device.stop_control(phase))
    for name in ('pecm30_scp_sensor_event', 'pecm30_scp_logger', 'n_gsm'):
        if device.exists(Path('/sys/module') / name):
            step(phase + '-drain-' + name, lambda name=name: device.command(['rmmod', name]))
            device.absent(name)
    if device.exists(Path('/sys/module/pecm30_md_loader')):
        if device.read('/sys/module/pecm30_md_loader/refcnt') != '0':
            raise ValueError('MD still has dependent clients')
        step(phase + '-detach-MD', lambda: device.command(['rmmod', 'pecm30_md_loader']))
    device.absent('pecm30_md_loader', 'pecm30_md_source_probe', 'pecm30_dpmaif', 'pecm30_scp_probe')
    detached = device.owner()
    if detached['generation'] != str(generation) or detached['client_ready'] != 'N':
        raise ValueError('detached MD generation changed')
    source_balance(detached, device.registers(), allow_fault)
    if detached['stage'] != '0':
        if detached['refcnt'] != '1' or detached['pinned'] != 'Y':
            raise ValueError('resource owner has an unexpected remaining client')
        step(phase + '-power-off-MD', lambda: device.command(
            ['insmod', str(RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
        source.verify_MD_off(device.registers())
        step(phase + '-drop-power-off-client', lambda: device.command(['rmmod', 'pecm30_md_loader']))
    source.verify_MD_off(device.registers())
    reset = device.registers()
    if any(reset[hex(base + offset)] & 1 for base in (0x10730000, 0x10740000) for offset in (0, 4)):
        step(phase + '-assert-dual-SCP-reset', lambda: device.command(['insmod', str(BASE / 'pecm30-scp-stop.ko'), 'prepare=1']))
        if any(device.read(Path('/sys/module/pecm30_scp_stop/parameters') / name) != 'Y' for name in ('stopped', 'cold_checked')):
            raise ValueError('cold-stop helper did not prove both SCP cores reset')
    source.verify_SCP_reset(device.registers())
    for name in ('scp_pwr2', 'pecm30_scp_stop'):
        if device.exists(Path('/sys/module') / name):
            step(phase + '-drop-' + name, lambda name=name: device.command(['rmmod', name]))
    device.absent('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_stop', 'n_gsm', 'pecm30_scp_logger', 'pecm30_scp_sensor_event')
    source.verify_MD_off(device.registers())
    source.verify_SCP_reset(device.registers())
    owner, registers = device.owner(), device.registers()
    source_balance(owner, registers, allow_fault)
    if owner['source_pending'] == 'Y' and owner['source_requests_on'] == owner['source_requests_off'] and registers['0x10006430'] & 1:
        raise ValueError('put was already attempted; retain cold resources without another off or release')
    save(EVIDENCE / (phase + '-cold-before-release.json'), device.snapshot())
    if owner['stage'] != '0':
        step(phase + '-release-owner-generation-' + str(generation),
             lambda: device.write(OWNER / 'parameters/release_generation', generation))
    verify_idle(device.owner(), source, device.registers())
    if device.owner()['fault_events'] != owner['fault_events']:
        raise ValueError('resource release changed or sanitized real fault history')
    save(EVIDENCE / (phase + '-released.json'), device.snapshot())


def start_profile(source, device, step, profile, original):
    owner = device.owner()
    verify_idle(owner, source, device.registers())
    generation = int(owner['generation']) + 1
    if (profile == 'managed' and generation != INITIAL_GENERATION + 1) or (
            profile == 'fallback' and generation not in (INITIAL_GENERATION + 1, INITIAL_GENERATION + 2)):
        raise ValueError('unreviewed generation or repeated fallback')
    context = {'boot_id': BOOT_ID, 'profile': profile, 'generation': generation,
               'source_enabled': profile == 'managed', 'released_owner': owner}
    save(EVIDENCE / (profile + '-start.json'), context)
    step(profile + '-start-new-generation', lambda: device.start_runtime(profile, profile + '-start'))
    verify_starting_owner(device.owner(), context)
    if device.read(MD / 'resource_generation') != str(generation) or device.read(MD / 'ccism_hs2_seen') != 'Y':
        raise ValueError('actual new-generation HS2 is unproved')
    step(profile + '-retire-marker-after-HS2', lambda: device.retire_native_marker(profile))
    step(profile + '-load-native-mux', lambda: device.command(['insmod', str(RADIO / 'n_gsm.ko')]))
    step(profile + '-unmask-owned-MM', lambda: device.command(['systemctl', 'unmask', '--runtime', 'ModemManager']))
    step(profile + '-start-native-mux', lambda: device.command(['systemctl', 'start', 'pecm30-gsm-mux'], timeout=40))
    step(profile + '-start-MM', lambda: device.command(['systemctl', 'start', 'ModemManager'], timeout=40))
    deadline = time.monotonic() + 150
    while True:
        try:
            after = device.online(context, original)
            save(EVIDENCE / (profile + '-online.json'), after)
            return after
        except (OSError, ValueError, subprocess.SubprocessError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)


def startup_guard(device, source, profile, live=False):
    device.assets()
    path = EVIDENCE / (profile + '-start.json')
    device.radio.protected(path)
    context = json.loads(path.read_text())
    if (context['boot_id'] != BOOT_ID or context['profile'] != profile or context['source_enabled'] != (profile == 'managed') or
            context['generation'] != int(context['released_owner']['generation']) + 1 or
            context['generation'] not in ((INITIAL_GENERATION + 1,) if profile == 'managed' else
                                        (INITIAL_GENERATION + 1, INITIAL_GENERATION + 2))):
        raise ValueError('explicit startup context changed')
    if live:
        verify_starting_owner(device.owner(), context)
        if device.read(MD / 'resource_generation') != str(context['generation']) or device.read(MD / 'md_src_lock_en') != str(int(context['source_enabled'])):
            raise ValueError('actual new generation or source policy differs')
        if any(device.read(MD / name) != '0' for name in ('md_src_error', 'md_exceptions', 'svc_irq_fault')):
            raise ValueError('actual managed startup transport has a fault')
    else:
        verify_idle(device.owner(), source, device.registers())
        if device.owner() != context['released_owner']:
            raise ValueError('released owner changed before the new runtime')
        device.quiescent()


def preflight(source, device):
    device.assets()
    factory = load('managed_source_actual_predecessor', FACTORY, FACTORY_HASH)
    core, previous, pm, reader = factory.hardware()
    before = reader.snapshot()
    if device.owner() != previous.owner() or EVIDENCE.exists():
        raise ValueError('source-success predecessor changed or new generation was already attempted')
    if int(device.owner()['generation']) != INITIAL_GENERATION:
        raise ValueError('actual predecessor generation differs from the sealed campaign')
    for name, expected in PREDECESSOR_RECORDS.items():
        path = Path(name)
        device.radio.protected(path)
        if digest(path) != expected:
            raise ValueError('sealed actual predecessor LTE evidence changed')
    if INITIAL_GENERATION == 4:
        before = {**before, 'invariants': {'records': before['records'], 'owners': before['owners'],
                                         'persistent_owner': before['owner']}}
    device.policy()
    device.startup.validate_reserved_memory()
    device.startup.BROM.verify_tee()
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        mount = Path('/mnt') / partition
        fields = device.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(mount)]).split()
        if len(fields) != 2 or mount.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV mount identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    device.absent('pecm30_md_source_probe', 'pecm30_scp_probe', 'pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_fastboot_handoff')
    if Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('another MM runtime mask owner exists')
    return before


def run(execute=False, audit_only=False):
    source, device = hardware()
    with device.lock():
        if audit_only:
            device.assets()
            if (EVIDENCE / 'result.json').exists():
                return {'state': 'managed-source-already-terminal-no-replay'}
            if any(EVIDENCE.glob('*-attempt.json')):
                save(EVIDENCE / 'watchdog-uncertain-state.json', {'hardware_mutated': False,
                     'state': 'ordered-action-completion-uncertain-no-replay', 'observed': device.snapshot()})
                raise ValueError('main mutation has uncertain completion; do not replay an ordered action')
            raise ValueError('managed-source mutation never began; no automatic rollback is needed')
        original = preflight(source, device)
        if not execute:
            return {'state': 'managed-source-clean-transition-preflight-passed', 'hardware_changed': False}
        EVIDENCE.mkdir(mode=0o700)
        save(EVIDENCE / 'before.json', original)
        result = {'state': 'attempted-once-no-retry', 'completed': [], 'owner_reloaded': False,
                  'data_enabled': False, 'SMS_sent': False, 'calls_placed': False, 'system_rebooted': False}

        def step(name, action):
            if device.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            save(EVIDENCE / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            save(EVIDENCE / (name + '-done.json'), {'action': name})
            result['completed'].append(name)

        try:
            device.command(['systemd-run', '--unit=' + TIMER, '--on-active=2160s', '--timer-property=AccuracySec=1s',
                            '/usr/bin/python', str(BASE / 'pecm30-managed-source-once.py'), '--audit-only', '--expect-boot-id', BOOT_ID])
            stop_release(source, device, step, 'original')
            try:
                after = start_profile(source, device, step, 'managed', original)
                result['state'] = ('same-owner-generation' + str(INITIAL_GENERATION + 1) +
                                   '-managed-source-and-native-registration-verified')
            except BaseException as error:
                save(EVIDENCE / 'managed-failure.json', {'error': str(error), 'snapshot': device.snapshot()})
                result['managed_error'] = str(error)
                stop_release(source, device, step, 'fallback', allow_fault=True)
                after = start_profile(source, device, step, 'fallback', original)
                result['state'] = 'managed-source-failed-ordered-source-disabled-fallback-registered'
            save(EVIDENCE / 'after.json', after)
            return result
        except BaseException as error:
            result.update(state='failed-no-replay-resources-retained-as-observed', error=str(error))
            raise
        finally:
            save(EVIDENCE / 'result.json', result)
            device.command(['systemctl', 'stop', TIMER + '.timer'])
            (EVIDENCE / 'dmesg.log').write_text(device.command(['dmesg', '--color=never']) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--audit-only', action='store_true')
    action.add_argument('--verify-start', action='store_true')
    action.add_argument('--verify-live', action='store_true')
    parser.add_argument('--profile', choices=PROFILES)
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.audit_only, arguments.verify_start, arguments.verify_live)):
        print(json.dumps({'hardware_access': False, 'source_policy_changed': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual source-clock-success boot')
    if arguments.verify_start or arguments.verify_live:
        if arguments.profile is None:
            parser.error('startup guards require an explicit reviewed profile')
        source, device = hardware()
        startup_guard(device, source, arguments.profile, arguments.verify_live)
    else:
        print(json.dumps(run(arguments.execute, arguments.audit_only), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError('managed-source controller terminated')))
    main()
