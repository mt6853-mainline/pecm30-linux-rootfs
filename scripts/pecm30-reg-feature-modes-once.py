#!/usr/bin/env python3
"""Revalidate LTE and automatic NR on the exact rolled-back CS-notification bundle."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
EVIDENCE = Path('/var/lib/pecm30-creg-state-20261210') / ('LTE-NR-reg-feature-v10-' + BOOT_ID)
FACTORY = Path('/var/lib/pecm30-creg-state-20261210/observe-tools-v10/pecm30-reg-feature-live.py')
FACTORY_HASH = '74e88bf2fd4a159fdeed169f93867aa588921e617de054e22bd1641633eebec9'
MODES_HASH = '2c3a1ca833a39f22325b012c1f846c670055eaf3d3f853c0b91170a22ae6f925'
MANIFEST_HASH = 'e67dcb1ec32cf60eadbac1279f330ebd264383fb7b4a0a9fb55c8c9dbd785ed7'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen notification-baseline mode dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def configure(core, hardware, acceptance):
    original_guard = acceptance.guard
    acceptance.BOOT_ID, acceptance.EVIDENCE = BOOT_ID, EVIDENCE

    def guard():
        core.validate_owner(hardware.owner(), 'online2')
        if core.digest(core.RADIO / 'bundle.json') != MANIFEST_HASH:
            raise ValueError('rolled-back notification baseline changed')
        hardware.startup.resource_owner_status()
        for unit, expected in (('ModemManager', '50720'), ('pecm30-gsm-mux', '21362')):
            if hardware.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != expected:
                raise ValueError('native process changed during mode validation')
        for name, expected in {'svc_pm_attempts': '5', 'svc_pm_resumes': '5', 'svc_pm_noirq_count': '4',
                               'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_rx_dump': '0'}.items():
            if hardware.read(core.PARAMETERS / name) != expected:
                raise ValueError('another PM or capture controller changed the baseline')
        original_guard()

    acceptance.guard = guard
    original_command = acceptance.command
    old_timer = 'pecm30-voltage-modes-restore-' + BOOT_ID[:8]
    new_timer = 'pecm30-reg-feature-modes-restore-' + BOOT_ID[:8]

    def command(arguments):
        converted = [argument.replace(old_timer, new_timer) if argument in
                     ('--unit=' + old_timer, old_timer + '.timer') else argument for argument in arguments]
        converted = [str(Path(__file__).resolve()) if argument ==
                     str(SOURCE / 'pecm30-md-voltage-modes-once.py') else argument for argument in converted]
        return original_command(converted)

    acceptance.command = command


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
        parser.error('--expect-boot-id must name the unchanged second lease')
    factory = load('creg_modes_live_factory', FACTORY, FACTORY_HASH)
    core, hardware, pm, reader = factory.hardware()
    modes = load('creg_modes_frozen', SOURCE / 'pecm30-md-voltage-modes-once.py', MODES_HASH)
    acceptance = modes.load('creg_modes_accepted', modes.ACCEPTED, modes.ACCEPTED_HASH)
    modes.BOOT_ID, modes.EVIDENCE = BOOT_ID, EVIDENCE
    modes.configure = configure
    result = modes.run(core, hardware, acceptance, arguments.restore)
    if not arguments.restore:
        core.save(EVIDENCE / 'notification-package-context.json', {
            'manifest_sha256': MANIFEST_HASH, 'MM_PID': '50720', 'MUX_PID': '21362',
            'automatic_boot_retested': False, 'CS_policy_verified': False,
            'SMS_sent': False, 'calls_placed': False, 'data_enabled': False})
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
