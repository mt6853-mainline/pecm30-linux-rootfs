#!/usr/bin/env python3
"""Atomically enable read-only readiness rechecks and next-boot CCISM boundary capture."""

import argparse
import ctypes
import errno
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
CHANGED = {'assets/pecm30-md-runtime-test', 'assets/pecm30-scp-wait.py', 'assets/pins.json', 'pecm30-radio-boot.py'}


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def exchange(first, second):
    library = ctypes.CDLL(None, use_errno=True)
    if not hasattr(library, 'renameat2'):
        raise OSError(errno.ENOSYS, 'atomic bundle exchange is unavailable')
    rename = library.renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def validate_change(current, candidate):
    for name in ('version', 'serial', 'kernel_release', 'installed_files'):
        if current[name] != candidate[name]:
            raise ValueError('boundary capture may not change firmware, modules, plugin or services')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'].get(name)}
    if (set(current['files']) != set(candidate['files']) or changed != CHANGED or
            candidate.get('ccism_boundary_snapshots') is not True):
        raise ValueError('unexpected boundary-capture bundle changes')


def process_ids(radio):
    if radio.command(['systemctl', 'show', 'pecm30-radio-start.service', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('kernel startup is still running')
    if radio.command(['systemctl', 'is-active', 'pecm30-radio-start.service']) != 'active':
        raise ValueError('completed ordered kernel startup required')
    pids = {service: radio.command(['systemctl', 'show', service, '-p', 'MainPID', '--value'])
            for service in ('ModemManager', 'pecm30-gsm-mux')}
    if '0' in pids.values():
        raise ValueError('live native MM/MUX baseline required')
    return pids


def upgrade(boot_id, execute=False):
    radio = load('radio_boot', BASE / 'pecm30-radio-boot.py')
    if radio.identity() != boot_id:
        raise ValueError('wrong target boot')
    radio.data_guard()
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    pids = process_ids(radio)
    kernel = json.loads((BASE / 'runs' / boot_id / 'kernel.json').read_text())
    if kernel.get('boot_id') != boot_id or kernel.get('state') != 'kernel-and-native-module-ready-not-registered':
        raise ValueError('kernel startup evidence does not match the current boot')
    modem = json.loads(radio.command(['mmcli', '-m', '0', '-J']))['modem']
    if (modem['generic']['state'] != 'registered' or modem['generic']['bearers'] or
            modem['3gpp']['registration-state'] != 'home' or modem['3gpp']['packet-service-state'] != 'attached'):
        raise ValueError('current registered no-data baseline required')
    result = {'boot_id': boot_id, 'state': 'boundary-update-preflight-passed', 'reset_sent': False,
              'MM_stopped': False, 'MUX_stopped': False, 'IPC_sent': False}
    if not execute:
        return result
    utility = load('plugin_update_utility', SOURCE / 'upgrade-pecm30-radio-plugin.py')
    evidence = SOURCE / ('boundaries-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    previous = evidence / 'previous-bundle'
    shutil.copytree(BASE, previous)
    for name in CHANGED | {'bundle.json'}:
        utility.atomic_copy(SOURCE / 'bundle' / name, previous / name)
    radio.verify_bundle(previous)
    (evidence / 'before.json').write_text(json.dumps({'boot_id': boot_id, 'pids': pids,
        'old_manifest': current, 'new_manifest': candidate}, indent=2) + '\n')
    exchanged = False
    try:
        if radio.identity() != boot_id or process_ids(radio) != pids:
            raise ValueError('live baseline changed before bundle exchange')
        exchange(BASE, previous)
        exchanged = True
        radio.verify_bundle()
        radio.data_guard()
        if radio.identity() != boot_id or process_ids(radio) != pids:
            raise ValueError('live baseline changed during bundle exchange')
        radio.command(['systemctl', 'start', 'pecm30-radio-ready.service'], timeout=155)
        if radio.command(['systemctl', 'is-active', 'pecm30-radio-ready.service']) != 'active':
            raise ValueError('read-only registration acceptance was not restored')
        result['state'] = 'readonly-boundary-capture-enabled-for-next-boot'
        result['previous_bundle'] = str(previous)
        (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        os.sync()
        return result
    except BaseException as error:
        if exchanged:
            exchange(BASE, previous)
            radio.verify_bundle()
        result.update(state='boundary-update-failed-old-bundle-restored', error=str(error))
        (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute and not arguments.preflight_only:
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'IPC_sent': False}))
        return
    if not arguments.expect_boot_id:
        parser.error('--expect-boot-id is required')
    print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
