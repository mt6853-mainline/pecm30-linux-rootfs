#!/usr/bin/env python3
"""Read-only independent witness of the already completed logind debug cycle; never requests another sleep."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
SOURCE = BASE / 'logind-tools-v13'
CONTROLLER_HASH = '7f7557265a3ed10f23157364b4d6bb503c7249cfffa70fa4c70c4cac2b99b920'
JOURNAL_HASH = 'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee'
EVIDENCE = BASE / ('logind-devices-witness-v13-' + BOOT_ID)


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed logind witness dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def run(execute=False):
    original = load('logind_original_controller', SOURCE / 'pecm30-logind-radio-test.py', CONTROLLER_HASH)
    journal_helper = load('logind_actual_invocation', SOURCE / 'pecm30-logind-radio-journal.py', JOURNAL_HASH)
    factory = original.load('logind_witness_factory', original.FACTORY, original.FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    with device.lock():
        state = dict(line.split('=', 1) for line in original.command(['systemctl', 'show', 'pecm30-logind-devices-v13-5521',
            '-p', 'ActiveState', '-p', 'MainPID', '-p', 'ExecMainStatus']).splitlines())
        if state != {'ActiveState': 'failed', 'MainPID': '0', 'ExecMainStatus': '1'}:
            raise ValueError('original logind controller is not terminal with its preserved observer error')
        failure = json.loads((original.EVIDENCE / 'result.json').read_text())
        if failure['state'] != 'failed-no-retry' or failure['error'] != 'systemd sleep invocation identity is absent':
            raise ValueError('original logind failure is not the identified inactive-unit property error')
        if not (original.EVIDENCE / 'logind-request-attempt').is_file() or not (original.EVIDENCE / 'cleanup-verified').is_file():
            raise ValueError('original request or verified cleanup evidence absent')
        if original.property_value(original.TIMER + '.timer', 'ActiveState') != 'inactive':
            raise ValueError('original cleanup timer remains active')
        before = json.loads((original.EVIDENCE / 'before.json').read_text())
        after = original.capture(core, device, pm, reader, before)
        pm.verify(before, after, 'devices')
        if (after['parameters']['svc_pm_attempts'] != '11' or after['stats']['success'] != '11' or
                after['modem']['dbus-path'] != '/org/freedesktop/ModemManager1/Modem/1' or
                after['invariants']['owners']['ModemManager']['MainPID'] != '68345' or
                after['invariants']['owners']['ModemManager']['NRestarts'] != '1'):
            raise ValueError('only the one recorded full-MM logind debug transition is permitted')
        cursor = json.loads((original.EVIDENCE / 'journal-cursor.json').read_text())['cursor']
        journal = original.command(['journalctl', '-b', '_PID=68345', '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
        native = original.native_resume(journal)
        sleep_journal = original.command(['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor,
                                          '--no-pager', '-o', 'json'])
        invocation = journal_helper.invocation_from_journal(sleep_journal)
        ownership = json.loads((original.RUNTIME / 'target-ownership.json').read_text())
        for name in original.TARGETS:
            if (original.mask_identity(Path('/etc/systemd/system') / name) != ownership['targets'][name]['mask'] or
                    (original.CONTROL / name).exists() or (original.CONTROL / name).is_symlink() or
                    original.property_value(name, 'LoadState') != 'masked'):
                raise ValueError('original persistent mask identity or runtime override cleanup is not verified')
        if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
            raise ValueError('PM or RTC remains owned')
        if not execute:
            return {'state': 'completed-logind-cycle-independent-read-only-preflight-passed', 'new_sleep_requested': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        core.save(EVIDENCE / 'after.json', after)
        (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
        (EVIDENCE / 'systemd-sleep.jsonl').write_text(sleep_journal + '\n')
        core.save(EVIDENCE / 'runtime-ownership.json', ownership)
        result = {'state': 'one-logind-devices-full-MM-recreate-and-actual-resume-EREG5-independently-verified',
                  'boot_id': BOOT_ID, 'real_sleep': False, 'new_sleep_requested': False, 'MM_restart': False,
                  'MD_reset': False, 'SCP_reset': False, 'data_enabled': False,
                  'systemd_sleep_invocation': invocation, 'persistent_mask_inodes_unchanged': True,
                  'original_controller_failure_sha256': core.digest(original.EVIDENCE / 'result.json'),
                  'modem_before': before['modem']['dbus-path'], 'modem_after': after['modem']['dbus-path'],
                  'native_TX_delta': int(after['parameters']['at_tty_tx_sent_bytes']) -
                  int(before['parameters']['at_tty_tx_sent_bytes']), **native}
        core.save(EVIDENCE / 'result.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes_to_hardware': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the recorded logind devices cycle')
    print(json.dumps(run(True), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
