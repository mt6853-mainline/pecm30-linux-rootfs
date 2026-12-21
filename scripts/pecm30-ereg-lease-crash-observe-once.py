#!/usr/bin/env python3
"""Read-only witness for the one completed MM crash; never resend SIGKILL or restart anything."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
SOURCE = BASE / 'observe-tools-v12'
ORIGINAL = BASE / ('EREG-MM-crash-v12-' + BOOT_ID)
EVIDENCE = BASE / ('EREG-MM-crash-observed-v12-' + BOOT_ID)
CRASH_HASH = 'bedf1163c6983deda51ec945ab9e95fdcb67cfa5494953e8de69c240f65112d3'
RECOVERED_PID = '68345'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed crash observation dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def snapshot(core, device, pm, reader, before, stats_path=Path('/sys/power/suspend_stats')):
    reader.guard()
    parameters = reader.parameters()
    if any(parameters[name] != expected for name, expected in pm.EXPECTED.items()):
        raise ValueError('MD/TTY/IRQ fault or incomplete PM cleanup after the crash')
    owners = {}
    for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'):
        fields = dict(line.split('=', 1) for line in device.command(
            ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
        if fields['ActiveState'] != 'active' or fields['NRestarts'] != ('1' if unit == 'ModemManager' else '0'):
            raise ValueError('only the authorized single automatic MM restart is permitted')
        owners[unit] = fields
    if owners['ModemManager']['MainPID'] != RECOVERED_PID:
        raise ValueError('the original automatic recovery PID changed')
    persistent = {'instance': before['invariants']['persistent_owner']['instance'], **device.owner()}
    core.validate_owner(device.owner(), 'online2')
    device.startup.resource_owner_status()
    stats = {path.name: reader.read(path) for path in stats_path.iterdir()}
    if stats['success'] != '10' or stats['fail'] != '0':
        raise ValueError('post-RTC kernel PM baseline changed')
    modem = device.modem()
    if (modem['generic']['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
            '5gnr' not in modem['generic']['access-technologies']):
        raise ValueError('automatic NR baseline was not restored')
    return {'parameters': parameters, 'modem': modem, 'stats': stats,
            'invariants': {'owners': owners, 'records': device.records(), 'persistent_owner': persistent}}


def run(execute=False):
    crash = load('ereg_completed_crash', SOURCE / 'pecm30-ereg-lease-crash-once.py', CRASH_HASH)
    factory = crash.load('ereg_completed_crash_factory', crash.FACTORY, crash.FACTORY_HASH)
    updater = crash.load('ereg_completed_crash_verifier', crash.UPDATER, crash.UPDATER_HASH)
    core, device, pm, reader = factory.hardware()
    with device.lock():
        state = dict(line.split('=', 1) for line in device.command([
            'systemctl', 'show', 'pecm30-ereg-MM-crash-v12-5521', '-p', 'ActiveState', '-p', 'MainPID', '-p', 'ExecMainStatus']).splitlines())
        if state != {'ActiveState': 'failed', 'MainPID': '0', 'ExecMainStatus': '1'}:
            raise ValueError('original controller is not terminal with the sealed observation-only failure')
        failure = json.loads((ORIGINAL / 'result.json').read_text())
        if (failure['state'] != 'failed-no-retry' or failure['error'] != 'native radio owner is not stable' or
                not (ORIGINAL / 'SIGKILL-attempt').is_file()):
            raise ValueError('original controlled crash evidence does not match the observer rejection')
        before = json.loads((ORIGINAL / 'before.json').read_text())
        after = snapshot(core, device, pm, reader, before)
        current = crash.validate_after(before, after)
        journal = device.command(['journalctl', '-b', '_PID=' + current, '--no-pager', '-o', 'cat'])
        crash.native_recovery(journal)
        lease = updater.require_durable_lease(device, current)
        if not execute:
            return {'state': 'one-real-crash-read-only-observation-preflight-passed', 'hardware_changed': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        core.save(EVIDENCE / 'after.json', after)
        core.save(EVIDENCE / 'lease-after.json', lease)
        (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
        result = {'state': 'one-real-MM-SIGKILL-automatic-native-recovery-independently-verified',
                  'boot_id': BOOT_ID, 'MM_before': crash.ORIGINAL_PID, 'MM_after': current,
                  'automatic_restart_count': 1, 'actual_native_original_restored': 0, 'actual_native_readback': 5,
                  'original_controller_result_sha256': core.digest(ORIGINAL / 'result.json'),
                  'original_observer_rejection_preserved': True, 'new_SIGKILL_sent': False,
                  'manual_MM_start': False, 'MD_reset': False, 'SCP_reset': False, 'data_enabled': False,
                  'native_TX_delta': int(after['parameters']['at_tty_tx_sent_bytes']) -
                  int(before['parameters']['at_tty_tx_sent_bytes'])}
        core.save(EVIDENCE / 'result.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'writes_to_hardware': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the unchanged V12 boot')
    print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
