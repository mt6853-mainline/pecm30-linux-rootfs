#!/usr/bin/env python3
"""Atomically prepare the reviewed async-TTY trial without reloading any live owner."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
BASELINE_HASH = '7514af5ac24d5aa73bed8551a5ca11a3fa084b7c7b2e121f399f329476825c37'
MODULE_HASH = '66ae8352947e684673dc7f645d344b35506326578551f2cfc306332d8b7ee5ab'
WRAPPER_HASH = 'bf0c3f62938e2faca168f762312c5ef1ad028966639c86251af00a4d0d9e6958'
RADIO_HASH = '8e44f83036b304765f0f54ba408037476b07da9a644d7e30bd408c4e78f2552b'
CHANGED = {'assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test', 'assets/pins.json'}
PROFILE = {'ccif_event_service': True, 'online_md_pm': 'candidate-unverified', 'tty_atomic_tx_ready': True}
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
    if digest(BASE / 'pecm30-radio-boot.py') != RADIO_HASH:
        raise ValueError('accepted radio verifier changed')
    return load('accepted_radio', BASE / 'pecm30-radio-boot.py')


def utilities(radio):
    for name, expected in UTILITIES.items():
        radio.protected(SOURCE / name)
        if digest(SOURCE / name) != expected:
            raise ValueError('transaction utility changed: ' + name)
    return (load('transaction_utility', SOURCE / 'upgrade-pecm30-radio-plugin.py'),
            load('exchange_utility', SOURCE / 'upgrade-pecm30-radio-boundaries.py'))


def validate_change(current, candidate):
    if set(candidate) != set(current) | set(PROFILE):
        raise ValueError('unexpected async-TTY metadata')
    for name in set(current) - {'files'}:
        if current[name] != candidate[name]:
            raise ValueError('stock metadata or installed software changed: ' + name)
    if any(candidate[name] != value or type(candidate[name]) is not type(value)
           for name, value in PROFILE.items()):
        raise ValueError('local atomicity prerequisite or PM boundary changed')
    if set(candidate['files']) != set(current['files']):
        raise ValueError('asset inventory changed')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'][name]}
    if (changed != CHANGED or candidate['files']['assets/pecm30-md-loader.ko'] != MODULE_HASH or
            candidate['files']['assets/pecm30-md-runtime-test'] != WRAPPER_HASH):
        raise ValueError('only the reviewed module, wrapper and pins may change')


def guard(radio, boot_id):
    if radio.identity() != boot_id:
        raise ValueError('wrong target boot')
    radio.data_guard()
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    for name, expected in {'ccism_hs2_seen': 'Y', 'ccism_scp_supported': 'N', 'ccism_done': '0',
                           'control_ack_seen': '0', 'md_exceptions': '0', 'md_src_held': '0'}.items():
        if (parameters / name).read_text().strip() != expected:
            raise ValueError('live stock baseline changed: ' + name)
    if (parameters / 'service_irq').exists() or Path('/sys/module/pecm30_scp_probe').exists():
        raise ValueError('candidate or unnegotiated SCP owner already loaded')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        state = radio.command(['systemctl', 'show', target, '-p', 'LoadState', '--value'])
        if state != 'masked':
            raise ValueError('sleep must remain masked')
    if Path('/sys/power/freeze_filesystems').read_text().strip() != '0':
        raise ValueError('filesystem-first freeze has not been validated')


def rollback(boot_id):
    evidence = SOURCE / ('async-tx-' + boot_id)
    if not evidence.exists():
        return
    radio = load_radio()
    utility, exchange = utilities(radio)
    with utility.transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        if radio.identity() != boot_id:
            raise ValueError('wrong target boot during rollback')
        radio.protected(evidence)
        before = json.loads((evidence / 'before.json').read_text())
        previous = evidence / 'previous-bundle'
        current = digest(BASE / 'bundle.json')
        if before['old_manifest_hash'] != BASELINE_HASH:
            raise ValueError('rollback baseline is not the accepted stock bundle')
        if current == before['new_manifest_hash'] and digest(previous / 'bundle.json') == BASELINE_HASH:
            exchange.exchange(BASE, previous)
        elif current != BASELINE_HASH:
            raise ValueError('unrecognized deployment; refusing rollback')
        radio.verify_bundle()
        (evidence / 'rolled-back').touch(exist_ok=True)


def upgrade(boot_id, execute=False):
    radio = load_radio()
    guard(radio, boot_id)
    if digest(BASE / 'bundle.json') != BASELINE_HASH:
        raise ValueError('only the accepted stock bundle may be upgraded')
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    pins = json.loads((BASE / 'assets/pins.json').read_text())
    pins.update({'pecm30-md-loader.ko': MODULE_HASH, 'pecm30-md-runtime-test': WRAPPER_HASH})
    if json.loads((SOURCE / 'bundle/assets/pins.json').read_text()) != pins:
        raise ValueError('candidate startup pins changed unrelated assets')
    utility, exchange = utilities(radio)
    pids = exchange.process_ids(radio)
    modem = json.loads(radio.command(['mmcli', '-m', '0', '-J']))['modem']
    if (modem['generic']['state'] != 'registered' or modem['generic']['bearers'] or
            modem['3gpp']['registration-state'] != 'home' or modem['3gpp']['packet-service-state'] != 'attached'):
        raise ValueError('registered/home/attached no-data baseline required')
    parameters = radio.command(['modinfo', '-p', str(SOURCE / 'bundle/assets/pecm30-md-loader.ko')])
    for name in ('at_tty_tx_pending', 'at_tty_tx_records', 'at_tty_tx_fault', 'svc_pm_fault'):
        if name + ':' not in parameters:
            raise ValueError('async-TTY status interface missing')
    result = {'boot_id': boot_id, 'state': 'async-tx-preflight-passed-not-loaded',
              'reset_sent': False, 'live_MD_reloaded': False, 'MM_stopped': False,
              'MUX_stopped': False, 'suspend_requested': False, 'cellular_ip_tested': False}
    if not execute:
        return result
    evidence = SOURCE / ('async-tx-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    previous = evidence / 'previous-bundle'
    shutil.copytree(BASE, previous)
    for name in CHANGED | {'bundle.json'}:
        utility.atomic_copy(SOURCE / 'bundle' / name, previous / name)
    radio.verify_bundle(previous)
    before = {'boot_id': boot_id, 'pids': pids, 'old_manifest_hash': BASELINE_HASH,
              'new_manifest_hash': digest(previous / 'bundle.json')}
    (evidence / 'before.json').write_text(json.dumps(before, indent=2) + '\n')
    os.sync()
    timer = 'pecm30-async-tx-rollback-' + boot_id[:8]
    try:
        radio.command(['systemd-run', '--unit=' + timer, '--on-active=240s', '--timer-property=AccuracySec=1s',
                       '/usr/bin/python3', str(Path(__file__).resolve()), '--rollback', '--expect-boot-id', boot_id])
        with utility.transaction_lock(evidence):
            guard(radio, boot_id)
            if exchange.process_ids(radio) != pids or digest(BASE / 'bundle.json') != BASELINE_HASH:
                raise ValueError('baseline changed before exchange')
            exchange.exchange(BASE, previous)
            guard(radio, boot_id)
            radio.verify_bundle()
            if (exchange.process_ids(radio) != pids or
                    digest(BASE / 'bundle.json') != before['new_manifest_hash']):
                raise ValueError('baseline changed during exchange')
            result.update(state='async-tx-assets-prepared-not-loaded', previous_bundle=str(previous))
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
        radio.command(['systemctl', 'stop', timer + '.timer'])
        os.sync()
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
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'live_MD_reloaded': False}))
        return
    if not arguments.expect_boot_id:
        parser.error('--expect-boot-id is required')
    if arguments.rollback:
        rollback(arguments.expect_boot_id)
    else:
        print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
