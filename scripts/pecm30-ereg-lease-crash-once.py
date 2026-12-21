#!/usr/bin/env python3
"""One MM-only SIGKILL followed only by observation of systemd/native automatic lease recovery."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('EREG-MM-crash-v12-' + BOOT_ID)
FACTORY = BASE / 'observe-tools-v12/pecm30-ereg-lease-live.py'
FACTORY_HASH = 'd840e9c84d874aa7f5b3ec51fd0f15c9ebfd912cfda2e1ba4c7bf1001b4c5651'
UPDATER = BASE / 'package-v12b/upgrade-pecm30-ereg-lease.py'
UPDATER_HASH = '747f1d0dd6641fb49be72726aec7465ccac49dd2c798a93f144de203519c3fd6'
ORIGINAL_PID = '67488'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed crash controller dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def without_MM(snapshot):
    result = json.loads(json.dumps(snapshot['invariants']))
    result['owners'].pop('ModemManager')
    return result


def native_recovery(journal):
    messages = (
        'native EREG feature gate REG_REPORT_MODE version 5',
        'native EREG advertised mask 0x3f selects mode 5',
        'native EREG initial mode 5 on network DLCI3',
        'native EREG orphan lease claimed; restoring verified original mode 0 before reapply',
        'native EREG original mode 0 restored on network DLCI3',
        'native EREG initial mode 0 on network DLCI3',
        'native EREG durable lease committed original 0 target 5 before setter',
        'native EREG lease requested original mode 0 target 5 on network DLCI3',
        'native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged',
    )
    offset = 0
    for message in messages:
        found = journal.find(message, offset)
        if found < 0:
            raise ValueError('native orphan restoration/reapply/readback sequence missing or out of order: ' + message)
        offset = found + len(message)
    if 'native EREG policy operation failed:' in journal:
        raise ValueError('native recovery contains an unresolved policy failure')


def validate_after(before, after):
    old = before['invariants']['owners']['ModemManager']
    current = after['invariants']['owners']['ModemManager']
    if (old['MainPID'] != ORIGINAL_PID or current['MainPID'] in ('0', ORIGINAL_PID) or
            current['NRestarts'] != '1' or current['ActiveState'] != 'active' or current['SubState'] != 'running' or
            without_MM(before) != without_MM(after)):
        raise ValueError('exactly one automatic MM restart and unchanged hardware owners are required')
    for field in ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count'):
        if before['parameters'][field] != after['parameters'][field]:
            raise ValueError('unrecorded PM activity during MM-only crash recovery')
    if int(after['parameters']['at_tty_tx_sent_bytes']) <= int(before['parameters']['at_tty_tx_sent_bytes']):
        raise ValueError('new native AT TX was not observed')
    return current['MainPID']


def run(execute=False):
    factory = load('ereg_crash_factory', FACTORY, FACTORY_HASH)
    updater = load('ereg_crash_lease_verifier', UPDATER, UPDATER_HASH)
    core, device, pm, reader = factory.hardware()
    with device.lock():
        before = reader.snapshot()
        owner = before['invariants']['owners']['ModemManager']
        if (owner['MainPID'] != ORIGINAL_PID or owner['NRestarts'] != '0' or
                before['parameters']['svc_pm_attempts'] != '10' or before['stats']['success'] != '10'):
            raise ValueError('accepted V12 process/PM predecessor changed')
        service = device.command(['systemctl', 'show', 'ModemManager', '-p', 'Restart', '--value'])
        if service != 'on-abort':
            raise ValueError('authoritative automatic restart policy changed')
        for unit in ('pecm30-ereg-lease-update-v12b-5521', 'pecm30-plugin-update-rollback-5521dcea-ereg-lease-v12.timer'):
            state = device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value'])
            if state not in ('inactive', 'failed'):
                raise ValueError('lease update or independent rollback is still active')
        accepted = BASE / 'package-v12b' / ('upgrade-' + BOOT_ID) / 'accepted'
        if not accepted.is_file():
            raise ValueError('V12 update transaction has not been accepted')
        lease_before = updater.require_durable_lease(device, ORIGINAL_PID)
        if not execute:
            return {'state': 'durable-EREG-crash-preflight-passed', 'MM_killed': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        core.save(EVIDENCE / 'lease-before.json', lease_before)
        result = {'state': 'attempted-once-no-retry', 'boot_id': BOOT_ID, 'MM_before': ORIGINAL_PID,
                  'manual_MM_start': False, 'MD_reset': False, 'SCP_reset': False, 'data_enabled': False}
        try:
            (EVIDENCE / 'SIGKILL-attempt').touch(exist_ok=False)
            device.command(['systemctl', 'kill', '--kill-whom=main', '--signal=SIGKILL', 'ModemManager'])
            deadline = time.monotonic() + 100
            while True:
                try:
                    after = reader.snapshot()
                    current = validate_after(before, after)
                    journal = device.command(['journalctl', '-b', '_PID=' + current, '--no-pager', '-o', 'cat'])
                    native_recovery(journal)
                    lease_after = updater.require_durable_lease(device, current)
                    break
                except (ValueError, OSError, subprocess.SubprocessError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(1)
            (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
            (EVIDENCE / 'original-MM.log').write_text(device.command(
                ['journalctl', '-b', '_PID=' + ORIGINAL_PID, '--no-pager', '-o', 'cat']) + '\n')
            core.save(EVIDENCE / 'after.json', after)
            core.save(EVIDENCE / 'lease-after.json', lease_after)
            result.update(state='MM-SIGKILL-automatic-orphan-restore0-reapply5-readback-and-registration-verified',
                          MM_after=current, actual_native_original_restored=0, actual_native_readback=5,
                          automatic_restart_count=1, native_TX_delta=int(after['parameters']['at_tty_tx_sent_bytes']) -
                          int(before['parameters']['at_tty_tx_sent_bytes']))
            return result
        except BaseException as error:
            result.update(state='failed-no-retry', error=str(error))
            raise
        finally:
            core.save(EVIDENCE / 'result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'MM_killed': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the accepted V12 boot')
    print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
