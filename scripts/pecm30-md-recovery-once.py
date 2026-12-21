#!/usr/bin/env python3
"""One guarded same-boot generation-1 release and generation-2 start; no retry or data."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import signal
import struct
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-md-recovery-20261210')
RADIO = Path('/var/lib/pecm30-radio-startup')
OWNER = Path('/sys/module/pecm30_md_resource_owner')
PARAMETERS = Path('/sys/module/pecm30_md_loader/parameters')
RUNTIME = Path('/run/pecm30-gsm-mux')
FIRST = Path('/var/lib/pecm30-md-owner-atf-20261210/owner-state-' + BOOT_ID + '/result.json')
FIRST_HASH = 'd417fed86e1d9e42170d2a45688138192a1ed5b6a170cfe178b187eb74c3c239'
FIRST_RUNTIME = FIRST.parent.parent / ('after-modes-' + BOOT_ID + '/result.json')
FIRST_RUNTIME_HASH = '898e1628cfb4a93df84ce1a3f49f9ad65580fb023506bf243f8680d42e1f9f7f'
MANIFEST_HASH = '8199ef7fd2c9e65d9039da4e9fa579dab7846b59bc1a5b627e09aacecea871b0'
VERIFIER_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'
ASSETS = {'pecm30-scp-stop.ko': '5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2',
          'pecm30-md-generation2-start': '7201ac8a07381d6b2cedbdf71d0377fcf4c0b9029cbef54a740db2ac519ccbad'}
COLD_MARKER_HASH = '24a0752e9410b43e57fda840784a9d7dcebacd15ecbc9a8534e3589223f4ff21'
MODULES = ('pecm30_md_resource_owner', 'pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger',
           'pecm30_scp_sensor_event', 'n_gsm', 'pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_scp_probe')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open('x') as destination:
        destination.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        destination.flush()
        os.fsync(destination.fileno())


def validate_owner(status, phase):
    if phase not in ('online1', 'detached1', 'idle1', 'online2'):
        raise ValueError('unknown owner phase')
    idle = phase == 'idle1'
    detached = phase == 'detached1'
    expected = {'available': 'Y', 'generation': '2' if phase == 'online2' else '1',
                'released_generation': '1' if phase in ('idle1', 'online2') else '0',
                'stage': '0' if idle else '6', 'clock_enables': '0' if idle else '4095',
                'rail_enables': '0' if idle else '3', 'source_touched': '0' if idle else '7',
                'client_ready': 'N' if idle or detached else 'Y', 'pinned': 'N' if idle else 'Y',
                'source_awake': 'Y' if detached else 'N', 'source_pending': 'N', 'release_attempted': 'N',
                'refcnt': '0' if idle else '1' if detached else '2'}
    expected.update({name: '0' for name in ('last_error', 'fault_events', 'source_users', 'source_error',
                                           'source_requests_on', 'source_requests_off')})
    if any(status[name] != value for name, value in expected.items()):
        raise ValueError('persistent owner phase mismatch: ' + phase)


def verify_cold(registers):
    if (registers['0x1000616c'] & 1 or registers['0x10006300'] & 5 or
            registers['0x10006398'] & 3 != 3 or registers['0x10001228'] & 0x80 != 0x80 or
            registers['0x10001b90'] & 0x101004 != 0x101004 or registers['0x10006430'] & 1):
        raise ValueError('full MD-off/protection/isolation or source-idle witness failed')


def verify_scp_reset(registers):
    if any(registers[hex(base + offset)] & 1 for base in (0x10730000, 0x10740000) for offset in (0, 4)):
        raise ValueError('both SCP cores must be held under reset')


class Hardware:
    def __init__(self):
        if digest(RADIO / 'pecm30-radio-boot.py') != VERIFIER_HASH:
            raise ValueError('accepted owner verifier changed')
        specification = importlib.util.spec_from_file_location('generation_recovery_radio', RADIO / 'pecm30-radio-boot.py')
        self.radio = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(self.radio)
        if self.radio.identity() != BOOT_ID:
            raise ValueError('wrong target serial or boot')
        if digest(RADIO / 'bundle.json') != MANIFEST_HASH:
            raise ValueError('accepted bundle changed before startup import')
        self.radio.verify_bundle()
        self.startup = self.radio.load_startup()

    def read(self, path):
        return Path(path).read_text().strip()

    def exists(self, path):
        return Path(path).exists()

    def command(self, arguments, timeout=30):
        return self.radio.command(arguments, timeout=timeout)

    def write(self, path, value):
        payload = (str(value) + '\n').encode()
        descriptor = os.open(path, os.O_WRONLY | os.O_CLOEXEC)
        try:
            if os.write(descriptor, payload) != len(payload):
                raise OSError('short sysfs write; do not retry')
        finally:
            os.close(descriptor)

    def owner(self):
        names = ('available', 'generation', 'released_generation', 'stage', 'clock_enables', 'rail_enables',
                 'source_touched', 'client_ready', 'pinned', 'source_awake', 'source_pending',
                 'release_attempted', 'last_error', 'fault_events', 'source_users', 'source_error',
                 'source_requests_on', 'source_requests_off')
        return {**{name: self.read(OWNER / 'parameters' / name) for name in names},
                'refcnt': self.read(OWNER / 'refcnt')}

    def registers(self):
        result = {}
        with open('/dev/mem', 'rb', buffering=0) as descriptor:
            for base, offsets in ((0x10006000, (0x16c, 0x300, 0x398, 0x430)),
                                  (0x10001000, (0x228, 0xb90)),
                                  (0x10730000, (0, 4)), (0x10740000, (0, 4))):
                with mmap.mmap(descriptor.fileno(), 4096, flags=mmap.MAP_SHARED,
                               prot=mmap.PROT_READ, offset=base) as region:
                    for offset in offsets:
                        result[hex(base + offset)] = struct.unpack_from('<I', region, offset)[0]
        return result

    def records(self):
        return {str(path): digest(path) for path in (
            RADIO / 'runs' / BOOT_ID / 'kernel.json', RADIO / 'runs' / BOOT_ID / 'registered.json',
            RADIO / 'assets/runs' / BOOT_ID / 'brom.json')}

    def preflight(self):
        if self.radio.identity() != BOOT_ID or digest(RADIO / 'bundle.json') != MANIFEST_HASH:
            raise ValueError('accepted first-generation boot changed')
        self.radio.verify_bundle()
        self.radio.data_guard()
        self.startup.validate_reserved_memory()
        self.startup.BROM.verify_tee()
        for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
            target = Path('/mnt') / partition
            fields = self.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(target)]).split()
            if len(fields) != 2 or target.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
                raise ValueError('NV partition mount identity changed')
            options = set(fields[1].split(','))
            if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
                raise ValueError('NV partitions must remain ro,noload')
        for path, expected in ((FIRST, FIRST_HASH), (FIRST_RUNTIME, FIRST_RUNTIME_HASH)):
            self.radio.protected(path)
            if digest(path) != expected:
                raise ValueError('original first-lease proof changed')
        first = json.loads(FIRST.read_text())
        original = json.loads(FIRST_RUNTIME.read_text())
        if self.records() != original['invariant']['hashes']:
            raise ValueError('original startup records changed')
        validate_owner(self.owner(), 'online1')
        for name in ('pecm30_scp_probe', 'pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_fastboot_handoff'):
            if self.exists(Path('/sys/module') / name):
                raise ValueError('conflicting owner exists: ' + name)
        for name in ('n_gsm', 'pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
            if self.read(Path('/sys/module') / name / 'initstate') != 'live':
                raise ValueError('original module is not live: ' + name)
        for unit, fields in first['services'].items():
            current = dict(line.split('=', 1) for line in self.command(
                ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
            if current != fields:
                raise ValueError('original native service changed: ' + unit)
        expected = {name: '0' for name in ('svc_pm_attempts', 'svc_pm_refused', 'svc_pm_suspends',
                    'svc_pm_resumes', 'svc_pm_noirq_count', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault',
                    'at_tty_tx_cancelled_bytes', 'md_exceptions', 'md_src_lock_en', 'md_src_held', 'md_src_error',
                    'md_wake_try', 'at_rx_dump')}
        expected.update({'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_pm_preparing': 'N',
                         'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N'})
        if any(self.read(PARAMETERS / name) != value for name, value in expected.items()):
            raise ValueError('MD fault, pending source request or unrecorded PM activity')
        self.startup.scp_ownership_status()
        self.startup.scp_logger_status()
        self.startup.scp_sensor_event_status()
        if (self.read('/sys/power/freeze_filesystems') != '0' or
                '[none]' not in self.read('/sys/power/pm_test').split() or
                self.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
                self.read('/sys/power/suspend_stats/success') != '0' or self.read('/sys/power/suspend_stats/fail') != '0'):
            raise ValueError('external PM or RTC owner exists')
        for unit in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
            if self.command(['systemctl', 'show', unit, '-p', 'LoadState', '--value']) != 'masked':
                raise ValueError('automatic sleep policy changed')
        marker = json.loads((RUNTIME / 'ready.json').read_text())
        ports = ['gsmtty1', 'gsmtty2', 'gsmtty3', 'gsmtty5', 'gsmtty59', 'gsmtty45', 'gsmtty44']
        if (str(marker['pid']) != first['services']['pecm30-gsm-mux']['MainPID'] or
                marker['serial'] != 'PECM30TEST000001' or marker['ports'] != ports or
                marker['physical'] != '/dev/ttyCCCI0' or marker['pdp_activated'] is not False or
                self.read(Path('/proc') / str(marker['pid']) / 'stat').rpartition(')')[2].split()[19] != marker['starttime'] or
                self.exists(RUNTIME / 'cold-recovery-required')):
            raise ValueError('native mux ownership marker changed')
        if self.exists('/run/systemd/system/ModemManager.service'):
            raise ValueError('another runtime MM mask owner exists')
        if self.command(['mmcli', '-m', '0', '--voice-list-calls']) != 'No calls were found':
            raise ValueError('active call owner exists')
        modem = self.modem()
        if modem['generic']['current-modes'] != first['modem']['generic']['current-modes']:
            raise ValueError('original automatic mode changed')
        for name, expected_hash in ASSETS.items():
            self.radio.protected(SOURCE / name)
            if digest(SOURCE / name) != expected_hash:
                raise ValueError('reviewed recovery asset changed')
        if self.command(['modinfo', '-F', 'vermagic', str(SOURCE / 'pecm30-scp-stop.ko')]).split()[0] != os.uname().release:
            raise ValueError('SCP stop helper kernel mismatch')
        if self.command(['modinfo', '-F', 'depends', str(SOURCE / 'pecm30-scp-stop.ko')]):
            raise ValueError('stop helper may not retain a client reference')
        return {'owner': self.owner(), 'records': self.records(), 'modem': modem,
                'services': first['services'], 'registers': self.registers()}

    def modem(self):
        self.radio.data_guard()
        modem = json.loads(self.command(['mmcli', '-m', '0', '-J']))['modem']
        if (modem['generic']['state'] != 'registered' or modem['generic']['bearers'] or
                modem['3gpp']['registration-state'] != 'home' or modem['3gpp']['packet-service-state'] != 'attached'):
            raise ValueError('registered no-data baseline absent')
        routes = json.loads(self.command(['ip', '-j', 'route', 'show', 'default']))
        if not routes or any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('WLAN must remain the only default route')
        return modem

    def quiescent(self):
        self.radio.data_guard()
        for unit in ('ModemManager', 'pecm30-gsm-mux', 'pecm30-radio-ready'):
            if self.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != '0':
                raise ValueError('live control-plane owner remains')
        if self.exists(RUNTIME / 'ready.json'):
            raise ValueError('native mux readiness marker remains')

    def absent(self, *names):
        if any(self.exists(Path('/sys/module') / name) for name in names):
            raise ValueError('module did not drain: ' + ','.join(names))

    def snapshot(self):
        return {'owner': self.owner(), 'registers': self.registers(), 'records': self.records(),
                'modules': {name: self.exists(Path('/sys/module') / name) for name in MODULES},
                'clocks': self.read('/sys/kernel/debug/clk/clk_summary'),
                'regulators': self.read('/sys/kernel/debug/regulator/regulator_summary'),
                'scp_mappings': [line for line in self.read('/proc/vmallocinfo').splitlines() if '[scp_pwr2]' in line]}

    @contextmanager
    def lock(self):
        parent = Path('/var/lib/pecm30-radio-pm-test-20261210') / BOOT_ID
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.radio.protected(parent)
        descriptor = os.open(parent / 'test.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'r+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def runtime(self, evidence):
        self.radio.verify_bundle()
        arguments = ['sh', str(SOURCE / 'pecm30-md-generation2-start'), str(RADIO / 'assets/pecm30-md-loader.ko'),
                     str(evidence / 'runtime'), '--cold-scp', str(RADIO / 'assets/pecm30-scp-probe.ko'),
                     str(RADIO / 'assets'), '--ap-owned-imu', '--scp-logger', '--scp-sensor-events']
        with (evidence / 'runtime.log').open('x') as output:
            self.startup.run_runtime(arguments, output)

    def retire_mux_marker(self, evidence):
        validate_owner(self.owner(), 'online2')
        self.quiescent()
        marker = RUNTIME / 'cold-recovery-required'
        self.radio.protected(marker)
        if digest(marker) != COLD_MARKER_HASH:
            raise ValueError('unexpected native cold-recovery marker')
        retired = RUNTIME / ('retired-generation-1-' + BOOT_ID)
        if retired.exists():
            raise FileExistsError('native marker has already been retired')
        with (evidence / 'original-cold-recovery-required').open('xb') as output:
            output.write(marker.read_bytes())
            output.flush()
            os.fsync(output.fileno())
        os.rename(marker, retired)

    def wait_registered(self):
        deadline = time.monotonic() + 180
        while True:
            validate_owner(self.owner(), 'online2')
            if self.read(PARAMETERS / 'md_exceptions') != '0' or self.read(PARAMETERS / 'svc_irq_fault') != '0':
                raise ValueError('new generation transport failed')
            try:
                modem = self.modem()
                if self.command(['systemctl', 'show', 'pecm30-radio-ready', '-p', 'ActiveState', '--value']) == 'active':
                    return modem
            except (ValueError, subprocess.SubprocessError):
                if time.monotonic() >= deadline:
                    raise
            if time.monotonic() >= deadline:
                raise TimeoutError('new generation registration/readiness not observed')
            time.sleep(2)


def finish_detached(hardware, evidence, result, step, snapshot, original_records):
    validate_owner(hardware.owner(), 'detached1')
    verify_cold(hardware.registers())
    step('assert-SCP-reset', lambda: hardware.command(['insmod', str(SOURCE / 'pecm30-scp-stop.ko'), 'prepare=1']))
    if (hardware.read('/sys/module/pecm30_scp_stop/parameters/stopped') != 'Y' or
            hardware.read('/sys/module/pecm30_scp_stop/parameters/cold_checked') != 'Y'):
        raise ValueError('SCP stop module did not prove the guarded reset')
    verify_cold(hardware.registers())
    verify_scp_reset(hardware.registers())
    step('unmap-stopped-SCP', lambda: hardware.command(['rmmod', 'scp_pwr2']))
    step('drop-reset-helper', lambda: hardware.command(['rmmod', 'pecm30_scp_stop']))
    hardware.absent('scp_pwr2', 'pecm30_scp_stop', 'pecm30_md_loader', 'n_gsm',
                    'pecm30_scp_logger', 'pecm30_scp_sensor_event', 'pecm30_scp_probe', 'pecm30_dpmaif')
    hardware.quiescent()
    validate_owner(hardware.owner(), 'detached1')
    verify_cold(hardware.registers())
    verify_scp_reset(hardware.registers())
    snapshot('before-release')
    step('release-generation-1', lambda: hardware.write(OWNER / 'parameters/release_generation', 1))
    validate_owner(hardware.owner(), 'idle1')
    verify_cold(hardware.registers())
    verify_scp_reset(hardware.registers())
    snapshot('released-owner-idle')
    step('start-generation-2', lambda: hardware.runtime(evidence))
    validate_owner(hardware.owner(), 'online2')
    hardware.startup.resource_owner_status()
    snapshot('new-generation-HS2-and-AT')
    step('retire-real-cold-marker', lambda: hardware.retire_mux_marker(evidence))
    step('load-native-mux', lambda: hardware.command(['insmod', str(RADIO / 'n_gsm.ko')]))
    step('unmask-owned-MM', lambda: hardware.command(['systemctl', 'unmask', '--runtime', 'ModemManager']))
    step('start-native-mux', lambda: hardware.command(['systemctl', 'start', 'pecm30-gsm-mux'], timeout=40))
    step('start-MM', lambda: hardware.command(['systemctl', 'start', 'ModemManager'], timeout=40))
    result['modem'] = hardware.wait_registered()
    if hardware.records() != original_records:
        raise ValueError('original once-per-boot records were modified')
    snapshot('after')
    result['state'] = 'controlled-generation-1-release-and-generation-2-registration-verified'
    return result


def run(execute=False, hardware=None, base=BASE):
    hardware = hardware or Hardware()
    before = hardware.preflight()
    if not execute:
        return {'state': 'generation-1-to-2-preflight-passed', 'hardware_changed': False, 'data_enabled': False}
    with hardware.lock():
        current = hardware.preflight()
        if current['owner'] != before['owner'] or current['records'] != before['records']:
            raise ValueError('first-generation baseline changed before lock')
        base.mkdir(mode=0o700, exist_ok=True)
        hardware.radio.protected(base)
        evidence = base / ('generation-1-to-2-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'data_enabled': False, 'SMS_sent': False, 'calls_placed': False, 'system_rebooted': False}
        save(evidence / 'before.json', before)

        def step(name, action):
            if hardware.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            save(evidence / (name + '-attempt.json'), {'boot_id': BOOT_ID, 'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        def snapshot(name):
            save(evidence / (name + '.json'), hardware.snapshot())

        try:
            step('mask-MM', lambda: hardware.command(['systemctl', 'mask', '--runtime', 'ModemManager']))
            step('stop-control', lambda: hardware.command(['systemctl', 'stop', 'ModemManager', 'pecm30-gsm-mux'], timeout=40))
            hardware.quiescent()
            for name in ('pecm30_scp_sensor_event', 'pecm30_scp_logger', 'n_gsm'):
                step('drain-' + name, lambda name=name: hardware.command(['rmmod', name]))
                hardware.absent(name)
            if hardware.read(Path('/sys/module/pecm30_md_loader/refcnt')) != '0':
                raise ValueError('MD still has external clients')
            step('detach-MD', lambda: hardware.command(['rmmod', 'pecm30_md_loader']))
            hardware.absent('pecm30_md_loader')
            validate_owner(hardware.owner(), 'detached1')
            snapshot('detached-owner-retained')
            step('power-off-MD', lambda: hardware.command(['insmod', str(RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
            verify_cold(hardware.registers())
            step('drop-power-off-client', lambda: hardware.command(['rmmod', 'pecm30_md_loader']))
            validate_owner(hardware.owner(), 'detached1')
            return finish_detached(hardware, evidence, result, step, snapshot, before['records'])
        except BaseException as error:
            result.update(state='failed-no-automatic-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            save(evidence / 'result.json', result)
            try:
                (evidence / 'dmesg.log').write_text(hardware.command(['dmesg']))
            except Exception as error:
                save(evidence / 'capture-error.json', {'error': str(error)})


def main():
    def interrupted(signum, frame):
        raise InterruptedError('recovery interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the accepted first-lease boot')
    result = run(arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'modem'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
