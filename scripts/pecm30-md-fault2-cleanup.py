#!/usr/bin/env python3
"""Release only the sealed failed second lease; never start another modem generation."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
CORE_HASH = 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029'
FAILURE_HASH = 'aa0f722272dae2f30eb69c180eae57da8b96a5e5b23d622c699dd58674d29b78'
FAULT2 = {
    'available': 'Y', 'client_ready': 'N', 'clock_enables': '4095', 'fault_events': '1',
    'generation': '2', 'last_error': '-5', 'pinned': 'Y', 'rail_enables': '2', 'refcnt': '1',
    'release_attempted': 'N', 'released_generation': '1', 'source_awake': 'Y',
    'source_error': '0', 'source_pending': 'N', 'source_requests_off': '0',
    'source_requests_on': '0', 'source_touched': '7', 'source_users': '0', 'stage': '7',
}
RELEASED2 = {**FAULT2, **dict.fromkeys(('clock_enables', 'last_error', 'rail_enables', 'refcnt',
                                      'source_touched', 'stage'), '0'),
             'pinned': 'N', 'source_awake': 'N', 'released_generation': '2'}


def core_module():
    path = SOURCE / 'pecm30-md-recovery-once.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != CORE_HASH:
        raise ValueError('sealed recovery core changed')
    specification = importlib.util.spec_from_file_location('fault2_core', path)
    core = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(core)
    return core


def validate_owner(status, released=False):
    if status != (RELEASED2 if released else FAULT2):
        raise ValueError('not the recorded failed lease or its exact complete release')


def preflight(core, hardware):
    if hardware.radio.identity() != BOOT_ID:
        raise ValueError('wrong target or boot')
    hardware.radio.verify_bundle()
    hardware.radio.data_guard()
    hardware.startup.validate_reserved_memory()
    hardware.startup.BROM.verify_tee()
    validate_owner(hardware.owner())
    hardware.quiescent()
    hardware.absent('pecm30_md_loader', 'n_gsm', 'pecm30_dpmaif', 'pecm30_scp_probe',
                    'pecm30_scp_stop', 'pecm30_fastboot_handoff')
    for name in ('scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
        if hardware.read(Path('/sys/module') / name / 'initstate') != 'live':
            raise ValueError('failed generation SCP owner changed')
    hardware.startup.scp_ownership_status()
    hardware.startup.scp_logger_status()
    hardware.startup.scp_sensor_event_status()
    failure = core.BASE / ('after-prewrite-refusal-to-generation2-' + BOOT_ID) / 'result.json'
    hardware.radio.protected(failure)
    if core.digest(failure) != FAILURE_HASH:
        raise ValueError('failed generation evidence changed')
    for name in ('pecm30-md-recovery-5521-g2', 'pecm30-md-refusal-5521-g2'):
        if hardware.command(['systemctl', 'show', name, '-p', 'MainPID', '--value']) != '0':
            raise ValueError('old controller is still live')
    mask = Path('/run/systemd/system/ModemManager.service')
    hardware.radio.protected(mask.parent)
    if not mask.is_symlink() or mask.readlink() != Path('/dev/null'):
        raise ValueError('owned MM runtime mask changed')
    if core.digest(core.RUNTIME / 'cold-recovery-required') != core.COLD_MARKER_HASH:
        raise ValueError('native cold-recovery marker changed')
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        target = Path('/mnt') / partition
        fields = hardware.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(target)]).split()
        if len(fields) != 2 or target.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV partition identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    if (hardware.read('/sys/power/freeze_filesystems') != '0' or
            '[none]' not in hardware.read('/sys/power/pm_test').split() or
            hardware.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
            hardware.read('/sys/power/suspend_stats/success') != '0' or
            hardware.read('/sys/power/suspend_stats/fail') != '0'):
        raise ValueError('external PM activity occurred')
    for name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if hardware.command(['systemctl', 'show', name, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    helper = SOURCE / 'pecm30-scp-stop.ko'
    hardware.radio.protected(helper)
    if core.digest(helper) != core.ASSETS[helper.name]:
        raise ValueError('corrected stop helper changed')
    if hardware.command(['modinfo', '-F', 'vermagic', str(helper)]).split()[0] != os.uname().release:
        raise ValueError('helper kernel mismatch')
    if hardware.command(['modinfo', '-F', 'depends', str(helper)]):
        raise ValueError('helper must have no resource client dependency')
    return {'owner': hardware.owner(), 'records': hardware.records(), 'registers': hardware.registers()}


def run(core, hardware, execute=False, base=None):
    before = preflight(core, hardware)
    if not execute:
        return {'state': 'fault2-cleanup-preflight-passed', 'hardware_changed': False}
    with hardware.lock():
        if preflight(core, hardware) != before:
            raise ValueError('failed generation changed before lock')
        evidence = (base or core.BASE) / ('fault2-cleanup-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'new_generation_started': False, 'system_rebooted': False, 'data_enabled': False,
                  'SMS_sent': False, 'calls_placed': False, 'failure_sha256': FAILURE_HASH}
        core.save(evidence / 'before.json', hardware.snapshot())

        def step(name, action):
            if hardware.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            core.save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        try:
            for name in ('pecm30_scp_sensor_event', 'pecm30_scp_logger'):
                step('drain-' + name, lambda name=name: hardware.command(['rmmod', name]))
                hardware.absent(name)
            validate_owner(hardware.owner())
            step('power-off-failed-generation', lambda: hardware.command(
                ['insmod', str(core.RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
            core.verify_cold(hardware.registers())
            step('drop-power-off-client', lambda: hardware.command(['rmmod', 'pecm30_md_loader']))
            validate_owner(hardware.owner())
            step('assert-SCP-reset', lambda: hardware.command(['insmod', str(SOURCE / 'pecm30-scp-stop.ko'), 'prepare=1']))
            for name in ('stopped', 'cold_checked'):
                if hardware.read(Path('/sys/module/pecm30_scp_stop/parameters') / name) != 'Y':
                    raise ValueError('reset helper did not prove both cores stopped')
            core.verify_cold(hardware.registers())
            core.verify_scp_reset(hardware.registers())
            step('unmap-stopped-SCP', lambda: hardware.command(['rmmod', 'scp_pwr2']))
            step('drop-reset-helper', lambda: hardware.command(['rmmod', 'pecm30_scp_stop']))
            hardware.absent(*[name for name in core.MODULES if name != 'pecm30_md_resource_owner'])
            hardware.quiescent()
            validate_owner(hardware.owner())
            core.verify_cold(hardware.registers())
            core.verify_scp_reset(hardware.registers())
            core.save(evidence / 'before-release.json', hardware.snapshot())
            step('release-failed-generation-2', lambda: hardware.write(core.OWNER / 'parameters/release_generation', 2))
            validate_owner(hardware.owner(), released=True)
            core.save(evidence / 'released-owner-idle.json', hardware.snapshot())
            if hardware.records() != before['records']:
                raise ValueError('original startup records changed')
            result['state'] = 'failed-generation-2-released-owner-retained-idle'
            return result
        except BaseException as error:
            result.update(state='failed-no-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            core.save(evidence / 'result.json', result)
            (evidence / 'dmesg.log').write_text(hardware.command(['dmesg']))


def main():
    def interrupted(signum, frame):
        raise InterruptedError('cleanup interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'new_generation_started': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed failed generation')
    core = core_module()
    print(json.dumps(run(core, core.Hardware(), arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
