#!/usr/bin/env python3
"""Run the frozen standard-MM LTE/NR regression with exact source-on/off=1 ownership guards."""

import argparse
import json
import os
from pathlib import Path
from types import SimpleNamespace


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
SOURCE = Path(__file__).resolve().parent
EVIDENCE = BASE / ('LTE-NR-source-clock-v1-' + BOOT_ID)
FACTORY = BASE / 'source-success-tools-v1/pecm30-source-clock-state.py'
FACTORY_HASH = '40a844d3cbf121331837f6fe7848375f5af4dcb469fcb32f3fd6f6a19941c172'
MODES_HASH = '2c3a1ca833a39f22325b012c1f846c670055eaf3d3f853c0b91170a22ae6f925'
TIMER = 'pecm30-source-modes-restore-v1-5521'


def configure(device, reader, acceptance):
    original_guard, original_command = acceptance.guard, acceptance.command
    acceptance.BOOT_ID, acceptance.EVIDENCE = BOOT_ID, EVIDENCE

    def guard():
        reader.guard()
        for unit, pid, restarts in (('ModemManager', '68345', '1'), ('pecm30-gsm-mux', '21362', '0')):
            if (device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != pid or
                    device.command(['systemctl', 'show', unit, '-p', 'NRestarts', '--value']) != restarts):
                raise ValueError('source-clock native processes changed during mode validation')
        for name, expected in {'svc_pm_attempts': '17', 'svc_pm_resumes': '17', 'svc_pm_noirq_count': '14',
                               'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_rx_dump': '0'}.items():
            if device.read('/sys/module/pecm30_md_loader/parameters/' + name) != expected:
                raise ValueError('unrecorded source-clock PM/trace/fault activity')
        original_guard()

    def command(arguments):
        old_timer = 'pecm30-voltage-modes-restore-' + BOOT_ID[:8]
        converted = [argument.replace(old_timer, TIMER) if argument in
                     ('--unit=' + old_timer, old_timer + '.timer') else argument for argument in arguments]
        converted = [str(Path(__file__).resolve()) if argument ==
                     str(SOURCE / 'pecm30-md-voltage-modes-once.py') else argument for argument in converted]
        if converted[0] == 'mmcli' and '-m' in converted:
            position = converted.index('-m') + 1
            if converted[position] != '0':
                raise ValueError('frozen mode validator changed its modem selector')
            converted[position] = '/org/freedesktop/ModemManager1/Modem/7'
        return original_command(converted)

    acceptance.guard, acceptance.command = guard, command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--restore', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.restore):
        print(json.dumps({'hardware_access': False, 'data_enabled': False, 'new_source_request': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual source-clock success boot')
    import hashlib
    import importlib.util

    if hashlib.sha256(FACTORY.read_bytes()).hexdigest() != FACTORY_HASH:
        raise ValueError('actual source-clock observer changed')
    specification = importlib.util.spec_from_file_location('source_clock_modes_factory', FACTORY)
    factory = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(factory)
    core, device, pm, reader = factory.hardware()
    expected_owner = json.loads((factory.EVIDENCE / 'after.json').read_text())['invariants']['persistent_owner']
    expected_owner.pop('instance')

    def validate_owner(status, phase):
        if phase != 'online2' or status != expected_owner:
            raise ValueError('exact source-clock on/off=1 generation-2 owner changed')

    adapter = SimpleNamespace(validate_owner=validate_owner, save=core.save, digest=core.digest)
    modes = factory.load('source_modes_frozen', SOURCE / 'pecm30-md-voltage-modes-once.py', MODES_HASH)
    acceptance = modes.load('source_modes_actual_validator', modes.ACCEPTED, modes.ACCEPTED_HASH)
    modes.BOOT_ID, modes.EVIDENCE = BOOT_ID, EVIDENCE
    modes.configure = lambda accepted_core, hardware, backend: configure(device, reader, backend)
    result = modes.run(adapter, device, acceptance, arguments.restore)
    if not arguments.restore:
        core.save(EVIDENCE / 'source-clock-context.json', {'source_requests_on': 1, 'source_requests_off': 1,
                  'manifest_sha256': pm.MANIFEST_HASH, 'automatic_boot_retested': False,
                  'new_source_request': False, 'data_enabled': False})
        core.save(EVIDENCE / 'source-health-after.json', reader.snapshot())
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
