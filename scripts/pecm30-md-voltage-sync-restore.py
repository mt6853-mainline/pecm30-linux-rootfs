#!/usr/bin/env python3
"""Install the reviewed full bundle and start a new explicitly recorded owner instance once."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a'
CLEANUP_RESULT_HASH = '7b4f46fdf3207a51749ae218abd4364798860c66832cd2da7df7af8fc39be8aa'
TOOLS = {
    'pecm30-md-recovery-once.py': 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029',
    'pecm30-md-fault2-cleanup.py': 'd6bba2ecfb86934339927af4c1d0fe6a0944e9c57e75bc390b9578d4219693db',
    'build-pecm30-md-voltage-sync.py': '99b01f54ac2d4bf2ac9f5d01f2160e167dd49c55d9a9d9242bb925bccbb02933',
    'upgrade-pecm30-radio-boundaries.py': 'e6a536a92c63da9c9b591a2f8d6c7e3b07c3d2f36559568b971cf7feeacae8a9',
}


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def tools():
    import hashlib

    for name, expected in TOOLS.items():
        if hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() != expected:
            raise ValueError('reviewed restore tool changed: ' + name)
    core = load('voltage_restore_core', SOURCE / 'pecm30-md-recovery-once.py')
    cleanup = load('voltage_restore_cleanup', SOURCE / 'pecm30-md-fault2-cleanup.py')
    package = load('voltage_restore_package', SOURCE / 'build-pecm30-md-voltage-sync.py')
    exchange = load('voltage_restore_exchange', SOURCE / 'upgrade-pecm30-radio-boundaries.py')
    return core, cleanup, package, exchange


def storage_guard(source, target):
    required = sum(path.stat().st_size for path in source.rglob('*') if path.is_file()) + 64 * 1024 * 1024
    if shutil.disk_usage(target).free < required:
        raise ValueError('insufficient filesystem headroom for full bundle backup and runtime evidence')


def preflight(core, cleanup, package, hardware):
    if hardware.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != core.MANIFEST_HASH:
        raise ValueError('wrong boot or accepted bundle')
    hardware.radio.verify_bundle()
    hardware.radio.data_guard()
    cleanup.validate_owner(hardware.owner(), released=True)
    hardware.quiescent()
    hardware.absent(*[name for name in core.MODULES if name != 'pecm30_md_resource_owner'], 'pecm30_fastboot_handoff')
    core.verify_cold(hardware.registers())
    core.verify_scp_reset(hardware.registers())
    hardware.startup.validate_reserved_memory()
    hardware.startup.BROM.verify_tee()
    storage_guard(core.RADIO, core.BASE)
    cleanup_result = core.BASE / ('fault2-cleanup-' + BOOT_ID) / 'result.json'
    hardware.radio.protected(cleanup_result)
    if core.digest(cleanup_result) != CLEANUP_RESULT_HASH:
        raise ValueError('real complete release evidence changed')
    old_records = json.loads((cleanup_result.parent / 'released-owner-idle.json').read_text())['records']
    if hardware.records() != old_records:
        raise ValueError('historical startup records changed')
    mask = Path('/run/systemd/system/ModemManager.service')
    if not mask.is_symlink() or mask.readlink() != Path('/dev/null'):
        raise ValueError('owned MM runtime mask changed')
    if core.digest(core.RUNTIME / 'cold-recovery-required') != core.COLD_MARKER_HASH:
        raise ValueError('native cold marker changed')
    for name in ('pecm30-radio-start', 'pecm30-md-fault2-cleanup-5521'):
        fields = dict(line.split('=', 1) for line in hardware.command(
            ['systemctl', 'show', name, '-p', 'MainPID', '-p', 'Result']).splitlines())
        if fields != {'MainPID': '0', 'Result': 'success'}:
            raise ValueError('old controller or startup is not successfully terminal')
    for name in TOOLS:
        hardware.radio.protected(SOURCE / name)
    candidate = SOURCE / 'bundle'
    hardware.radio.protected(candidate)
    if core.digest(candidate / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('candidate full manifest changed')
    current = hardware.radio.verify_bundle()
    reviewed = hardware.radio.verify_bundle(candidate)
    package.validate_delta(current, reviewed, json.loads((core.RADIO / 'assets/pins.json').read_text()),
                           json.loads((candidate / 'assets/pins.json').read_text()))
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
        raise ValueError('PM or RTC activity occurred')
    for name in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if hardware.command(['systemctl', 'show', name, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    return {'owner': hardware.owner(), 'records': old_records, 'registers': hardware.registers()}


def install(core, package, exchange, hardware, evidence):
    previous = evidence / 'previous-bundle'
    shutil.copytree(core.RADIO, previous)
    for name in (package.OWNER_NAME, 'assets/pins.json', 'bundle.json'):
        shutil.copyfile(SOURCE / 'bundle' / name, previous / name)
    hardware.radio.verify_bundle(previous)
    if core.digest(previous / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('prepared full bundle changed')
    os.sync()
    exchange.exchange(core.RADIO, previous)
    hardware.radio.verify_bundle()
    if core.digest(previous / 'bundle.json') != core.MANIFEST_HASH or core.digest(core.RADIO / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('complete bundle exchange not proven')
    core.save(evidence / 'bundle-exchanged.json', {'old_manifest': core.MANIFEST_HASH,
              'new_manifest': MANIFEST_HASH, 'previous_bundle': str(previous)})


def start_runtime(core, hardware, evidence):
    hardware.absent(*core.MODULES)
    core.verify_cold(hardware.registers())
    core.verify_scp_reset(hardware.registers())
    arguments = ['sh', str(core.RADIO / 'assets/pecm30-md-runtime-test'),
                 str(core.RADIO / 'assets/pecm30-md-loader.ko'), str(evidence / 'runtime'),
                 '--cold-scp', str(core.RADIO / 'assets/pecm30-scp-probe.ko'), str(core.RADIO / 'assets'),
                 '--ap-owned-imu', '--scp-logger', '--scp-sensor-events']
    with (evidence / 'runtime.log').open('x') as output:
        hardware.startup.run_runtime(arguments, output)
    core.validate_owner(hardware.owner(), 'online1')
    hardware.startup.resource_owner_status()


def retire_marker(core, hardware, evidence):
    core.validate_owner(hardware.owner(), 'online1')
    hardware.quiescent()
    marker = core.RUNTIME / 'cold-recovery-required'
    if core.digest(marker) != core.COLD_MARKER_HASH:
        raise ValueError('the owned cold marker changed')
    retired = core.RUNTIME / ('retired-before-voltage-sync-' + BOOT_ID)
    if retired.exists():
        raise FileExistsError('marker already retired')
    with (evidence / 'original-cold-recovery-required').open('xb') as output:
        output.write(marker.read_bytes())
        output.flush()
        os.fsync(output.fileno())
    os.rename(marker, retired)


def wait_registered(core, hardware):
    deadline = time.monotonic() + 180
    while True:
        core.validate_owner(hardware.owner(), 'online1')
        for name in ('md_exceptions', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault'):
            if hardware.read(core.PARAMETERS / name) != '0':
                raise ValueError('new owner instance transport failed')
        try:
            modem = hardware.modem()
            if hardware.command(['systemctl', 'show', 'pecm30-radio-ready', '-p', 'ActiveState', '--value']) == 'active':
                return modem
        except (ValueError, subprocess.SubprocessError):
            if time.monotonic() >= deadline:
                raise
        if time.monotonic() >= deadline:
            raise TimeoutError('new owner registration not observed')
        time.sleep(2)


def run(core, cleanup, package, exchange, hardware, execute=False, base=None):
    before = preflight(core, cleanup, package, hardware)
    if not execute:
        return {'state': 'voltage-sync-restore-preflight-passed', 'hardware_changed': False}
    with hardware.lock():
        if preflight(core, cleanup, package, hardware) != before:
            raise ValueError('released baseline changed before lock')
        evidence = (base or Path('/var/lib/pecm30-md-voltage-sync-20261210')) / ('new-owner-instance-' + BOOT_ID)
        evidence.mkdir(mode=0o700)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'owner_instance': 'voltage-sync-v1-' + BOOT_ID, 'previous_owner_last_generation': 2,
                  'new_owner_first_generation': 1, 'system_rebooted': False, 'data_enabled': False,
                  'SMS_sent': False, 'calls_placed': False, 'same_owner_second_generation_verified': False}
        core.save(evidence / 'before.json', hardware.snapshot())

        def step(name, action):
            if hardware.radio.identity() != BOOT_ID:
                raise ValueError('boot changed before ' + name)
            core.save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            result['completed'].append(name)

        try:
            step('install-full-reviewed-bundle', lambda: install(core, package, exchange, hardware, evidence))
            cleanup.validate_owner(hardware.owner(), released=True)
            core.verify_cold(hardware.registers())
            core.verify_scp_reset(hardware.registers())
            step('unload-fully-released-old-owner', lambda: hardware.command(['rmmod', 'pecm30_md_resource_owner']))
            hardware.absent(*core.MODULES)
            core.save(evidence / 'old-owner-instance-ended.json', {'previous_last_generation': 2,
                      'released_generation': 2, 'previous_owner_absent': True})
            step('start-new-owner-instance-generation-1', lambda: start_runtime(core, hardware, evidence))
            core.save(evidence / 'new-HS2-and-AT.json', hardware.snapshot())
            step('retire-old-cold-marker-after-real-HS2', lambda: retire_marker(core, hardware, evidence))
            step('load-native-mux', lambda: hardware.command(['insmod', str(core.RADIO / 'n_gsm.ko')]))
            step('unmask-owned-MM', lambda: hardware.command(['systemctl', 'unmask', '--runtime', 'ModemManager']))
            step('start-native-mux', lambda: hardware.command(['systemctl', 'start', 'pecm30-gsm-mux'], timeout=40))
            step('start-MM', lambda: hardware.command(['systemctl', 'start', 'ModemManager'], timeout=40))
            result['modem'] = wait_registered(core, hardware)
            hardware.radio.verify_bundle()
            if hardware.records() != before['records']:
                raise ValueError('historical once-per-boot records changed')
            core.save(evidence / 'after.json', hardware.snapshot())
            result['state'] = 'new-owner-instance-first-generation-registered-no-data'
            return result
        except BaseException as error:
            result.update(state='failed-no-automatic-retry-resources-retained-as-observed', error=str(error))
            raise
        finally:
            core.save(evidence / 'result.json', result)
            (evidence / 'dmesg.log').write_text(hardware.command(['dmesg']))


def main():
    def interrupted(signum, frame):
        raise InterruptedError('restore interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'new_owner_instance_started': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the released baseline')
    core, cleanup, package, exchange = tools()
    result = run(core, cleanup, package, exchange, core.Hardware(), arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'modem'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
