#!/usr/bin/env python3
"""Complete only native registration after the sealed successful HS2/AT and ENOSPC log failure."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-md-voltage-sync-20261210')
ORIGINAL = BASE / 'package-v1/pecm30-md-voltage-sync-restore.py'
ORIGINAL_HASH = '3b556f1bde0146d168120ed86c76f3482bcc77de2e8bdb77dd6e75fed2b45ee3'
RUNTIME_HASH = '7e82fec50f463ccc8899fa6b49bf979ed533656e0f3dc22771b66993b7ecddf7'


def load_original(path=ORIGINAL):
    if hashlib.sha256(path.read_bytes()).hexdigest() != ORIGINAL_HASH:
        raise ValueError('original consumed restore controller changed')
    specification = importlib.util.spec_from_file_location('enospc_original_restore', path)
    restore = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(restore)
    return restore


def hardware(core, restore):
    class OnlineHardware(core.Hardware):
        def __init__(self):
            path = core.RADIO / 'pecm30-radio-boot.py'
            if core.digest(path) != core.VERIFIER_HASH:
                raise ValueError('reviewed radio verifier changed')
            specification = importlib.util.spec_from_file_location('online_voltage_radio', path)
            self.radio = importlib.util.module_from_spec(specification)
            specification.loader.exec_module(self.radio)
            self.radio.protected(path)
            if self.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != restore.MANIFEST_HASH:
                raise ValueError('wrong target, boot or installed voltage-sync bundle')
            self.radio.verify_bundle()
            self.startup = self.radio.load_startup()

    return OnlineHardware()


def preflight(core, restore, device):
    if device.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != restore.MANIFEST_HASH:
        raise ValueError('installed new owner instance changed')
    device.radio.verify_bundle()
    device.radio.data_guard()
    core.validate_owner(device.owner(), 'online1')
    device.startup.resource_owner_status()
    device.startup.scp_ownership_status()
    device.startup.scp_logger_status()
    device.startup.scp_sensor_event_status()
    device.startup.validate_reserved_memory()
    device.startup.BROM.verify_tee()
    device.quiescent()
    device.absent('n_gsm', 'pecm30_scp_probe', 'pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_fastboot_handoff')
    original = BASE / ('new-owner-instance-' + BOOT_ID)
    for name in ('runtime.log', 'result.json', 'runtime/at.log', 'runtime/ccif-event-status.json'):
        device.radio.protected(original / name)
    if core.digest(original / 'runtime.log') != RUNTIME_HASH or (original / 'result.json').stat().st_size != 0:
        raise ValueError('not the sealed ENOSPC after completed HS2/AT')
    lines = (original / 'runtime.log').read_text().splitlines()
    if lines[-2:] != ['PASS: HS2, negotiated runtime profile and AT response observed.', 'dmesg: write error']:
        raise ValueError('runtime failed at a different phase')
    event = json.loads((original / 'runtime/ccif-event-status.json').read_text())
    if event['state'] != 'CCIF-IRQs-and-AT-verified-PM-not-tested':
        raise ValueError('actual IRQ/AT verification absent')
    expected = {'ccism_hs2_seen': 'Y', 'md_exceptions': '0', 'at_rx_pkts': '28', 'at_tx_pkts': '3',
                'svc_irq_active': 'Y', 'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_rx_dump': '0',
                'svc_pm_attempts': '0', 'svc_pm_suspends': '0', 'svc_pm_resumes': '0'}
    if any(device.read(core.PARAMETERS / name) != value for name, value in expected.items()):
        raise ValueError('original successful no-MM transport changed')
    fields = dict(line.split('=', 1) for line in device.command(
        ['systemctl', 'show', 'pecm30-md-voltage-sync-restore-5521', '-p', 'MainPID', '-p', 'Result']).splitlines())
    if fields != {'MainPID': '0', 'Result': 'exit-code'}:
        raise ValueError('original restore controller is not terminal')
    mask = Path('/run/systemd/system/ModemManager.service')
    if not mask.is_symlink() or mask.readlink() != Path('/dev/null'):
        raise ValueError('owned MM runtime mask changed')
    if core.digest(core.RUNTIME / 'cold-recovery-required') != core.COLD_MARKER_HASH:
        raise ValueError('original cold marker changed')
    for name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if device.command(['systemctl', 'show', name, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    if (device.read('/sys/power/freeze_filesystems') != '0' or
            '[none]' not in device.read('/sys/power/pm_test').split() or
            device.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0')):
        raise ValueError('PM or RTC owner exists')
    if shutil.disk_usage(BASE).free < 64 * 1024 * 1024:
        raise ValueError('filesystem headroom not restored')
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        target = Path('/mnt') / partition
        fields = device.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(target)]).split()
        if len(fields) != 2 or target.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV partition identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    records = json.loads((original / 'before.json').read_text())['records']
    if device.records() != records:
        raise ValueError('historical startup records changed')
    return {'owner': device.owner(), 'records': records}


def run(core, restore, device, execute=False, base=BASE):
    before = preflight(core, restore, device)
    if not execute:
        return {'state': 'post-enospc-registration-preflight-passed', 'hardware_changed': False}
    with device.lock():
        if preflight(core, restore, device) != before:
            raise ValueError('new instance changed before lock')
        evidence = base / ('after-enospc-registration-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'owner_instance': 'voltage-sync-v1-' + BOOT_ID, 'generation': 1,
                  'MD_restarted': False, 'SCP_reset': False, 'system_rebooted': False,
                  'data_enabled': False, 'SMS_sent': False, 'calls_placed': False}
        core.save(evidence / 'before.json', device.snapshot())

        def step(name, action):
            if device.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            core.save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        try:
            step('retire-old-cold-marker-after-real-HS2', lambda: restore.retire_marker(core, device, evidence))
            step('load-native-mux', lambda: device.command(['insmod', str(core.RADIO / 'n_gsm.ko')]))
            step('unmask-owned-MM', lambda: device.command(['systemctl', 'unmask', '--runtime', 'ModemManager']))
            step('start-native-mux', lambda: device.command(['systemctl', 'start', 'pecm30-gsm-mux'], timeout=40))
            step('start-MM', lambda: device.command(['systemctl', 'start', 'ModemManager'], timeout=40))
            result['modem'] = restore.wait_registered(core, device)
            if device.records() != before['records']:
                raise ValueError('historical startup records changed')
            core.save(evidence / 'after.json', device.snapshot())
            result['state'] = 'new-owner-instance-registered-after-log-only-ENOSPC-without-MD-restart'
            return result
        except BaseException as error:
            result.update(state='failed-no-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            core.save(evidence / 'result.json', result)
            (evidence / 'dmesg.log').write_text(device.command(['dmesg']))


def main():
    def interrupted(signum, frame):
        raise InterruptedError('registration continuation interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'MD_restarted': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed ENOSPC boot')
    restore = load_original()
    core, cleanup, package, exchange = restore.tools()
    result = run(core, restore, hardware(core, restore), arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'modem'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
