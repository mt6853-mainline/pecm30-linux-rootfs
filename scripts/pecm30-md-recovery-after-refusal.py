#!/usr/bin/env python3
"""Continue only the sealed pre-write SCP alias refusal; never replay shutdown or the failed job."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path(__file__).resolve().parent
CORE = SOURCE / 'pecm30-md-recovery-once.py'
CORE_HASH = 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029'
OBSERVATION = Path('/var/lib/pecm30-md-recovery-20261210/observed-refusal-v1.json')
OBSERVATION_HASH = '00ba5498207ea004141114e804eeb046daacf6a0dfaad98e83f4cc39463f9037'
FAILED_HASH = '6033b367665114396ce7b874d74512b2c8447634c73177c8c72a283688fa3012'
ORIGINAL_HASH = '97b7dfffbad8e9895af92ea955e47408c14cb4585cf9d509ac64941d185832a0'
OLD_STOP_HASH = '4bdcb257dd4d713de99833cde956bbe82d322767b7baab15a8ac436dfb34c7d5'


def core_module(path=CORE):
    if hashlib.sha256(path.read_bytes()).hexdigest() != CORE_HASH:
        raise ValueError('reviewed recovery core changed')
    specification = importlib.util.spec_from_file_location('refusal_recovery_core', path)
    core = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(core)
    return core


def validate_refusal(core, result, observed, lines, owner, records, registers):
    if (result['state'] != 'failed-no-automatic-retry-resources-retained-as-observed' or
            result['completed'][-1] != 'drop-power-off-client' or
            'assert-SCP-reset' in result['completed'] or 'release-generation-1' in result['completed'] or
            observed['failed_result_sha256'] != FAILED_HASH):
        raise ValueError('refusal was not at the unchanged pre-write gate')
    if len(lines) != 1 or lines[0] != observed['stop_refusal'] or 'ret=-16 MD-cold=1 dual-core-reset=0' not in lines[0]:
        raise ValueError('the original helper may have issued a reset')
    core.validate_owner(owner, 'detached1')
    if owner != observed['owner'] or records != observed['records']:
        raise ValueError('retained resource lease or original startup records changed')
    core.verify_cold(registers)
    for base in (0x10730000, 0x10740000):
        for offset in (0, 4):
            key = hex(base + offset)
            if registers[key] != observed['registers'][key]:
                raise ValueError('SCP reset state changed after the proven no-write refusal')


def preflight(core, hardware):
    if hardware.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != core.MANIFEST_HASH:
        raise ValueError('wrong target or running bundle')
    hardware.radio.verify_bundle()
    hardware.radio.data_guard()
    hardware.startup.validate_reserved_memory()
    hardware.startup.BROM.verify_tee()
    core.validate_owner(hardware.owner(), 'detached1')
    hardware.quiescent()
    hardware.absent('pecm30_md_loader', 'pecm30_scp_stop', 'pecm30_scp_logger', 'pecm30_scp_sensor_event',
                    'n_gsm', 'pecm30_dpmaif', 'pecm30_scp_probe', 'pecm30_fastboot_handoff')
    if hardware.read('/sys/module/scp_pwr2/initstate') != 'live':
        raise ValueError('original SCP mapping owner is no longer live')
    for name in ('released', 'ap_owns_imu', 'sensor_policy_ready', 'sensor_template_used'):
        if hardware.read(Path('/sys/module/scp_pwr2/parameters') / name) != 'Y':
            raise ValueError('original SCP state changed')
    failed = core.BASE / ('generation-1-to-2-' + BOOT_ID)
    for path, expected in ((OBSERVATION, OBSERVATION_HASH), (failed / 'result.json', FAILED_HASH),
                           (core.BASE / 'package-v3/pecm30-md-recovery-once.py', ORIGINAL_HASH),
                           (core.BASE / 'package-v3/pecm30-scp-stop.ko', OLD_STOP_HASH)):
        hardware.radio.protected(path)
        if core.digest(path) != expected:
            raise ValueError('original refusal evidence changed')
    observed = json.loads(OBSERVATION.read_text())
    result = json.loads((failed / 'result.json').read_text())
    if core.digest(failed / 'dmesg.log') != observed['failed_dmesg_sha256']:
        raise ValueError('original refusal log changed')
    lines = [line for line in (failed / 'dmesg.log').read_text().splitlines() if 'pecm30-scp-stop:' in line]
    registers = hardware.registers()
    validate_refusal(core, result, observed, lines, hardware.owner(), hardware.records(), registers)
    mask = Path('/run/systemd/system/ModemManager.service')
    hardware.radio.protected(mask.parent)
    if not mask.is_symlink() or mask.readlink() != Path('/dev/null'):
        raise ValueError('the original owned runtime MM mask is absent')
    if core.digest(core.RUNTIME / 'cold-recovery-required') != core.COLD_MARKER_HASH:
        raise ValueError('the original native cold-recovery marker changed')
    for unit in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if hardware.command(['systemctl', 'show', unit, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    if (hardware.read('/sys/power/freeze_filesystems') != '0' or
            '[none]' not in hardware.read('/sys/power/pm_test').split() or
            hardware.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
            hardware.read('/sys/power/suspend_stats/success') != '0' or
            hardware.read('/sys/power/suspend_stats/fail') != '0'):
        raise ValueError('external PM or RTC activity occurred')
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        target = Path('/mnt') / partition
        fields = hardware.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(target)]).split()
        if len(fields) != 2 or target.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV mount identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    for name, expected in core.ASSETS.items():
        hardware.radio.protected(SOURCE / name)
        if core.digest(SOURCE / name) != expected:
            raise ValueError('reviewed corrected asset changed')
    if hardware.command(['modinfo', '-F', 'vermagic', str(SOURCE / 'pecm30-scp-stop.ko')]).split()[0] != os.uname().release:
        raise ValueError('corrected helper kernel mismatch')
    if hardware.command(['modinfo', '-F', 'depends', str(SOURCE / 'pecm30-scp-stop.ko')]):
        raise ValueError('corrected helper must not hold a resource client')
    if hardware.command(['systemctl', 'show', 'pecm30-md-recovery-5521-g2', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('the original controller is still running')
    return {'owner': hardware.owner(), 'records': hardware.records(), 'registers': registers,
            'refusal_sha256': OBSERVATION_HASH, 'failed_result_sha256': FAILED_HASH}


def run(core, hardware, execute=False, base=None):
    before = preflight(core, hardware)
    if not execute:
        return {'state': 'corrected-prewrite-refusal-preflight-passed', 'hardware_changed': False}
    with hardware.lock():
        if preflight(core, hardware) != before:
            raise ValueError('retained state changed before acquiring the recovery lock')
        base = base or core.BASE
        hardware.radio.protected(base)
        evidence = base / ('after-prewrite-refusal-to-generation2-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'continuation_of_failed_result': FAILED_HASH, 'original_shutdown_replayed': False,
                  'data_enabled': False, 'SMS_sent': False, 'calls_placed': False, 'system_rebooted': False}
        core.save(evidence / 'before.json', before)

        def step(name, action):
            if hardware.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            core.save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        def snapshot(name):
            core.save(evidence / (name + '.json'), hardware.snapshot())

        try:
            return core.finish_detached(hardware, evidence, result, step, snapshot, before['records'])
        except BaseException as error:
            result.update(state='failed-no-automatic-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            core.save(evidence / 'result.json', result)
            try:
                (evidence / 'dmesg.log').write_text(hardware.command(['dmesg']))
            except Exception as error:
                core.save(evidence / 'capture-error.json', {'error': str(error)})


def main():
    def interrupted(signum, frame):
        raise InterruptedError('recovery continuation interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'original_shutdown_replayed': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the retained failed boot')
    core = core_module()
    result = run(core, core.Hardware(), arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'modem'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
