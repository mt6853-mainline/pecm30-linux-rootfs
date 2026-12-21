#!/usr/bin/env python3
"""Verify a second lease on the same voltage-sync owner without reloading that owner."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a'
INSTANCE = 'voltage-sync-v1-' + BOOT_ID
BASE = Path('/var/lib/pecm30-md-voltage-sync-20261210')
PROOF = BASE / ('after-enospc-registration-' + BOOT_ID) / 'result.json'
PROOF_HASH = '40644c802ec546a19a506bb6bcdf8fc30b18235cb9ca47390c6d791702d7ac7c'
TOOLS = {'pecm30-md-recovery-once.py': 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029',
         'pecm30-md-after-enospc.py': '1700c09d8546bce366436e5d5063ea2fa72e9ecd6a8d693a9a172a236903d210'}


def load_tools():
    modules = []
    for name, expected in TOOLS.items():
        path = SOURCE / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('reviewed shared tool changed: ' + name)
        specification = importlib.util.spec_from_file_location('repeat_' + name.replace('-', '_'), path)
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        modules.append(module)
    return modules


def preflight(core, hardware):
    if hardware.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('wrong target, boot or voltage-sync bundle')
    hardware.radio.verify_bundle()
    hardware.radio.data_guard()
    hardware.radio.protected(PROOF)
    if core.digest(PROOF) != PROOF_HASH:
        raise ValueError('real first-generation registration proof changed')
    proof = json.loads(PROOF.read_text())
    if proof['owner_instance'] != INSTANCE or proof['generation'] != 1:
        raise ValueError('wrong resource owner instance')
    core.validate_owner(hardware.owner(), 'online1')
    hardware.startup.resource_owner_status()
    hardware.startup.validate_reserved_memory()
    hardware.startup.BROM.verify_tee()
    hardware.startup.scp_ownership_status()
    hardware.startup.scp_logger_status()
    hardware.startup.scp_sensor_event_status()
    hardware.absent('pecm30_scp_stop', 'pecm30_scp_probe', 'pecm30_dpmaif', 'pecm30_fastboot_handoff')
    for name in ('n_gsm', 'pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
        if hardware.read(Path('/sys/module') / name / 'initstate') != 'live':
            raise ValueError('first-generation provider is not live')
    owners = {}
    for unit, expected_pid in (('ModemManager', '18773'), ('pecm30-gsm-mux', '18751')):
        fields = dict(line.split('=', 1) for line in hardware.command(
            ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
        if fields != {'ActiveState': 'active', 'MainPID': expected_pid, 'NRestarts': '0'}:
            raise ValueError('first-generation native control owner changed')
        fields['starttime'] = hardware.read(Path('/proc') / expected_pid / 'stat').rpartition(')')[2].split()[19]
        owners[unit] = fields
    marker = json.loads((core.RUNTIME / 'ready.json').read_text())
    if (str(marker['pid']) != owners['pecm30-gsm-mux']['MainPID'] or
            marker['starttime'] != owners['pecm30-gsm-mux']['starttime'] or
            marker['serial'] != 'PECM30TEST000001' or marker['physical'] != '/dev/ttyCCCI0' or
            marker['ports'] != ['gsmtty1', 'gsmtty2', 'gsmtty3', 'gsmtty5', 'gsmtty59', 'gsmtty45', 'gsmtty44'] or
            marker['pdp_activated'] is not False or (core.RUNTIME / 'cold-recovery-required').exists()):
        raise ValueError('native transport marker does not match the current first generation')
    if Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('another MM mask owner exists')
    if (core.RUNTIME / ('retired-generation-1-' + BOOT_ID)).exists():
        raise ValueError('same-owner second generation already consumed the retirement path')
    if hardware.command(['mmcli', '-m', '0', '--voice-list-calls']) != 'No calls were found':
        raise ValueError('active call owner exists')
    modem = hardware.modem()
    if modem['generic']['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none':
        raise ValueError('baseline automatic mode changed')
    records = json.loads((PROOF.parent / 'after.json').read_text())['records']
    if hardware.records() != records:
        raise ValueError('historical once-per-boot records changed')
    expected = {name: '0' for name in ('md_exceptions', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault',
                'at_tty_tx_cancelled_bytes', 'svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes',
                'svc_pm_noirq_count', 'md_src_lock_en', 'md_src_held', 'md_src_error', 'md_wake_try', 'at_rx_dump')}
    expected.update({'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_pm_preparing': 'N',
                     'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N', 'ccism_scp_supported': 'N'})
    if any(hardware.read(core.PARAMETERS / name) != value for name, value in expected.items()):
        raise ValueError('first-generation transport, source-clock or PM state changed')
    for name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if hardware.command(['systemctl', 'show', name, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    if (hardware.read('/sys/power/freeze_filesystems') != '0' or
            '[none]' not in hardware.read('/sys/power/pm_test').split() or
            hardware.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
            hardware.read('/sys/power/suspend_stats/success') != '0' or
            hardware.read('/sys/power/suspend_stats/fail') != '0'):
        raise ValueError('PM/RTC activity occurred')
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        target = Path('/mnt') / partition
        fields = hardware.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(target)]).split()
        if len(fields) != 2 or target.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV partition identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    for name, expected_hash in core.ASSETS.items():
        hardware.radio.protected(SOURCE / name)
        if core.digest(SOURCE / name) != expected_hash:
            raise ValueError('reviewed stop helper or second-generation runtime changed')
    if hardware.command(['modinfo', '-F', 'vermagic', str(SOURCE / 'pecm30-scp-stop.ko')]).split()[0] != os.uname().release:
        raise ValueError('stop helper kernel mismatch')
    if hardware.command(['modinfo', '-F', 'depends', str(SOURCE / 'pecm30-scp-stop.ko')]):
        raise ValueError('stop helper must have no owner dependency')
    if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
        raise ValueError('insufficient runtime evidence headroom')
    return {'owner': hardware.owner(), 'records': records, 'owners': owners, 'instance': INSTANCE}


def run(core, hardware, execute=False, base=BASE):
    before = preflight(core, hardware)
    if not execute:
        return {'state': 'voltage-sync-same-owner-repeat-preflight-passed', 'hardware_changed': False}
    with hardware.lock():
        if preflight(core, hardware) != before:
            raise ValueError('first-generation baseline changed before lock')
        evidence = base / ('same-owner-generation2-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'owner_instance': INSTANCE, 'owner_reloaded': False, 'data_enabled': False,
                  'SMS_sent': False, 'calls_placed': False, 'system_rebooted': False}
        core.save(evidence / 'before.json', hardware.snapshot())

        def step(name, action):
            if hardware.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            core.save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        def snapshot(name):
            core.save(evidence / (name + '.json'), hardware.snapshot())

        try:
            step('mask-MM', lambda: hardware.command(['systemctl', 'mask', '--runtime', 'ModemManager']))
            step('stop-control', lambda: hardware.command(['systemctl', 'stop', 'ModemManager', 'pecm30-gsm-mux'], timeout=40))
            hardware.quiescent()
            for name in ('pecm30_scp_sensor_event', 'pecm30_scp_logger', 'n_gsm'):
                step('drain-' + name, lambda name=name: hardware.command(['rmmod', name]))
                hardware.absent(name)
            if hardware.read('/sys/module/pecm30_md_loader/refcnt') != '0':
                raise ValueError('MD still has dependent clients')
            step('detach-MD', lambda: hardware.command(['rmmod', 'pecm30_md_loader']))
            hardware.absent('pecm30_md_loader')
            core.validate_owner(hardware.owner(), 'detached1')
            snapshot('detached-owner-retained')
            step('power-off-MD', lambda: hardware.command(
                ['insmod', str(core.RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
            core.verify_cold(hardware.registers())
            step('drop-power-off-client', lambda: hardware.command(['rmmod', 'pecm30_md_loader']))
            result = core.finish_detached(hardware, evidence, result, step, snapshot, before['records'])
            result['state'] = 'voltage-sync-same-owner-generation-2-registered-no-data'
            return result
        except BaseException as error:
            result.update(state='failed-no-automatic-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            core.save(evidence / 'result.json', result)
            (evidence / 'dmesg.log').write_text(hardware.command(['dmesg']))


def main():
    def interrupted(signum, frame):
        raise InterruptedError('same-owner recovery interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'owner_reloaded': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the registered voltage-sync first generation')
    core, continuation = load_tools()
    restore = continuation.load_original()
    result = run(core, continuation.hardware(core, restore), arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'modem'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
