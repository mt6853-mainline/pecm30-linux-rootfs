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
LIVE_HASH = '28669c461a5cb71f76b815e7d0e9625f38912410a307049e28161dfc8ed2b415'
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'


def load(name, path, expected=None):
    if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed deployment dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def require_query_readback(core, policy, utility, source=SOURCE):
    pid = utility.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
    feature_pattern = r'native feature REG_REPORT_MODE version ([0-9]{1,3}) on network DLCI3; no notification settings changed'
    mode_pattern = r'native EREG query mode ([0-9]) on network DLCI3; no notification settings changed'
    deadline = time.monotonic() + 5
    while True:
        journal = utility.command(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
        versions = set(re.findall(feature_pattern, journal))
        modes = set(re.findall(mode_pattern, journal))
        if len(versions) == 1 and len(modes) == 1 and int(next(iter(versions))) <= 255:
            break
        if time.monotonic() >= deadline:
            raise ValueError('registered modem is not proof of registration capabilities; feature and original EREG query logs absent')
        time.sleep(0.2)
    proof = source / ('upgrade-' + BOOT_ID) / 'registration-feature-observed.json'
    observation = {'MM_PID': pid, 'plugin_sha256': policy.PLUGIN_HASH, 'REG_REPORT_MODE_version': int(next(iter(versions))),
                   'native_EREG_mode': int(next(iter(modes))),
                   'notification_settings_changed': False, 'registration_alone_accepted': False}
    if proof.exists():
        if json.loads(proof.read_text()) != observation:
            raise ValueError('native CREG readback evidence changed')
    else:
        core.save(proof, observation)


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
    for unit, expected_pid in (('ModemManager', '46717'), ('pecm30-gsm-mux', '21362')):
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
    factory = load('reg_feature_live_factory', SOURCE / 'pecm30-ecreg-query-live.py', LIVE_HASH)
    core, device, pm, hardware = factory.hardware()
    policy = load('registration_feature_policy', SOURCE / 'build-pecm30-reg-feature.py')
    utility = load('creg_update_transaction', SOURCE / 'upgrade-pecm30-radio-plugin.py', UTILITY_HASH)
    device.radio.protected(SOURCE / 'build-pecm30-reg-feature.py')
    before = preflight(core, device, policy, utility)
    if not execute:
        return {'state': 'registration-feature-read-only-query-preflight-passed', 'hardware_changed': False}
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
    new_timer = old_timer + '-registration-feature-v8'

    def command(arguments, timeout=30):
        converted = [argument.replace(old_timer, new_timer) if argument in
                     ('--unit=' + old_timer, old_timer + '.timer') else argument for argument in arguments]
        return original_command(converted, timeout=timeout)

    utility.command = command
    original_wait = utility.wait_registered

    def wait_registered():
        modem = original_wait()
        if core.digest(utility.TARGET) == policy.PLUGIN_HASH:
            require_query_readback(core, policy, utility)
        return modem

    utility.wait_registered = wait_registered
    with device.lock():
        if preflight(core, device, policy, utility) != before:
            raise ValueError('native baseline changed before lock')
        try:
            return utility.upgrade(BOOT_ID, execute=True)
        finally:
            evidence = SOURCE / ('upgrade-' + BOOT_ID)
            if ((evidence / 'rolled-back.json').is_file() and
                    core.digest(core.RADIO / 'bundle.json') == policy.BASELINE_HASH and
                    core.digest(utility.TARGET) == factory.PLUGIN_HASH):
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
