#!/usr/bin/env python3
"""Revalidate LTE and automatic NR on a sealed source-policy generation without IP traffic."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
GENERATION = 4
SOURCE_ENABLED = '0'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
TOOLS = BASE / 'fallback-LTE-tools-v1'
EVIDENCE = BASE / ('fallback-LTE-generation4-v1-' + BOOT_ID)
FACTORY = BASE / 'managed-fallback-tools-v1/pecm30-managed-source-fallback-state.py'
FACTORY_HASH = '92300c8adc533ca96d33dc2a0712bf868d66e62df327a522528b5588ea8663d9'
ACCEPTED = Path('/var/lib/pecm30-radio-startup-20261210/validate-automatic-lte-once.py')
ACCEPTED_HASH = '54f9eed01bcae7e59067a4948b9c852ed843655dd923269a98ba5c4cae5d1062'
TIMER = 'pecm30-fallback-LTE-restore-v1-5521'
MD = Path('/sys/module/pecm30_md_loader/parameters')
OWNERS = {'ModemManager': ('172382', '0'), 'pecm30-gsm-mux': ('172323', '0')}


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('generation-4 LTE dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def configure(device, reader, acceptance):
    original_guard, original_restore = acceptance.guard, acceptance.restore
    acceptance.BOOT_ID, acceptance.EVIDENCE = BOOT_ID, EVIDENCE / 'registration'

    def guard():
        reader.guard()
        for unit, (pid, restarts) in OWNERS.items():
            for name, expected in (('MainPID', pid), ('NRestarts', restarts), ('ActiveState', 'active')):
                if device.command(['systemctl', 'show', unit, '-p', name, '--value']) != expected:
                    raise ValueError('generation-4 native process identity changed')
        fields = ('svc_pm_attempts', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count',
                  'svc_irq_fault', 'svc_pm_fault', 'md_exceptions', 'md_src_error', 'at_rx_dump')
        if any(device.read(MD / name) != '0' for name in fields):
            raise ValueError('unrecorded generation-4 PM, capture or transport fault')
        if device.read(MD / 'resource_generation') != str(GENERATION) or device.read(MD / 'md_src_lock_en') != SOURCE_ENABLED:
            raise ValueError('actual generation-4 source-disabled transport changed')
        original_guard()

    def restore():
        if (acceptance.EVIDENCE / 'original-allowed-modes-restored').exists():
            return
        if (acceptance.EVIDENCE / 'restore-started').exists():
            raise ValueError('previous mode restoration is uncertain; no replay')
        original_restore()

    acceptance.guard, acceptance.restore = guard, restore


def verify_continuity(before, after):
    expected_owner = dict(before['owner'])
    if SOURCE_ENABLED == '1':
        for name in ('source_requests_on', 'source_requests_off'):
            if int(after['owner'][name]) <= int(before['owner'][name]):
                raise ValueError('managed source traffic did not progress during mode validation')
            expected_owner[name] = after['owner'][name]
    if (after['owner'] != expected_owner or after['owners'] != before['owners'] or
            after['stats'] != before['stats'] or after['records'] != before['records']):
        raise ValueError('LTE round trip changed owner, native processes, PM history or startup records')


def run(core, device, reader, acceptance, execute=False, restore_only=False):
    configure(device, reader, acceptance)
    with device.lock():
        acceptance.guard()
        if restore_only:
            acceptance.restore()
            if (EVIDENCE / 'registration/original-allowed-modes-restored').exists():
                acceptance.command(['systemctl', 'stop', TIMER + '.timer'])
            return {'state': 'generation4-mode-restoration-handler-completed'}
        before = reader.snapshot()
        if EVIDENCE.exists():
            raise FileExistsError('generation-4 LTE campaign already attempted')
        if not execute:
            return {'state': 'generation4-LTE-preflight-passed', 'hardware_changed': False}
        EVIDENCE.mkdir(mode=0o700)
        prefix = 'generation' + str(GENERATION)
        core.save(EVIDENCE / (prefix + '-before.json'), before)
        acceptance.command(['systemd-run', '--unit=' + TIMER, '--on-active=600s',
                            '--timer-property=AccuracySec=1s', '/usr/bin/python',
                            str(TOOLS / 'pecm30-fallback-lte-once.py'), '--restore', '--expect-boot-id', BOOT_ID])
        try:
            previous_arguments = sys.argv
            try:
                sys.argv = [str(ACCEPTED), '--execute']
                acceptance.main()
            finally:
                sys.argv = previous_arguments
            after = reader.snapshot()
            verify_continuity(before, after)
            core.save(EVIDENCE / (prefix + '-after.json'), after)
            result = {'state': 'generation' + str(GENERATION) + '-standard-MM-LTE-and-automatic-NR-roundtrip-verified',
                      'generation': GENERATION, 'owner_reloaded': False, 'new_source_request': SOURCE_ENABLED == '1',
                      'sleep_requested': False, 'data_enabled': False, 'SMS_sent': False, 'calls_placed': False}
            core.save(EVIDENCE / (prefix + '-result.json'), result)
            return result
        finally:
            if (EVIDENCE / 'registration/original-allowed-modes-restored').exists():
                acceptance.command(['systemctl', 'stop', TIMER + '.timer'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--restore', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.restore)):
        print(json.dumps({'hardware_access': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual generation-4 fallback boot')
    factory = load('generation4_LTE_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    for path in (TOOLS / 'pins.json', TOOLS / 'pecm30-fallback-lte-once.py', ACCEPTED):
        device.radio.protected(path)
    pins = json.loads((TOOLS / 'pins.json').read_text())
    if (set(pins) != {'pecm30-fallback-lte-once.py'} or
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != pins['pecm30-fallback-lte-once.py']):
        raise ValueError('protected generation-4 LTE controller changed')
    acceptance = load('generation4_LTE_accepted', ACCEPTED, ACCEPTED_HASH)
    print(json.dumps(run(core, device, reader, acceptance, arguments.execute, arguments.restore), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
