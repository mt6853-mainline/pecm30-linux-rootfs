#!/usr/bin/env python3
"""Install a durable native lease with verified restoration before either plugin replacement."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import stat


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'
NATIVE_HASH = 'f70c946757b3f640391927d7d786875f81f975fce52853a534f0604e932d5497'
FACTORY_HASH = '850394957a1fda76c2e3317b7701953474f07a705743faa7907f7e6024d3f229'
LEASE = Path('/run/pecm30-ereg')


def load(name, path, expected=None):
    if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen lease deployment dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def require_durable_lease(device, pid, directory=LEASE):
    metadata = directory.lstat()
    if metadata.st_uid or not stat.S_ISDIR(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError('native lease directory is unprotected')
    for name in ('lease', 'lock'):
        metadata = (directory / name).lstat()
        if (metadata.st_uid or not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600 or
                metadata.st_nlink != 1 or metadata.st_size > 1024):
            raise ValueError('native lease asset is unprotected')
    start = Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19]
    owner_inode = Path('/sys/module/pecm30_md_resource_owner').stat().st_ino
    md_inode = Path('/sys/module/pecm30_md_loader').stat().st_ino
    binding = f'{BOOT_ID}:PECM30TEST000001:{owner_inode}:{md_inode}:{device.owner()["generation"]}'
    expected = f'PECM30-EREG1\n{binding}\n{pid}\n{start}\n0\n5\n'
    if (directory / 'lease').read_bytes() != expected.encode('ascii'):
        raise ValueError('native lease does not match actual boot/target/incarnation/generation/MM')
    owned = set()
    for descriptor in Path('/proc', pid, 'fd').iterdir():
        try:
            owned.add(str(descriptor.readlink()))
        except FileNotFoundError:
            pass
    if str(directory / 'lock') not in owned:
        raise ValueError('native MM does not retain the lease lock descriptor')
    descriptor = os.open(directory / 'lock', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'MM_PID': pid, 'binding': binding, 'original': 0, 'target': 5, 'exclusive_lock_held': True}
        raise ValueError('native lease lock is not actually held')
    finally:
        os.close(descriptor)


def preflight(core, device, reader, policy):
    if core.digest(core.RADIO / 'bundle.json') != policy.BASELINE_HASH:
        raise ValueError('durable lease may only replace the accepted V11 baseline')
    before = reader.snapshot()
    owners = before['invariants']['owners']
    if (owners['ModemManager']['MainPID'] != '56394' or owners['pecm30-gsm-mux']['MainPID'] != '21362' or
            before['parameters']['svc_pm_attempts'] != '10' or before['stats']['success'] != '10'):
        raise ValueError('accepted post-RTC process or PM baseline changed')
    if (LEASE / 'lease').exists() or LEASE.is_symlink():
        raise ValueError('another durable lease already exists')
    if Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('another MM runtime mask owner exists')
    device.radio.protected(SOURCE / 'bundle')
    policy.validate_delta(device.radio.verify_bundle(),
                          device.radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install'))
    if shutil.disk_usage(core.RADIO).free < 128 * 1024 * 1024:
        raise ValueError('insufficient rollback/evidence headroom')
    return before


def run(execute=False, rollback_only=False):
    factory = load('ereg_lease_live_factory', SOURCE / 'pecm30-ereg-filter-live.py', FACTORY_HASH)
    policy = load('ereg_lease_policy', SOURCE / 'build-pecm30-ereg-lease.py')
    native = load('ereg_lease_native_evidence', SOURCE / 'upgrade-pecm30-ereg-filter.py', NATIVE_HASH)
    utility = load('ereg_lease_transaction', SOURCE / 'upgrade-pecm30-radio-plugin.py', UTILITY_HASH)
    candidate = hashlib.sha256((SOURCE / 'bundle/bundle.json').read_bytes()).hexdigest()
    if rollback_only:
        installed = hashlib.sha256(Path('/var/lib/pecm30-radio-startup/bundle.json').read_bytes()).hexdigest()
        if installed == candidate:
            factory.MANIFEST_HASH, factory.PLUGIN_HASH = candidate, policy.PLUGIN_HASH
        elif installed != policy.BASELINE_HASH:
            raise ValueError('rollback target is neither exact V11 nor this V12 candidate')
    core, device, pm, reader = factory.hardware()
    before = reader.snapshot() if rollback_only else preflight(core, device, reader, policy)
    if not execute and not rollback_only:
        return {'state': 'durable-EREG-lease-preflight-passed', 'hardware_changed': False}
    original_guard = utility.guard

    def guard(radio, boot_id):
        original_guard(radio, boot_id)
        if boot_id != BOOT_ID or core.digest(core.RADIO / 'bundle.json') not in (policy.BASELINE_HASH, candidate):
            raise ValueError('unrecognized lease transaction boot or deployment')
        core.validate_owner(device.owner(), 'online2')
        device.startup.resource_owner_status()
        if device.records() != before['invariants']['records']:
            raise ValueError('MD startup/BROM records changed')
        for name, expected in {'svc_pm_attempts': '10', 'svc_pm_resumes': '10', 'svc_pm_noirq_count': '8',
                               'svc_pm_fault': '0', 'svc_irq_fault': '0', 'at_rx_dump': '0'}.items():
            if device.read(core.PARAMETERS / name) != expected:
                raise ValueError('another PM, trace or fault owner changed the baseline')

    utility.guard = guard
    original_command = utility.command
    old_timer = 'pecm30-plugin-update-rollback-' + BOOT_ID[:8]
    new_timer = old_timer + '-ereg-lease-v12'

    def command(arguments, timeout=30):
        converted = native.transaction_arguments(arguments, old_timer, new_timer, SOURCE)
        converted = [str(SOURCE / 'upgrade-pecm30-ereg-lease.py') if argument ==
                     str(SOURCE / 'upgrade-pecm30-ereg-filter.py') else argument for argument in converted]
        stopping = converted == ['systemctl', 'stop', 'ModemManager']
        pid = original_command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) if stopping else None
        result = original_command(converted, timeout=timeout)
        if stopping:
            native.require_native_restoration(core, original_command, pid, SOURCE)
            if (LEASE / 'lease').exists():
                raise ValueError('refusing replacement while a durable EREG lease remains')
        return result

    utility.command = command
    original_wait = utility.wait_registered

    def wait_registered():
        modem = original_wait()
        if core.digest(utility.TARGET) == policy.PLUGIN_HASH:
            native.require_policy_readback(core, policy, utility, SOURCE)
            pid = original_command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
            core.save(SOURCE / ('upgrade-' + BOOT_ID) / 'durable-lease-observed.json', require_durable_lease(device, pid))
        return modem

    utility.wait_registered = wait_registered
    with device.lock():
        if not rollback_only and preflight(core, device, reader, policy)['invariants'] != before['invariants']:
            raise ValueError('accepted native baseline changed before lock')
        try:
            if rollback_only:
                utility.rollback(device.radio, BOOT_ID)
                return {'state': 'durable-lease-restored-and-plugin-rollback-completed'}
            return utility.upgrade(BOOT_ID, execute=True)
        finally:
            evidence = SOURCE / ('upgrade-' + BOOT_ID)
            if (evidence / 'rolled-back.json').is_file() and core.digest(core.RADIO / 'bundle.json') == policy.BASELINE_HASH:
                device.radio.verify_bundle()
                original_wait()
                original_command(['systemctl', 'stop', new_timer + '.timer'])


def main():
    def interrupted(signum, frame):
        raise InterruptedError('durable lease transaction interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.rollback)):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the accepted V11 boot')
    print(json.dumps(run(arguments.execute, arguments.rollback), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
