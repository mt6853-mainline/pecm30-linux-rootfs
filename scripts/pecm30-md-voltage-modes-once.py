#!/usr/bin/env python3
"""Run the accepted standard-MM LTE/NR test on the verified second voltage-sync lease."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-md-voltage-sync-20261210')
EVIDENCE = BASE / ('modes-generation2-' + BOOT_ID)
ACCEPTED = Path('/var/lib/pecm30-radio-startup-20261210/validate-automatic-lte-once.py')
ACCEPTED_HASH = '54f9eed01bcae7e59067a4948b9c852ed843655dd923269a98ba5c4cae5d1062'
REPEAT_HASH = '0ae593a93b265003207235f922f447c576e4a13617825df11b5446e8364b6222'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('accepted mode or lifecycle helper changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def configure(core, hardware, acceptance):
    original_guard = acceptance.guard
    acceptance.BOOT_ID = BOOT_ID
    acceptance.EVIDENCE = EVIDENCE

    def guard():
        core.validate_owner(hardware.owner(), 'online2')
        if core.digest(core.RADIO / 'bundle.json') != '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a':
            raise ValueError('verified voltage-sync bundle changed')
        hardware.startup.resource_owner_status()
        original_guard()

    acceptance.guard = guard


def run(core, hardware, acceptance, restore_only=False):
    configure(core, hardware, acceptance)
    timer = 'pecm30-voltage-modes-restore-' + BOOT_ID[:8]
    with hardware.lock():
        acceptance.guard()
        if restore_only:
            if not (EVIDENCE / 'original-allowed-modes-restored').exists():
                acceptance.restore()
            return {'state': 'mode-restoration-handler-completed'}
        if EVIDENCE.exists():
            raise FileExistsError('second-generation mode validation was already attempted')
        acceptance.command(['systemd-run', '--unit=' + timer, '--on-active=600s',
                            '--timer-property=AccuracySec=1s', '/usr/bin/python3', str(Path(__file__).resolve()),
                            '--restore', '--expect-boot-id', BOOT_ID])
        try:
            previous_arguments = sys.argv
            try:
                sys.argv = [str(ACCEPTED), '--execute']
                acceptance.main()
            finally:
                sys.argv = previous_arguments
            core.validate_owner(hardware.owner(), 'online2')
            core.save(EVIDENCE / 'owner-instance-context.json', {
                'owner_instance': 'voltage-sync-v1-' + BOOT_ID, 'generation': 2,
                'owner_reloaded': False, 'test': 'standard-MM-LTE-to-automatic-NR',
                'automatic_kernel_boot_retested': False, 'data_enabled': False,
                'SMS_sent': False, 'calls_placed': False})
            return {'state': 'same-owner-second-generation-MM-LTE-and-NR-roundtrip-verified'}
        finally:
            if (EVIDENCE / 'original-allowed-modes-restored').exists():
                acceptance.command(['systemctl', 'stop', timer + '.timer'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--restore', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.restore):
        print(json.dumps({'hardware_access': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the verified second voltage-sync generation')
    repeat = load('voltage_modes_lifecycle', SOURCE / 'pecm30-md-voltage-repeat-once.py', REPEAT_HASH)
    core, continuation = repeat.load_tools()
    hardware = continuation.hardware(core, continuation.load_original())
    hardware.radio.protected(ACCEPTED)
    acceptance = load('voltage_modes_accepted', ACCEPTED, ACCEPTED_HASH)
    print(json.dumps(run(core, hardware, acceptance, arguments.restore), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
