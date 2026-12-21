#!/usr/bin/env python3
"""One standard-MM LTE/automatic-NR regression after independently witnessed durable-lease recovery."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('LTE-NR-EREG-lease-v12-' + BOOT_ID)
FACTORY = BASE / 'observe-tools-v12/pecm30-ereg-lease-live.py'
FACTORY_HASH = 'd840e9c84d874aa7f5b3ec51fd0f15c9ebfd912cfda2e1ba4c7bf1001b4c5651'
MANIFEST_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
MODES_HASH = '2c3a1ca833a39f22325b012c1f846c670055eaf3d3f853c0b91170a22ae6f925'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen post-recovery LTE dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def configure(core, hardware, acceptance):
    original_guard, original_command = acceptance.guard, acceptance.command
    acceptance.BOOT_ID, acceptance.EVIDENCE = BOOT_ID, EVIDENCE

    def guard():
        core.validate_owner(hardware.owner(), 'online2')
        hardware.startup.resource_owner_status()
        if core.digest(core.RADIO / 'bundle.json') != MANIFEST_HASH:
            raise ValueError('deployed durable lease bundle changed')
        for unit, pid, restarts in (('ModemManager', '68345', '1'), ('pecm30-gsm-mux', '21362', '0')):
            if (hardware.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != pid or
                    hardware.command(['systemctl', 'show', unit, '-p', 'NRestarts', '--value']) != restarts):
                raise ValueError('exact post-crash native process changed')
        for name, expected in {'svc_pm_attempts': '10', 'svc_pm_resumes': '10', 'svc_pm_noirq_count': '8',
                               'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_rx_dump': '0'}.items():
            if hardware.read(core.PARAMETERS / name) != expected:
                raise ValueError('unrecorded PM/capture/fault activity')
        original_guard()

    acceptance.guard = guard
    old_timer = 'pecm30-voltage-modes-restore-' + BOOT_ID[:8]
    new_timer = 'pecm30-ereg-lease-modes-restore-' + BOOT_ID[:8]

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
        parser.error('--expect-boot-id must name the independently recovered V12 boot')
    factory = load('ereg_lease_modes_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    predecessor = BASE / ('EREG-MM-crash-observed-v12-' + BOOT_ID) / 'result.json'
    proof = json.loads(predecessor.read_text())
    if (proof['state'] != 'one-real-MM-SIGKILL-automatic-native-recovery-independently-verified' or
            proof['MM_after'] != '68345' or proof['automatic_restart_count'] != 1 or proof['new_SIGKILL_sent'] is not False):
        raise ValueError('independent actual crash recovery predecessor absent')
    modes = load('ereg_lease_modes_backend', SOURCE / 'pecm30-md-voltage-modes-once.py', MODES_HASH)
    acceptance = modes.load('ereg_lease_modes_validator', modes.ACCEPTED, modes.ACCEPTED_HASH)
    modes.BOOT_ID, modes.EVIDENCE, modes.configure = BOOT_ID, EVIDENCE, configure
    result = modes.run(core, device, acceptance, arguments.restore)
    if not arguments.restore:
        core.save(EVIDENCE / 'durable-lease-package-context.json', {
            'manifest_sha256': MANIFEST_HASH, 'MM_PID': '68345', 'MM_NRestarts': 1, 'MUX_PID': '21362',
            'automatic_boot_retested': False, 'actual_crash_recovery_predecessor_sha256': core.digest(predecessor),
            'SMS_sent': False, 'calls_placed': False, 'data_enabled': False})
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
