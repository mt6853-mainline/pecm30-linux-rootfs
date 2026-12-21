#!/usr/bin/env python3
"""Observe the actual generation-5 managed-source startup without replay or fixed request counters."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210/managed-source-generation5-v1')
EVIDENCE = BASE / ('attempt-' + BOOT_ID)
CONTROLLER_HASH = '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd'
RECORDS = {'result.json': 'd8f19ed7e3326be412b46fb7bde16497c3d9a1f236ffe327dcf37e53db2da417',
           'original-released.json': 'f958f3c60acf44bc95669e984a92af443a63b5ad4c99bd28b9e0424d5ff410aa',
           'managed-start.json': '2d52d0c26d8ab3e8d0e76d8203be75ed9c9f61a02108f83970f32e07a5b2d655',
           'managed-online.json': 'dbb0939823b7eb32734bf63d124d202a7a9762443688039d11666455d5f16afb',
           'before.json': '10059612dd090893d6e68e3b099fa397d7f1a60dff3e2b7354c5e6ea2076fed1'}


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('actual generation-5 managed dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def classify(controller, source, read):
    documents = {}
    for name, expected in RECORDS.items():
        content = read(name)
        if hashlib.sha256(content.encode()).hexdigest() != expected:
            raise ValueError('actual generation-5 managed evidence changed')
        documents[name] = json.loads(content)
    result, released, context, baseline, original = (documents[name] for name in RECORDS)
    if (result['state'] != 'same-owner-generation5-managed-source-and-native-registration-verified' or
            any(result[name] for name in ('owner_reloaded', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed')) or
            context['generation'] != 5 or context['source_enabled'] is not True or
            context['released_owner'] != released['owner'] or released['owner']['generation'] != '4' or
            released['owner']['released_generation'] != '4' or
            any(released['owner'][name] != '0' for name in ('refcnt', 'clock_enables', 'rail_enables'))):
        raise ValueError('actual generation-4 release and generation-5 managed startup are unproved')
    source.verify_MD_off(released['registers'])
    source.verify_SCP_reset(released['registers'])
    source.verify_source_idle(released['registers'])
    controller.verify_online_owner(baseline['owner'], context)
    if (baseline['MD_source_lock_enabled'] != '1' or baseline['owner']['source_requests_on'] != '7043' or
            baseline['owner']['source_requests_off'] != '7043' or baseline['owner']['fault_events'] != '0' or
            baseline['stats'] != original['stats'] or baseline['records'] != original['invariants']['records'] or
            any(value['NRestarts'] != '0' for value in baseline['owners'].values())):
        raise ValueError('actual managed native registration or preserved PM history is unproved')
    return documents


def hardware():
    controller = load('actual_generation5_controller', BASE / 'pecm30-managed-source-once.py', CONTROLLER_HASH)
    source, device = controller.hardware()
    device.assets()
    for name in RECORDS:
        device.radio.protected(EVIDENCE / name)
    documents = classify(controller, source, lambda name: (EVIDENCE / name).read_text())
    original, context, baseline = (documents[name] for name in ('before.json', 'managed-start.json', 'managed-online.json'))
    core = source.load('generation5_core', BASE.parent / 'package-v1/pecm30-md-recovery-once.py',
                       'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029')
    pm = source.load('generation5_PM', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
                     '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    pm.BOOT_ID, pm.MANIFEST_HASH = BOOT_ID, source.MANIFEST_HASH
    pm.RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'

    class ManagedReader(pm.Hardware):
        def guard(self):
            device.policy()
            owner = device.stable_owner()
            controller.verify_online_owner(owner, context)
            if int(owner['source_requests_on']) < 7043:
                raise ValueError('actual managed source request history regressed')
            for unit, fields in baseline['owners'].items():
                for name, expected in fields.items():
                    if device.command(['systemctl', 'show', unit, '-p', name, '--value']) != expected:
                        raise ValueError('actual generation-5 native process changed')
            for unit in ('pecm30-managed-source-generation5-v1-5521', controller.TIMER + '.timer'):
                if device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
                    raise ValueError('generation-5 controller or audit timer remains live')

        def snapshot(self):
            self.guard()
            result = device.online(context, original)
            if result['owners'] != baseline['owners'] or result['modem']['dbus-path'] != baseline['modem']['dbus-path']:
                raise ValueError('actual generation-5 native registration owner changed')
            result['managed_source_acceptance'] = {'generation': 5, 'released_generation': 4,
                'managed_native_registration_verified': True, 'startup_completed_source_pairs': 7043,
                'driver_PM_epoch': 0, 'kernel_PM_success': 17, 'new_hardware_attempt': False}
            return result

    return core, device, pm, ManagedReader()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_hardware_attempt': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual generation-5 managed boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
