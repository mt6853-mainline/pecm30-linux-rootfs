#!/usr/bin/env python3
"""Prepare only the tested stock-profile assets for next boot, with an atomic rollback."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
CHANGED = {'assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test', 'assets/pins.json'}
MODULE_HASH = 'f323133ad5ad2598e1194fc5f44e29e22226e209dcc1af95f9bae299fa264d73'
WRAPPER_HASH = 'c28d984092340b7e32b4ffc66e545aafc53c84894e37951853b2c11c7904e8ef'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def validate_change(current, candidate):
    for name in ('version', 'serial', 'kernel_release', 'installed_files'):
        if current[name] != candidate[name]:
            raise ValueError('stock profile may not change installed software or identity')
    if set(candidate) != set(current) | {'scp_ccism_profile'}:
        raise ValueError('unexpected manifest metadata')
    for name in set(current) - {'files', 'ccism_boundary_snapshots'}:
        if current[name] != candidate[name]:
            raise ValueError('unexpected baseline metadata change')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'].get(name)}
    if (set(current['files']) != set(candidate['files']) or changed != CHANGED or
            candidate['files']['assets/pecm30-md-loader.ko'] != MODULE_HASH or
            candidate['files']['assets/pecm30-md-runtime-test'] != WRAPPER_HASH or
            candidate.get('ccism_boundary_snapshots') is not False or
            candidate.get('scp_ccism_profile') != 'stock-not-negotiated'):
        raise ValueError('only the tested stock module, wrapper and their pins may change')


def guard(radio, boot_id):
    if radio.identity() != boot_id:
        raise ValueError('wrong target boot')
    radio.data_guard()
    if Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0':
        raise ValueError('MD exception exists')


def tools():
    for name in ('upgrade-pecm30-radio-plugin.py', 'upgrade-pecm30-radio-boundaries.py'):
        load('protected_boot', BASE / 'pecm30-radio-boot.py').protected(SOURCE / name)
    return (load('plugin_utility', SOURCE / 'upgrade-pecm30-radio-plugin.py'),
            load('bundle_exchange', SOURCE / 'upgrade-pecm30-radio-boundaries.py'))


def rollback(boot_id):
    evidence = SOURCE / ('stock-profile-' + boot_id)
    if not evidence.exists():
        return
    utility, boundaries = tools()
    with utility.transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        radio = load('current_boot', BASE / 'pecm30-radio-boot.py')
        if radio.identity() != boot_id:
            raise ValueError('wrong target boot during rollback')
        radio.protected(evidence)
        radio.protected(BASE / 'bundle.json')
        before = json.loads((evidence / 'before.json').read_text())
        current = digest(BASE / 'bundle.json')
        previous = evidence / 'previous-bundle'
        if current == before['new_manifest_hash'] and digest(previous / 'bundle.json') == before['old_manifest_hash']:
            boundaries.exchange(BASE, previous)
        elif current != before['old_manifest_hash']:
            raise ValueError('unrecognized deployment; refusing rollback')
        radio.verify_bundle()
        (evidence / 'rolled-back').touch(exist_ok=True)


def upgrade(boot_id, execute=False):
    radio = load('current_boot', BASE / 'pecm30-radio-boot.py')
    guard(radio, boot_id)
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    utility, boundaries = tools()
    pids = boundaries.process_ids(radio)
    modem = json.loads(radio.command(['mmcli', '-m', '0', '-J']))['modem']
    if (modem['generic']['state'] != 'registered' or modem['generic']['bearers'] or
            modem['3gpp']['registration-state'] != 'home' or modem['3gpp']['packet-service-state'] != 'attached'):
        raise ValueError('registered no-data baseline required')
    if Path('/sys/module/pecm30_md_loader/parameters/ccism_scp_supported').exists():
        raise ValueError('stock module already loaded; refusing a repeated trial')
    parameters = radio.command(['modinfo', '-p', str(SOURCE / 'bundle/assets/pecm30-md-loader.ko')])
    if 'ccism_scp_supported:' not in parameters:
        raise ValueError('candidate module lacks profile status')
    result = {'boot_id': boot_id, 'state': 'stock-profile-preflight-passed', 'reset_sent': False,
              'live_MD_reloaded': False, 'MM_stopped': False, 'MUX_stopped': False, 'IPC_sent': False}
    if not execute:
        return result
    evidence = SOURCE / ('stock-profile-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    previous = evidence / 'previous-bundle'
    shutil.copytree(BASE, previous)
    for name in CHANGED | {'bundle.json'}:
        utility.atomic_copy(SOURCE / 'bundle' / name, previous / name)
    radio.verify_bundle(previous)
    before = {'boot_id': boot_id, 'pids': pids, 'old_manifest': current, 'new_manifest': candidate,
              'old_manifest_hash': digest(BASE / 'bundle.json'), 'new_manifest_hash': digest(previous / 'bundle.json')}
    (evidence / 'before.json').write_text(json.dumps(before, indent=2) + '\n')
    timer = 'pecm30-stock-profile-rollback-' + boot_id[:8]
    try:
        radio.command(['systemd-run', '--unit=' + timer, '--on-active=240s', '--timer-property=AccuracySec=1s',
                       '/usr/bin/python3', str(Path(__file__).resolve()), '--rollback', '--expect-boot-id', boot_id])
        with utility.transaction_lock(evidence):
            guard(radio, boot_id)
            if boundaries.process_ids(radio) != pids or digest(BASE / 'bundle.json') != before['old_manifest_hash']:
                raise ValueError('baseline changed before atomic exchange')
            boundaries.exchange(BASE, previous)
            guard(radio, boot_id)
            radio.verify_bundle()
            if boundaries.process_ids(radio) != pids or digest(BASE / 'bundle.json') != before['new_manifest_hash']:
                raise ValueError('baseline changed during atomic exchange')
            result.update(state='stock-profile-assets-prepared-for-next-boot', previous_bundle=str(previous))
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
        try:
            radio.command(['systemctl', 'stop', timer + '.timer'])
        except Exception as error:
            result['timer_cleanup_error'] = str(error)
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        os.sync()
        return result
    except BaseException as error:
        result.update(state='stock-profile-preparation-failed', error=str(error))
        (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        raise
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
    if not arguments.execute and not arguments.preflight_only and not arguments.rollback:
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
