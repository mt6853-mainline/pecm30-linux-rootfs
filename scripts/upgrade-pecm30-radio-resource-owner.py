#!/usr/bin/env python3
"""Prepare the complete persistent-owner trial atomically; never reload live owners."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
BOOT_ID = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f'
BASELINE_HASH = '2cb1f81239a7cd72bddb380f2338cc9403fdda0fe9ca06791f30b8ec8e5ed220'
RADIO_HASH = '8e44f83036b304765f0f54ba408037476b07da9a644d7e30bd408c4e78f2552b'
PM_LOCK = Path('/var/lib/pecm30-radio-pm-test-20261210') / BOOT_ID / 'test.lock'
PROFILE = {'persistent_md_owner': 'atf-witness-ready-v2',
           'scp_mapping_cleanup': 'idempotent-mapping-unwind-v1'}
REPLACEMENTS = {
    'assets/pecm30-md-loader.ko': 'fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a',
    'assets/pecm30-md-resource-owner.ko': '00abea5f1baa3e2e543ba0c679741ec0ec64aeb64bec059087e78ddc71cbfb15',
    'assets/scp-pwr2.ko': '725cbce86a2625449d243739a7d855172108207ea44eb4709d301c3c8cf158b8',
    'assets/pecm30-md-runtime-test': '749ea79921c138ce9019c74a8ddeda38b0fe925771bc5eb24efc698ddc071ac3',
    'assets/pecm30-md-stage-start.py': '570a2edc1cfbd75a313242a5d0cef60e27fdd5b4219be8b9ef67c1b94501066b',
    'pecm30-radio-boot.py': '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d',
}
ADDED = {'assets/pecm30-md-resource-owner.ko'}
CHANGED = (set(REPLACEMENTS) - ADDED) | {'assets/pins.json'}
UTILITIES = {'upgrade-pecm30-radio-plugin.py': '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051',
             'upgrade-pecm30-radio-boundaries.py': 'e6a536a92c63da9c9b591a2f8d6c7e3b07c3d2f36559568b971cf7feeacae8a9'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def load_radio():
    path = SOURCE / 'accepted-radio-boot.py'
    if digest(path) != RADIO_HASH:
        raise ValueError('accepted verifier changed')
    radio = load('owner_baseline_radio', path)
    radio.protected(path)
    return radio


def load_candidate(radio):
    path = SOURCE / 'bundle/pecm30-radio-boot.py'
    radio.protected(path)
    if digest(path) != REPLACEMENTS['pecm30-radio-boot.py']:
        raise ValueError('candidate verifier changed')
    return load('owner_candidate_radio', path)


def utilities(radio):
    for name, expected in UTILITIES.items():
        radio.protected(SOURCE / name)
        if digest(SOURCE / name) != expected:
            raise ValueError('accepted transaction utility changed')
    return (load('owner_transaction_lock', SOURCE / 'upgrade-pecm30-radio-plugin.py'),
            load('owner_atomic_exchange', SOURCE / 'upgrade-pecm30-radio-boundaries.py'))


def validate_change(current, candidate):
    if set(candidate) != set(current) | set(PROFILE):
        raise ValueError('unexpected owner profile metadata')
    for name in set(current) - {'files'}:
        if candidate[name] != current[name] or type(candidate[name]) is not type(current[name]):
            raise ValueError('unrelated metadata or installed software changed: ' + name)
    if any(candidate[name] != value or type(candidate[name]) is not type(value)
           for name, value in PROFILE.items()):
        raise ValueError('owner or SCP cleanup policy changed')
    if set(candidate['files']) != set(current['files']) | ADDED:
        raise ValueError('only the persistent owner may be added')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'][name]}
    if changed != CHANGED or any(candidate['files'][name] != value for name, value in REPLACEMENTS.items()):
        raise ValueError('only reviewed owner, MD, SCP and startup assets may change')


def validate_pins(current, candidate):
    expected = dict(current)
    expected.update({Path(name).name: value for name, value in REPLACEMENTS.items() if name.startswith('assets/')})
    if candidate != expected:
        raise ValueError('unrelated startup pins changed')


def guard(radio, boot_id):
    if boot_id != BOOT_ID or radio.identity() != boot_id:
        raise ValueError('only the recorded baseline boot may prepare this trial')
    radio.data_guard()
    for name in ('pecm30_md_resource_owner', 'pecm30_scp_probe'):
        if (Path('/sys/module') / name).exists():
            raise ValueError('unexpected candidate or SCP owner exists')
    expected = {'ccism_hs2_seen': 'Y', 'ccism_scp_supported': 'N', 'md_exceptions': '0',
                'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_irq_fault': '0',
                'svc_pm_fault': '0', 'svc_pm_preparing': 'N', 'svc_pm_suspended': 'N',
                'svc_pm_noirq': 'N', 'at_tty_tx_fault': '0', 'at_tty_tx_cancelled_bytes': '0',
                'at_rx_dump': '0', 'md_src_lock_en': '0', 'md_src_held': '0', 'md_wake_try': '0',
                'svc_pm_attempts': '9', 'svc_pm_refused': '0', 'svc_pm_suspends': '9',
                'svc_pm_resumes': '9', 'svc_pm_noirq_count': '8'}
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    if any((parameters / name).read_text().strip() != value for name, value in expected.items()):
        raise ValueError('original live MD/PM baseline changed')
    for name in ('ap_owns_imu', 'sensor_policy_ready', 'use_sensor_template', 'sensor_template_used'):
        if (Path('/sys/module/scp_pwr2/parameters') / name).read_text().strip() != 'Y':
            raise ValueError('AP IMU template policy changed')
    for path, value in (('/sys/power/freeze_filesystems', '0'), ('/sys/power/suspend_stats/success', '9'),
                        ('/sys/power/suspend_stats/fail', '0')):
        if Path(path).read_text().strip() != value:
            raise ValueError('unrecorded power or sleep state')
    if ('[none]' not in Path('/sys/power/pm_test').read_text().split() or
            Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip() not in ('', '0')):
        raise ValueError('another PM or RTC test exists')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if radio.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    owners = {}
    for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'):
        fields = dict(line.split('=', 1) for line in radio.command(
            ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
        if fields['ActiveState'] != 'active' or fields['NRestarts'] != '0':
            raise ValueError('native service state changed')
        if unit in ('ModemManager', 'pecm30-gsm-mux'):
            process = int(fields['MainPID'])
            if process <= 0:
                raise ValueError('native transport missing')
            fields['starttime'] = (Path('/proc') / str(process) / 'stat').read_text().rpartition(')')[2].split()[19]
        elif fields['MainPID'] != '0':
            raise ValueError('ordered startup or readiness is still running')
        owners[unit] = fields
    records = {str(path.relative_to(BASE)): digest(path) for path in (
        BASE / 'runs' / boot_id / 'kernel.json', BASE / 'runs' / boot_id / 'registered.json',
        BASE / 'assets/runs' / boot_id / 'brom.json')}
    kernel = json.loads((BASE / 'runs' / boot_id / 'kernel.json').read_text())
    if kernel['boot_id'] != boot_id or kernel['state'] != 'kernel-and-native-module-ready-not-registered':
        raise ValueError('original ordered startup evidence changed')
    modem = json.loads(radio.command(['mmcli', '-m', '0', '-J']))['modem']
    if (modem['generic']['state'] != 'registered' or modem['generic']['bearers'] or
            modem['3gpp']['registration-state'] != 'home' or modem['3gpp']['packet-service-state'] != 'attached'):
        raise ValueError('registered no-data baseline missing')
    routes = json.loads(radio.command(['ip', '-j', 'route', 'show', 'default']))
    if not routes or any(route.get('dev') != 'wlan0' for route in routes):
        raise ValueError('WLAN must remain the only default route')
    return {'owners': owners, 'records': records, 'modes': modem['generic']['current-modes']}


@contextmanager
def power_lock(radio):
    radio.protected(PM_LOCK)
    descriptor = os.open(PM_LOCK, os.O_RDWR | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def rollback(boot_id):
    evidence = SOURCE / ('owner-assets-' + boot_id)
    if not evidence.exists():
        return
    radio = load_radio()
    utility, exchange = utilities(radio)
    with utility.transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        with power_lock(radio):
            native = guard(radio, boot_id)
            before = json.loads((evidence / 'before.json').read_text())
            if native != before['native'] or before['old_manifest_hash'] != BASELINE_HASH:
                raise ValueError('native owners or rollback baseline changed')
            previous = evidence / 'previous-bundle'
            current = digest(BASE / 'bundle.json')
            if current == before['new_manifest_hash'] and digest(previous / 'bundle.json') == BASELINE_HASH:
                radio.verify_bundle(previous)
                exchange.exchange(BASE, previous)
            elif current != BASELINE_HASH:
                raise ValueError('refusing to overwrite an unrecognized deployment')
            radio.verify_bundle(BASE)
            (evidence / 'rolled-back').touch(exist_ok=True)
            os.sync()


def upgrade(boot_id, execute=False):
    radio = load_radio()
    native = guard(radio, boot_id)
    if digest(BASE / 'bundle.json') != BASELINE_HASH:
        raise ValueError('accepted original bundle required')
    current = radio.verify_bundle(BASE)
    candidate_radio = load_candidate(radio)
    candidate = candidate_radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    validate_pins(json.loads((BASE / 'assets/pins.json').read_text()),
                  json.loads((SOURCE / 'bundle/assets/pins.json').read_text()))
    utility, exchange = utilities(radio)
    result = {'boot_id': boot_id, 'state': 'owner-assets-preflight-passed-not-loaded',
              'reset_sent': False, 'live_MD_reloaded': False, 'MM_stopped': False,
              'MUX_stopped': False, 'suspend_requested': False, 'cellular_ip_tested': False}
    if not execute:
        return result
    evidence = SOURCE / ('owner-assets-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    previous = evidence / 'previous-bundle'
    with power_lock(radio):
        if guard(radio, boot_id) != native:
            raise ValueError('native baseline changed before preparation')
        shutil.copytree(BASE, previous)
        for name in CHANGED | ADDED | {'bundle.json'}:
            utility.atomic_copy(SOURCE / 'bundle' / name, previous / name)
        candidate_radio.verify_bundle(previous)
        before = {'boot_id': boot_id, 'old_manifest_hash': BASELINE_HASH,
                  'new_manifest_hash': digest(previous / 'bundle.json'), 'native': native}
        (evidence / 'before.json').write_text(json.dumps(before, indent=2) + '\n')
        os.sync()
    timer = 'pecm30-owner-assets-rollback-' + boot_id[:8]
    try:
        radio.command(['systemd-run', '--unit=' + timer, '--on-active=240s', '--timer-property=AccuracySec=1s',
                       '/usr/bin/python3', str(Path(__file__).resolve()), '--rollback', '--expect-boot-id', boot_id])
        with utility.transaction_lock(evidence), power_lock(radio):
            if guard(radio, boot_id) != native or digest(BASE / 'bundle.json') != BASELINE_HASH:
                raise ValueError('baseline changed before exchange')
            candidate_radio.verify_bundle(previous)
            exchange.exchange(BASE, previous)
            candidate_radio.verify_bundle(BASE)
            if digest(BASE / 'bundle.json') != before['new_manifest_hash'] or guard(radio, boot_id) != native:
                raise ValueError('baseline changed during exchange')
            result.update(state='owner-assets-prepared-not-loaded', previous_bundle=str(previous))
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
            os.sync()
        radio.command(['systemctl', 'stop', timer + '.timer'])
        return result
    finally:
        rollback(boot_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only or arguments.rollback):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'modules_loaded': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the recorded baseline boot')
    if arguments.rollback:
        rollback(arguments.expect_boot_id)
    else:
        print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
