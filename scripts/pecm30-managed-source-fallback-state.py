#!/usr/bin/env python3
"""Observe the actual software-gate rejection and completed generation-4 fallback without replay."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210/managed-source-v1')
EVIDENCE = BASE / ('attempt-' + BOOT_ID)
CONTROLLER_HASH = '5f48e06a5daafd54aab0c0841e54d3c6a95ec24b4d6052cde7601b51914366e4'
RUNTIME_LOG_HASH = '69b1ca22ad27673558d98ae2bce9e4e60065ed772658146ee1cc76067be23d50'
RECORDS = {'before.json': 'df36000d4c9f5fa2994b9e115a6dec2a03e04cb666b5905ff77b4df5e85f7d3e',
           'result.json': '2e82a7a705654b25d80c7398bf878e4cdff5f26683008087b4f008083df010e1',
           'fallback-online.json': '1331078c76d1bab4fbfb2cdb613ebe81f87ae7e5e2b787e63b22ffc895d93d05',
           'managed-failure.json': 'b2d75c97e1d626cf0f204bf8d1177a841b95d881ed0bb3ece8119c6cf8bd0191',
           'original-released.json': 'c4c14823b06776130bd23cb94dea2268469f1174bdfa78103415eaa5bf019181',
           'fallback-cold-before-release.json': '5aee12c5014f19b1c735473c72c46b7c828e80b7a941fbfb40603661c7744a18',
           'fallback-released.json': '9842bbe200b77b572d91e54ec0dffd8fb14899bac402f050b6621cf5bb0bb1fc',
           'fallback-start.json': '7c898ce6289a5d56d02e1f539f2fd22b1e67abefdb92de4c662c47b4e7435b79'}


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('actual managed-source fallback dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def classify(controller, source, read):
    runtime_log = read('managed-start/runtime.log')
    if hashlib.sha256(runtime_log.encode()).hexdigest() != RUNTIME_LOG_HASH:
        raise ValueError('actual managed-start diagnostic changed')
    documents = {}
    for name, expected in RECORDS.items():
        data = read(name)
        if hashlib.sha256(data.encode()).hexdigest() != expected:
            raise ValueError('actual managed-source record changed')
        documents[name] = json.loads(data)
    result, before, after = documents['result.json'], documents['before.json'], documents['fallback-online.json']
    rejected = documents['managed-failure.json']['snapshot']['owner']
    cold, released = documents['fallback-cold-before-release.json'], documents['fallback-released.json']
    if (result['state'] != 'managed-source-failed-ordered-source-disabled-fallback-registered' or
            any(result[name] for name in ('owner_reloaded', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed')) or
            rejected['generation'] != '3' or rejected['fault_events'] != '0' or rejected['source_error'] != '0' or
            rejected['source_pending'] != 'Y' or int(rejected['source_requests_on']) < 1 or
            'balanced source-idle owner snapshot is unavailable' not in runtime_log):
        raise ValueError('preserved software sampling failure without a hardware source fault is unproved')
    for snapshot in (documents['original-released.json'], cold, released):
        source.verify_MD_off(snapshot['registers'])
        source.verify_SCP_reset(snapshot['registers'])
        source.verify_source_idle(snapshot['registers'])
    if (cold['owner']['source_requests_on'] != '5300' or cold['owner']['source_requests_off'] != '5300' or
            cold['owner']['source_pending'] != 'N' or cold['owner']['fault_events'] != '0' or
            released['owner']['generation'] != '3' or released['owner']['released_generation'] != '3' or
            any(released['owner'][name] != '0' for name in ('clock_enables', 'rail_enables', 'refcnt'))):
        raise ValueError('actual boot-source balance or full generation-3 resource release is unproved')
    controller.verify_online_owner(after['owner'], documents['fallback-start.json'])
    if (after['owner']['generation'] != '4' or after['MD_source_lock_enabled'] != '0' or
            after['records'] != before['invariants']['records'] or after['stats'] != before['stats']):
        raise ValueError('source-disabled generation-4 fallback continuity is unproved')
    return {'state': 'managed-startup-idle-sampling-rejected-cold-fallback-generation4-registered',
            'generation3_completed_source_pairs': 5300, 'hardware_source_faults': 0,
            'managed_native_registration_verified': False, 'source_disabled_fallback_registered': True,
            'generation': 4, 'released_generation': 3, 'driver_PM_epoch': 0, 'kernel_PM_success': 17,
            'new_sleep_requested': False, 'new_hardware_attempt': False}


def hardware():
    controller = load('actual_managed_source_controller', BASE / 'pecm30-managed-source-once.py', CONTROLLER_HASH)
    source, device = controller.hardware()
    device.assets()
    for name in (*RECORDS, 'managed-start/runtime.log'):
        device.radio.protected(EVIDENCE / name)
    accepted = classify(controller, source, lambda name: (EVIDENCE / name).read_text())
    original = json.loads((EVIDENCE / 'before.json').read_text())
    context = json.loads((EVIDENCE / 'fallback-start.json').read_text())
    baseline = json.loads((EVIDENCE / 'fallback-online.json').read_text())
    core = source.load('fallback_current_core', BASE.parent / 'package-v1/pecm30-md-recovery-once.py',
                       'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029')
    pm = source.load('fallback_current_PM', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
                     '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    pm.BOOT_ID, pm.MANIFEST_HASH = BOOT_ID, source.MANIFEST_HASH
    pm.RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'

    class FallbackHardware(pm.Hardware):
        def guard(self):
            device.policy()
            if device.stable_owner() != baseline['owner']:
                raise ValueError('accepted fallback owner or PM generation changed')
            for unit in ('pecm30-managed-source-v1-5521', controller.TIMER + '.timer'):
                if device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
                    raise ValueError('managed-source controller or audit timer is still active')

        def snapshot(self):
            self.guard()
            result = device.online(context, original)
            if result['owners'] != baseline['owners'] or result['modem']['dbus-path'] != baseline['modem']['dbus-path']:
                raise ValueError('accepted fallback native owner changed')
            result['managed_source_acceptance'] = accepted
            return result

    return core, device, pm, FallbackHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_hardware_attempt': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual managed-source fallback boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
