#!/usr/bin/env python3
"""Update only MM/ready relationships and their bundle pins without restarting radio owners."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
CHANGED = {'/etc/systemd/system/ModemManager.service.d/20-radio-start.conf',
           '/etc/systemd/system/pecm30-radio-ready.service'}
SERVICES = ('ModemManager', 'pecm30-gsm-mux', 'pecm30-radio-start.service')


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def validate_change(current, candidate):
    for name in ('version', 'serial', 'kernel_release', 'files', 'ccism_boundary_snapshots'):
        if current.get(name) != candidate.get(name):
            raise ValueError('service-only upgrade may not change radio assets')
    changed = {name for name in current['installed_files']
               if current['installed_files'][name] != candidate['installed_files'].get(name)}
    if set(current['installed_files']) != set(candidate['installed_files']) or changed != CHANGED:
        raise ValueError('unexpected service upgrade inventory')


def process_ids(radio):
    for service in SERVICES:
        if radio.command(['systemctl', 'is-active', service]) != 'active':
            raise ValueError('completed native radio baseline required')
    pids = {service: radio.command(['systemctl', 'show', service, '-p', 'MainPID', '--value']) for service in SERVICES}
    if pids['pecm30-radio-start.service'] != '0' or pids['ModemManager'] == '0' or pids['pecm30-gsm-mux'] == '0':
        raise ValueError('radio owner state changed')
    return pids


def verify_units(root=None):
    environment = os.environ.copy()
    if root is not None:
        environment['SYSTEMD_UNIT_PATH'] = str(root / 'install/etc/systemd/system') + \
            ':/etc/systemd/system:/run/systemd/system:/usr/lib/systemd/system'
    subprocess.run(['systemd-analyze', 'verify', 'ModemManager.service', 'pecm30-radio-ready.service',
                    'pecm30-radio-start.service', 'pecm30-gsm-mux.service'],
                   check=True, timeout=30, env=environment)


def rollback(radio, utility, boot_id):
    evidence = SOURCE / ('service-links-' + boot_id)
    if not evidence.exists():
        return
    with utility.transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        if radio.identity() != boot_id:
            raise ValueError('target boot changed before service rollback')
        metadata = json.loads((evidence / 'before.json').read_text())
        for name in CHANGED | {str(BASE / 'bundle.json')}:
            backup = evidence / 'original' / name.lstrip('/')
            radio.protected(backup)
            expected = metadata['old_files'][name]
            if utility.digest(backup) != expected or utility.digest(Path(name)) not in (expected, metadata['new_files'][name]):
                raise ValueError('service rollback identity changed')
        (evidence / 'rollback-attempt').mkdir(mode=0o700)
        for name in CHANGED | {str(BASE / 'bundle.json')}:
            utility.atomic_copy(evidence / 'original' / name.lstrip('/'), Path(name))
        radio.verify_bundle()
        radio.command(['systemctl', 'daemon-reload'])
        verify_units()
        (evidence / 'rolled-back').touch(exist_ok=False)


def upgrade(boot_id, execute=False):
    radio = load('radio_boot', BASE / 'pecm30-radio-boot.py')
    if radio.identity() != boot_id:
        raise ValueError('wrong target boot')
    radio.data_guard()
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    pids = process_ids(radio)
    verify_units(SOURCE)
    result = {'boot_id': boot_id, 'state': 'service-links-preflight-passed',
              'reset_sent': False, 'MM_stopped': False, 'MUX_stopped': False}
    if not execute:
        return result
    utility = load('upgrade_utility', SOURCE / 'upgrade-pecm30-radio-plugin.py')
    evidence = SOURCE / ('service-links-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    old_files, new_files = {}, {}
    for name in CHANGED | {str(BASE / 'bundle.json')}:
        backup = evidence / 'original' / name.lstrip('/')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(name, backup)
        old_files[name] = utility.digest(Path(name))
        source = SOURCE / 'bundle/bundle.json' if name == str(BASE / 'bundle.json') else SOURCE / 'install' / name.lstrip('/')
        new_files[name] = utility.digest(source)
    (evidence / 'before.json').write_text(json.dumps({'boot_id': boot_id, 'pids': pids,
        'old_files': old_files, 'new_files': new_files}, indent=2) + '\n')
    timer = 'pecm30-service-links-rollback-' + boot_id[:8]
    try:
        radio.command(['systemd-run', '--unit=' + timer, '--on-active=180s', '--timer-property=AccuracySec=1s',
            '/usr/bin/python3', str(SOURCE / 'upgrade-pecm30-radio-service-links.py'),
            '--rollback', '--expect-boot-id', boot_id])
        with utility.transaction_lock(evidence):
            for name in CHANGED:
                utility.atomic_copy(SOURCE / 'install' / name.lstrip('/'), Path(name))
            utility.atomic_copy(SOURCE / 'bundle/bundle.json', BASE / 'bundle.json')
            radio.verify_bundle()
            radio.command(['systemctl', 'daemon-reload'])
            verify_units()
            if radio.identity() != boot_id or process_ids(radio) != pids:
                raise ValueError('service update changed running radio owners')
            result['state'] = 'MM-ready-service-links-installed-without-owner-restart'
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
        radio.command(['systemctl', 'stop', timer + '.timer'])
        os.sync()
        return result
    finally:
        rollback(radio, utility, boot_id)


def main():
    def interrupted(signum, frame):
        raise InterruptedError(f'service upgrade interrupted by signal {signum}')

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
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'MM_stopped': False}))
        return
    if not arguments.expect_boot_id:
        parser.error('--expect-boot-id is required')
    if arguments.rollback:
        radio = load('radio_boot', BASE / 'pecm30-radio-boot.py')
        utility = load('upgrade_utility', SOURCE / 'upgrade-pecm30-radio-plugin.py')
        rollback(radio, utility, arguments.expect_boot_id)
    else:
        print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
