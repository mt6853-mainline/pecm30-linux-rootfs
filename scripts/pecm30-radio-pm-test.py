#!/usr/bin/env python3
"""One boot-bound, RTC-protected PM debug stage; never request real system sleep."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time


BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASE = Path('/var/lib/pecm30-radio-pm-test-20261210')
RADIO = Path('/var/lib/pecm30-radio-startup')
MANIFEST_HASH = '2cb1f81239a7cd72bddb380f2338cc9403fdda0fe9ca06791f30b8ec8e5ed220'
RADIO_HASH = '8e44f83036b304765f0f54ba408037476b07da9a644d7e30bd408c4e78f2552b'
STAGES = ('devices', 'platform', 'processors', 'core')
PM_TEST = '/sys/power/pm_test'
ALARM = '/sys/class/rtc/rtc0/wakealarm'
PARAMETERS = Path('/sys/module/pecm30_md_loader/parameters')
COUNTERS = ('svc_pm_attempts', 'svc_pm_refused', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count')
EXPECTED = {'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_irq_fault': '0', 'svc_pm_fault': '0',
            'at_tty_tx_fault': '0', 'at_tty_tx_cancelled_bytes': '0', 'md_exceptions': '0',
            'md_src_held': '0', 'ccism_scp_supported': 'N', 'svc_pm_preparing': 'N',
            'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N'}


def save(path, value):
    with path.open('x') as destination:
        destination.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        destination.flush()
        os.fsync(destination.fileno())


class Hardware:
    def read(self, path):
        return Path(path).read_text().strip()

    def write(self, path, value):
        payload = (str(value) + '\n').encode()
        descriptor = os.open(path, os.O_WRONLY | os.O_CLOEXEC)
        try:
            if os.write(descriptor, payload) != len(payload):
                raise OSError('short sysfs write; not retried')
        finally:
            os.close(descriptor)

    def command(self, arguments, timeout=25):
        return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()

    def guard(self):
        for path, expected in ((RADIO / 'bundle.json', MANIFEST_HASH), (RADIO / 'pecm30-radio-boot.py', RADIO_HASH)):
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError('accepted radio assets changed')
        specification = importlib.util.spec_from_file_location('pm_native_radio', RADIO / 'pecm30-radio-boot.py')
        radio = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(radio)
        if radio.identity() != BOOT_ID:
            raise ValueError('wrong target serial or boot')
        radio.verify_bundle()
        radio.data_guard()
        for name in ('ap_owns_imu', 'sensor_policy_ready', 'use_sensor_template', 'sensor_template_used'):
            if self.read(Path('/sys/module/scp_pwr2/parameters') / name) != 'Y':
                raise ValueError('the tested, unchanged AP-IMU template policy is absent')
        if int(self.read(PARAMETERS / 'ims_rx_unowned_frames')) <= 0:
            raise ValueError('native q6 consumption has not been proved')
        if self.read('/sys/power/freeze_filesystems') != '0':
            raise ValueError('unverified filesystem freezing is enabled')
        if self.read('/sys/bus/platform/devices/pecm30-modem/power/wakeup') != 'enabled':
            raise ValueError('MD device wake is disabled')
        if self.read('/sys/class/rtc/rtc0/device/power/wakeup') != 'enabled':
            raise ValueError('RTC wake is disabled')
        if self.read('/sys/module/suspend/parameters/pm_test_delay') != '5':
            raise ValueError('unexpected PM debug delay')
        for unit in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
            result = subprocess.run(['systemctl', 'is-enabled', unit], text=True, capture_output=True, timeout=10)
            if result.stdout.strip() != 'masked':
                raise ValueError('automatic sleep policy changed')
        routes = json.loads(self.command(['ip', '-j', 'route', 'show', 'default']))
        if not routes or any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('default route is not exclusively WLAN')

    def parameters(self):
        names = (*EXPECTED, *COUNTERS, 'svc_pm_worker_idle', 'at_tty_tx_pending', 'at_tty_tx_sent_bytes')
        return {name: self.read(PARAMETERS / name) for name in names}

    def snapshot(self):
        self.guard()
        modem = json.loads(self.command(['mmcli', '-m', '0', '-J']))['modem']
        generic, network = modem['generic'], modem['3gpp']
        if (generic['state'] != 'registered' or generic['bearers'] or
                network['registration-state'] != 'home' or network['packet-service-state'] != 'attached' or
                not set(generic['access-technologies']) & {'lte', '5gnr'}):
            raise ValueError('registered no-data LTE/NR baseline is absent')
        parameters = self.parameters()
        if any(parameters[name] != expected for name, expected in EXPECTED.items()):
            raise ValueError('MD/TTY/IRQ fault or incomplete PM cleanup')
        if int(parameters['at_tty_tx_sent_bytes']) <= 0:
            raise ValueError('no native asynchronous TTY traffic')
        owners = {}
        for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'):
            fields = dict(line.split('=', 1) for line in self.command(
                ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
            if fields['ActiveState'] != 'active' or fields['NRestarts'] != '0':
                raise ValueError('native radio owner is not stable')
            owners[unit] = fields
        records = [RADIO / 'runs' / BOOT_ID / name for name in ('kernel.json', 'registered.json')]
        records.append(RADIO / 'assets/runs' / BOOT_ID / 'brom.json')
        invariants = {'owners': owners, 'records': {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in records}}
        return {'parameters': parameters, 'modem': modem, 'invariants': invariants,
                'stats': {path.name: self.read(path) for path in Path('/sys/power/suspend_stats').iterdir()}}

    def idle(self):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            parameters = self.parameters()
            if any(parameters[name] != expected for name, expected in EXPECTED.items()):
                raise ValueError('MD health changed before PM')
            if parameters['svc_pm_worker_idle'] == 'Y' and parameters['at_tty_tx_pending'] == '0':
                return parameters
            time.sleep(0.1)
        raise TimeoutError('MD worker did not reach idle')

    def after(self, before):
        deadline = time.monotonic() + 60
        while True:
            try:
                after = self.snapshot()
                if after['invariants'] != before['invariants']:
                    raise RuntimeError('native owners or startup/BROM records changed')
                self.idle()
                return after
            except (ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(2)


def selected(value):
    matches = [token[1:-1] for token in value.split() if token.startswith('[') and token.endswith(']')]
    if len(matches) != 1:
        raise ValueError('cannot prove the selected PM debug stage')
    return matches[0]


def verify(before, after, stage):
    if after['invariants'] != before['invariants']:
        raise ValueError('native owners or original startup evidence changed')
    if after['modem']['generic']['current-modes'] != before['modem']['generic']['current-modes']:
        raise ValueError('original allowed modes changed')
    for name in COUNTERS:
        expected = 0 if name == 'svc_pm_refused' or (name == 'svc_pm_noirq_count' and stage == 'devices') else 1
        if int(after['parameters'][name]) - int(before['parameters'][name]) != expected:
            raise ValueError('PM callback delta mismatch: ' + name)
    if any(after['parameters'][name] != expected for name, expected in EXPECTED.items()):
        raise ValueError('MD health/PM flags did not recover')
    if (int(after['stats']['success']) - int(before['stats']['success']) != 1 or
            int(after['stats']['fail']) != int(before['stats']['fail'])):
        raise ValueError('kernel suspend statistics do not prove a successful debug cycle')


def run(stage, boot_id, hardware=None, base=BASE):
    if boot_id != BOOT_ID or stage not in STAGES:
        raise ValueError('only a reviewed stage on the accepted async-TTY boot is allowed')
    hardware = hardware or Hardware()
    hardware.guard()
    if selected(hardware.read(PM_TEST)) != 'none' or hardware.read(ALARM) not in ('', '0'):
        raise ValueError('pre-existing PM test or RTC alarm; leave it untouched')
    parent = base / boot_id
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (parent / 'test.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for previous in STAGES[:STAGES.index(stage)]:
            record = json.loads((parent / previous / 'result.json').read_text())
            if (record['state'] != 'pm-test-' + previous + '-verified-not-real-sleep' or
                    record['boot_id'] != boot_id or record['manifest_sha256'] != MANIFEST_HASH):
                raise ValueError('previous stage is not accepted on this boot')
        destination = parent / stage
        destination.mkdir(mode=0o700)
        result = {'boot_id': boot_id, 'manifest_sha256': MANIFEST_HASH, 'stage': stage,
                  'state': 'attempted-no-retry', 'real_sleep': False, 'data_enabled': False}
        owned_alarm = None
        stage_owned = False
        failure = None
        try:
            before = hardware.snapshot()
            before['parameters'] = hardware.idle()
            save(destination / 'before.json', before)
            if selected(hardware.read(PM_TEST)) != 'none' or hardware.read(ALARM) not in ('', '0'):
                raise ValueError('PM debug stage or RTC owner changed during preflight')
            owned_alarm = int(hardware.read('/sys/class/rtc/rtc0/since_epoch')) + 90
            save(destination / 'alarm-ownership.json', {'epoch': owned_alarm, 'previous': ''})
            hardware.write(ALARM, owned_alarm)
            if hardware.read(ALARM) != str(owned_alarm):
                raise ValueError('RTC fallback alarm readback mismatch')
            stage_owned = True
            hardware.write(PM_TEST, stage)
            if selected(hardware.read(PM_TEST)) != stage:
                raise ValueError('PM debug stage selection did not take effect')
            os.sync()
            count = hardware.command(['timeout', '10', 'cat', '/sys/power/wakeup_count'], timeout=15)
            if not count.isdecimal():
                raise ValueError('invalid wakeup counter')
            hardware.write('/sys/power/wakeup_count', count)
            if (selected(hardware.read(PM_TEST)) != stage or hardware.read(ALARM) != str(owned_alarm) or
                    owned_alarm - int(hardware.read('/sys/class/rtc/rtc0/since_epoch')) < 30):
                raise ValueError('debug stage or RTC guard changed; refusing mem')
            save(destination / 'armed.json', {'stage': stage, 'alarm': owned_alarm, 'wakeup_count': count})
            hardware.write('/sys/power/state', 'mem')
            result['mem_returned'] = True
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            cleanup = []
            if stage_owned:
                try:
                    if selected(hardware.read(PM_TEST)) not in (stage, 'none'):
                        raise ValueError('PM debug stage now owned by someone else')
                    hardware.write(PM_TEST, 'none')
                    if selected(hardware.read(PM_TEST)) != 'none':
                        raise ValueError('PM debug stage restoration failed')
                except BaseException as error:
                    cleanup.append(str(error))
            if owned_alarm is not None:
                try:
                    alarm = hardware.read(ALARM)
                    if alarm == str(owned_alarm):
                        hardware.write(ALARM, '0')
                    elif alarm not in ('', '0'):
                        raise ValueError('RTC alarm now owned by someone else; not cleared')
                    if hardware.read(ALARM) not in ('', '0'):
                        raise ValueError('RTC alarm restoration failed')
                except BaseException as error:
                    cleanup.append(str(error))
            if cleanup:
                result.update(state='failed-cleanup-no-retry', cleanup_errors=cleanup)
                failure = failure or ValueError('; '.join(cleanup))
            try:
                if failure is None:
                    after = hardware.after(before)
                    save(destination / 'after.json', after)
                    verify(before, after, stage)
                    result['state'] = 'pm-test-' + stage + '-verified-not-real-sleep'
                (destination / 'dmesg.log').write_text(hardware.command(['dmesg']) + '\n')
                (destination / 'interrupts.txt').write_text(hardware.read('/proc/interrupts') + '\n')
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-no-retry', verification_error=str(error))
            save(destination / 'result.json', result)
        if failure is not None:
            raise failure
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--boot')
    parser.add_argument('--stage', choices=STAGES, default='devices')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'real_sleep': False, 'data_enabled': False}))
        return
    if arguments.boot != BOOT_ID:
        parser.error('--boot must explicitly name the reviewed async-TTY boot')
    print(json.dumps(run(arguments.stage, arguments.boot), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
