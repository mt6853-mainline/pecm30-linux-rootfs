#!/usr/bin/env python3
"""One MM-only restart proving native EREG restoration and fresh capability/readback on return."""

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
EVIDENCE = BASE / ('EREG-MM-cycle-v11-' + BOOT_ID)
FACTORY = BASE / 'observe-tools-v11/pecm30-ereg-filter-live.py'
FACTORY_HASH = '850394957a1fda76c2e3317b7701953474f07a705743faa7907f7e6024d3f229'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed native MM cycle dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def invariant_without_MM(snapshot):
    result = json.loads(json.dumps(snapshot['invariants']))
    result['owners'].pop('ModemManager')
    return result


def native_restore(journal):
    lease = 'native EREG lease requested original mode 0 target 5 on network DLCI3'
    restored = 'native EREG original mode 0 restored on network DLCI3'
    if lease not in journal or journal.find(restored, journal.rfind(lease)) < 0:
        raise ValueError('MM stop did not prove native EREG original0 restoration')


def run(execute=False):
    factory = load('ereg_cycle_live', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    with device.lock():
        before = reader.snapshot()
        if (before['invariants']['owners']['ModemManager']['MainPID'] != '54702' or
                before['invariants']['owners']['pecm30-gsm-mux']['MainPID'] != '21362' or
                before['parameters']['svc_pm_attempts'] != '5' or device.read(core.PARAMETERS / 'at_rx_dump') != '0'):
            raise ValueError('native cycle predecessor or PM/trace owner changed')
        modes = json.loads((BASE / ('LTE-NR-EREG-filter-v11-' + BOOT_ID) / 'result.json').read_text())
        if not modes.get('LTE_MM_mode_and_registration_verified') or modes['state'] != 'automatic-boot-MM-LTE-and-NR-roundtrip-verified':
            raise ValueError('new native-filter package LTE/NR regression is not complete')
        if not execute:
            return {'state': 'EREG-native-cycle-preflight-passed', 'MM_restart_requested': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        result = {'state': 'attempted-once-no-retry', 'boot_id': BOOT_ID, 'MM_before': '54702',
                  'MD_reset': False, 'SCP_reset': False, 'data_enabled': False}
        try:
            (EVIDENCE / 'restart-attempt').touch(exist_ok=False)
            device.command(['systemctl', 'restart', 'ModemManager'], timeout=100)
            deadline = time.monotonic() + 70
            while True:
                try:
                    after = reader.snapshot()
                    break
                except (ValueError, OSError, subprocess.SubprocessError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(1)
            current = after['invariants']['owners']['ModemManager']['MainPID']
            if current in ('0', '54702') or invariant_without_MM(after) != invariant_without_MM(before):
                raise ValueError('only the MM process may change in this cycle')
            if after['parameters']['svc_pm_attempts'] != '5':
                raise ValueError('unrecorded PM activity during MM cycle')
            journal = device.command(['journalctl', '-b', '_PID=54702', '--no-pager', '-o', 'cat'])
            native_restore(journal)
            (EVIDENCE / 'original-MM.log').write_text(journal + '\n')
            journal = device.command(['journalctl', '-b', '_PID=' + current, '--no-pager', '-o', 'cat'])
            for message in ('native EREG feature gate REG_REPORT_MODE version 5',
                            'native EREG advertised mask 0x3f selects mode 5',
                            'native EREG lease requested original mode 0 target 5',
                            'native EREG policy readback mode 5'):
                if message not in journal:
                    raise ValueError('new MM did not prove original0 and actual readback5')
            (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
            core.save(EVIDENCE / 'after.json', after)
            result.update(state='native-MM-stop-restored0-and-new-MM-readback5-verified', MM_after=current,
                          original_mode_restored=0, actual_native_readback=5)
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
        print(json.dumps({'hardware_access': False, 'MM_restart_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the unchanged second lease')
    print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
