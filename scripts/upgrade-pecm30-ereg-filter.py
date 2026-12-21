#!/usr/bin/env python3
"""Use the verified plugin transaction with the current second-lease and PM-lock guards."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import signal
import time


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
LIVE_HASH = '74e88bf2fd4a159fdeed169f93867aa588921e617de054e22bd1641633eebec9'
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'


def load(name, path, expected=None):
    if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed deployment dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def require_policy_readback(core, policy, utility, source=SOURCE):
    pid = utility.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
    feature = 'native EREG feature gate REG_REPORT_MODE version 5 on network DLCI3'
    capability = r'native EREG advertised mask 0x([0-9a-f]+) selects mode ([59]) on network DLCI3'
    lease = r'native EREG lease requested original mode 0 target ([59]) on network DLCI3'
    verified = r'native EREG policy readback mode ([59]) on network DLCI3; EPS policy unchanged'
    deadline = time.monotonic() + 5
    while True:
        journal = utility.command(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
        capabilities = re.findall(capability, journal)
        leases = re.findall(lease, journal)
        readbacks = re.findall(verified, journal)
        if feature in journal and capabilities and leases and readbacks:
            mask, mode = int(capabilities[-1][0], 16), int(capabilities[-1][1])
            preferred = 9 if mask & (1 << 9) else 5 if mask & (1 << 5) else None
            if (mask & 1 and mode == preferred and str(mode) == leases[-1] == readbacks[-1] and
                    journal.rfind('native EREG policy readback') > journal.rfind('native EREG lease requested')):
                break
        if time.monotonic() >= deadline:
            raise ValueError('registered modem is not proof of advertised EREG policy and actual owned readback')
        time.sleep(0.2)
    proof = source / ('upgrade-' + BOOT_ID) / 'EREG-policy-observed.json'
    observation = {'MM_PID': pid, 'plugin_sha256': policy.PLUGIN_HASH, 'native_EREG_mode': mode,
                   'REG_REPORT_MODE_version': 5, 'advertised_modes_mask': mask, 'original_EREG_mode': 0,
                   'native_disable_restore_required': True, 'registration_alone_accepted': False}
    if proof.exists():
        if json.loads(proof.read_text()) != observation:
            raise ValueError('native EREG policy evidence changed')
    else:
        core.save(proof, observation)


def require_native_restoration(core, utility, pid, source=SOURCE):
    if pid == '0':
        raise ValueError('native MM already absent; EREG restoration is unproved')
    lease = 'native EREG lease requested original mode 0 target '
    restored = 'native EREG original mode 0 restored on network DLCI3'
    deadline = time.monotonic() + 5
    while True:
        journal = utility(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
        if lease not in journal or journal.find(restored, journal.rfind(lease)) >= 0:
            break
        if time.monotonic() >= deadline:
            raise ValueError('refusing plugin replacement without native EREG original-mode restoration')
        time.sleep(0.2)
    path = source / ('upgrade-' + BOOT_ID) / ('MM-stop-restoration-' + pid + '.json')
    if not path.exists():
        core.save(path, {'MM_PID': pid, 'lease_requested': lease in journal, 'native_original_mode_restored': lease in journal})


def transaction_arguments(arguments, old_timer, new_timer, source=SOURCE):
    converted = [argument.replace(old_timer, new_timer) if argument in
                 ('--unit=' + old_timer, old_timer + '.timer') else argument for argument in arguments]
    if '--rollback' in converted:
        converted = [str(source / 'upgrade-pecm30-ereg-filter.py') if argument == str(source / 'upgrade-pecm30-radio-plugin.py')
                     else argument for argument in converted]
    return converted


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
    for unit, expected_pid in (('ModemManager', '50720'), ('pecm30-gsm-mux', '21362')):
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


def run(execute=False, rollback_only=False):
    factory = load('ereg_filter_live_factory', SOURCE / 'pecm30-reg-feature-live.py', LIVE_HASH)
    policy = load('ereg_filter_policy', SOURCE / 'build-pecm30-ereg-filter.py')
    original_plugin_hash = factory.PLUGIN_HASH
    if rollback_only:
        installed = hashlib.sha256(Path('/var/lib/pecm30-radio-startup/bundle.json').read_bytes()).hexdigest()
        candidate = hashlib.sha256((SOURCE / 'bundle/bundle.json').read_bytes()).hexdigest()
        if installed == candidate:
            factory.MANIFEST_HASH, factory.PLUGIN_HASH = candidate, policy.PLUGIN_HASH
        elif installed != policy.BASELINE_HASH:
            raise ValueError('rollback target is neither the exact original nor this candidate')
    core, device, pm, hardware = factory.hardware()
    utility = load('creg_update_transaction', SOURCE / 'upgrade-pecm30-radio-plugin.py', UTILITY_HASH)
    device.radio.protected(SOURCE / 'build-pecm30-ereg-filter.py')
    before = {'records': device.records()} if rollback_only else preflight(core, device, policy, utility)
    if not execute and not rollback_only:
        return {'state': 'EREG-owned-filter-preflight-passed', 'hardware_changed': False}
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
    original_command = utility.command
    old_timer = 'pecm30-plugin-update-rollback-' + BOOT_ID[:8]
    new_timer = old_timer + '-ereg-filter-v11'

    def command(arguments, timeout=30):
        converted = transaction_arguments(arguments, old_timer, new_timer)
        restoring = converted == ['systemctl', 'stop', 'ModemManager'] and core.digest(utility.TARGET) == policy.PLUGIN_HASH
        pid = original_command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) if restoring else None
        result = original_command(converted, timeout=timeout)
        if restoring:
            require_native_restoration(core, original_command, pid)
        return result

    utility.command = command
    original_wait = utility.wait_registered

    def wait_registered():
        modem = original_wait()
        if core.digest(utility.TARGET) == policy.PLUGIN_HASH:
            require_policy_readback(core, policy, utility)
        return modem

    utility.wait_registered = wait_registered
    with device.lock():
        if not rollback_only and preflight(core, device, policy, utility) != before:
            raise ValueError('native baseline changed before lock')
        try:
            if rollback_only:
                utility.rollback(device.radio, BOOT_ID)
                return {'state': 'EREG-native-restoration-and-plugin-rollback-completed'}
            return utility.upgrade(BOOT_ID, execute=True)
        finally:
            evidence = SOURCE / ('upgrade-' + BOOT_ID)
            if ((evidence / 'rolled-back.json').is_file() and
                    core.digest(core.RADIO / 'bundle.json') == policy.BASELINE_HASH and
                    core.digest(utility.TARGET) == original_plugin_hash):
                device.radio.verify_bundle()
                core.validate_owner(device.owner(), 'online2')
                original_wait()
                original_command(['systemctl', 'stop', new_timer + '.timer'])


def main():
    def interrupted(signum, frame):
        raise InterruptedError('plugin-only update interrupted by signal ' + str(signum))

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only or arguments.rollback):
        print(json.dumps({'hardware_access': False, 'MD_reset': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the verified second lease')
    print(json.dumps(run(arguments.execute, arguments.rollback), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
