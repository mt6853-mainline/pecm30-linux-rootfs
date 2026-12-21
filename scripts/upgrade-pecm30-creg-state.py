#!/usr/bin/env python3
"""Use the verified plugin transaction with the current second-lease and PM-lock guards."""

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
CORE_HASH = 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029'
CONTINUE_HASH = '1700c09d8546bce366436e5d5063ea2fa72e9ecd6a8d693a9a172a236903d210'
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'


def load(name, path, expected=None):
    if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed deployment dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def preflight(core, device, policy, utility):
    if device.radio.identity() != BOOT_ID or core.digest(core.RADIO / 'bundle.json') != policy.BASELINE_HASH:
        raise ValueError('only the verified second-lease baseline may prepare the CREG policy')
    core.validate_owner(device.owner(), 'online2')
    device.startup.resource_owner_status()
    device.radio.verify_bundle()
    if device.modem()['generic']['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none':
        raise ValueError('original automatic mode changed')
    device.radio.protected(SOURCE / 'bundle')
    candidate = device.radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    policy.validate_delta(device.radio.verify_bundle(), candidate)
    for name, expected in {'svc_pm_attempts': '5', 'svc_pm_suspends': '5', 'svc_pm_resumes': '5',
                            'svc_pm_noirq_count': '4', 'svc_irq_fault': '0', 'svc_pm_fault': '0',
                            'md_exceptions': '0', 'at_tty_tx_fault': '0', 'at_rx_dump': '0'}.items():
        if device.read(core.PARAMETERS / name) != expected:
            raise ValueError('recorded post-PM transport or trace state changed')
    if (device.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
            '[none]' not in device.read('/sys/power/pm_test').split()):
        raise ValueError('another PM or RTC owner exists')
    for unit, expected_pid in (('ModemManager', '21400'), ('pecm30-gsm-mux', '21362')):
        if device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != expected_pid:
            raise ValueError('original native process changed')
    for name in ('pecm30-gen2-passive-rx-5521', 'pecm30-voltage-PM-5521'):
        if device.command(['systemctl', 'show', name, '-p', 'MainPID', '--value']) != '0':
            raise ValueError('diagnostic controller is still live')
    if Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('another MM runtime mask owner exists')
    if shutil.disk_usage(core.RADIO).free < 128 * 1024 * 1024:
        raise ValueError('insufficient rollback/evidence headroom')
    return {'owner': device.owner(), 'records': device.records()}


def run(execute=False):
    core = load('creg_update_core', SOURCE / 'pecm30-md-recovery-once.py', CORE_HASH)
    continuation = load('creg_update_online_factory', SOURCE / 'pecm30-md-after-enospc.py', CONTINUE_HASH)
    policy = load('creg_update_policy', SOURCE / 'build-pecm30-creg-state.py')
    utility = load('creg_update_transaction', SOURCE / 'upgrade-pecm30-radio-plugin.py', UTILITY_HASH)
    device = continuation.hardware(core, continuation.load_original())
    device.radio.protected(SOURCE / 'build-pecm30-creg-state.py')
    before = preflight(core, device, policy, utility)
    if not execute:
        return {'state': 'CREG-state-only-plugin-preflight-passed', 'hardware_changed': False}
    original_guard = utility.guard
    accepted_manifests = {policy.BASELINE_HASH, core.digest(SOURCE / 'bundle/bundle.json')}

    def guard(radio, boot_id):
        original_guard(radio, boot_id)
        if boot_id != BOOT_ID or core.digest(core.RADIO / 'bundle.json') not in accepted_manifests:
            raise ValueError('unexpected deployment during plugin-only transaction')
        core.validate_owner(device.owner(), 'online2')
        if device.records() != before['records']:
            raise ValueError('original startup/BROM records changed')

    utility.guard = guard
    with device.lock():
        if preflight(core, device, policy, utility) != before:
            raise ValueError('native baseline changed before lock')
        return utility.upgrade(BOOT_ID, execute=True)


def main():
    def interrupted(signum, frame):
        raise InterruptedError('plugin-only update interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'MD_reset': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the verified second lease')
    print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
