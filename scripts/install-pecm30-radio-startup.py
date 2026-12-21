#!/usr/bin/env python3
"""Install a verified radio boot bundle without starting or resetting the live modem."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
UNCHANGED = (
    '/usr/lib/ModemManager/libmm-plugin-pecm30.so',
    '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py',
    '/etc/systemd/system/pecm30-gsm-mux.service')


def load_radio():
    specification = importlib.util.spec_from_file_location('radio_bundle', SOURCE / 'bundle/pecm30-radio-boot.py')
    radio = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(radio)
    return radio


def install(execute=False):
    radio = load_radio()
    boot_id = radio.identity()
    manifest = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    radio.data_guard()
    if radio.command(['systemctl', 'show', 'pecm30-autotest.service', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('legacy autotest is running; do not replace an active test')
    if BASE.exists() or BASE.is_symlink():
        raise ValueError('startup bundle is already installed; refusing replacement')
    if any(token.startswith('pecm30.radio=') for token in Path('/proc/cmdline').read_text().split()):
        raise ValueError('install before opting into automatic radio boot')
    for name in UNCHANGED:
        path = Path(name)
        radio.protected(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != manifest['installed_files'][name]:
            raise ValueError(f'live transport or plugin changed: {name}')
    for name in manifest['installed_files']:
        target = Path(name)
        if target.exists() or target.is_symlink():
            radio.protected(target)
        parent = target.parent
        while not parent.exists():
            parent = parent.parent
        radio.protected(parent)
    result = {'boot_id': boot_id, 'assets': 'verified', 'live_modem_stopped': False,
              'data_enabled': False, 'reset_sent': False, 'installed': False}
    if not execute:
        return result
    backup = SOURCE / ('backup-' + boot_id)
    backup.mkdir(mode=0o700)
    radio.protected(backup)
    states = {}
    for unit in ('pecm30-autotest.service', 'pecm30-radio-start.service', 'pecm30-radio-ready.service'):
        state = subprocess.run(['systemctl', 'is-enabled', unit], capture_output=True, text=True, check=False)
        states[unit] = state.stdout.strip()
    for name in manifest['installed_files']:
        target = Path(name)
        if target.exists():
            destination = backup / name.lstrip('/')
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, destination)
    (backup / 'enabled-before.json').write_text(json.dumps(states, indent=2) + '\n')
    subprocess.run(['systemctl', 'disable', 'pecm30-autotest.service'], check=True, timeout=20)
    shutil.copytree(SOURCE / 'bundle', BASE)
    for name in manifest['installed_files']:
        if name in UNCHANGED:
            continue
        target = Path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCE / 'install' / name.lstrip('/'), target)
        target.chmod(0o644)
    radio.verify_bundle(BASE)
    subprocess.run(['systemctl', 'daemon-reload'], check=True, timeout=25)
    subprocess.run(['systemctl', 'enable', 'pecm30-radio-start.service', 'pecm30-radio-ready.service'],
                   check=True, timeout=20)
    result['installed'] = True
    result['backup'] = str(backup)
    (SOURCE / 'installed.json').write_text(json.dumps(result, indent=2) + '\n')
    os.sync()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--preflight-only', action='store_true')
    arguments = parser.parse_args()
    if not arguments.execute and not arguments.preflight_only:
        print(json.dumps({'hardware_access': False, 'install_only': True, 'reset': False}))
        return
    print(json.dumps(install(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
