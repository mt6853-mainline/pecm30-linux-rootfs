#!/usr/bin/env python3
"""Run fresh online-MD PM stages and one RTC-protected deep cycle for the second owner lease."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a'
BASE = Path('/var/lib/pecm30-md-voltage-sync-20261210')
INSTANCE = 'voltage-sync-v1-' + BOOT_ID
HELPERS = {
    'pecm30-md-voltage-repeat-once.py': '0ae593a93b265003207235f922f447c576e4a13617825df11b5446e8364b6222',
    'pecm30-radio-pm-test.py': '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055',
    'pecm30-radio-deep-test.py': 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250',
    'pecm30-radio-sleep-series.py': 'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92',
}


def helpers():
    modules = []
    for name, expected in HELPERS.items():
        path = SOURCE / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('accepted lifecycle/PM implementation changed: ' + name)
        specification = importlib.util.spec_from_file_location('voltage_pm_' + name.replace('-', '_'), path)
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        modules.append(module)
    return modules


def configure(pm, single):
    pm.BOOT_ID = single.BOOT_ID = BOOT_ID
    pm.MANIFEST_HASH = MANIFEST_HASH
    pm.RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'


def owner_hardware(core, device, pm):
    class OwnerHardware(pm.Hardware):
        def guard(self):
            core.validate_owner(device.owner(), 'online2')
            device.startup.resource_owner_status()
            super().guard()

        def snapshot(self):
            result = super().snapshot()
            result['invariants']['persistent_owner'] = {'instance': INSTANCE, **device.owner()}
            return result

    return OwnerHardware()


def preflight(core, device, pm, single, hardware):
    core.validate_owner(device.owner(), 'online2')
    hardware.guard()
    single.idle_policy(hardware, pm)
    if hardware.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another RTC owner exists')
    result = json.loads((BASE / ('modes-generation2-' + BOOT_ID) / 'result.json').read_text())
    context = json.loads((BASE / ('modes-generation2-' + BOOT_ID) / 'owner-instance-context.json').read_text())
    if (result.get('LTE_MM_mode_and_registration_verified') is not True or
            result['state'] != 'automatic-boot-MM-LTE-and-NR-roundtrip-verified' or
            context['owner_instance'] != INSTANCE or context['generation'] != 2):
        raise ValueError('second-generation LTE/NR predecessor not proven')
    for unit in ('pecm30-voltage-modes-5521', 'pecm30-voltage-modes-restore-' + BOOT_ID[:8] + '.timer'):
        if hardware.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
            raise ValueError('mode validation or restoration is still active')
    parent = pm.BASE / BOOT_ID
    if any((parent / stage).exists() for stage in pm.STAGES):
        raise ValueError('PM acceptance on this boot was already attempted')
    before = hardware.snapshot()
    if (any(before['parameters'][name] != '0' for name in pm.COUNTERS) or
            before['stats']['success'] != '0' or before['stats']['fail'] != '0'):
        raise ValueError('fresh zero PM baseline is absent; old acceptance cannot be reused')
    if before['modem']['generic']['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none':
        raise ValueError('original automatic mode was not restored')
    if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
        raise ValueError('insufficient evidence headroom')
    return before


def continuous(pm, before, previous):
    if (before['invariants'] != previous['invariants'] or
            any(before['parameters'][name] != previous['parameters'][name] for name in pm.COUNTERS) or
            any(before['stats'][name] != previous['stats'][name] for name in ('success', 'fail'))):
        raise ValueError('unrecorded PM activity or resource owner change between stages')


def run(core, device, pm, single, series, hardware, execute=False, base=BASE):
    before = preflight(core, device, pm, single, hardware)
    if not execute:
        return {'state': 'voltage-sync-generation2-PM-preflight-passed', 'sleep_requested': False}
    evidence = base / ('PM-generation2-' + BOOT_ID)
    evidence.mkdir(mode=0o700)
    result = {'boot_id': BOOT_ID, 'manifest_sha256': MANIFEST_HASH, 'owner_instance': INSTANCE,
              'generation': 2, 'state': 'attempted-once-no-retry', 'completed': [],
              'data_enabled': False, 'SMS_sent': False, 'calls_placed': False, 'owner_reloaded': False}
    pm.save(evidence / 'before.json', before)
    try:
        for stage in pm.STAGES:
            continuous(pm, hardware.snapshot(), before)
            pm.run(stage, BOOT_ID, hardware=hardware)
            before = json.loads((pm.BASE / BOOT_ID / stage / 'after.json').read_text())
            result['completed'].append('pm_test=' + stage)
        continuous(pm, hardware.snapshot(), before)
        result['deep'] = single.run(BOOT_ID, hardware=hardware, pm=pm, base=evidence, execute=True)
        result['completed'].append('deep-RTC-15s')
        result['native_progress'] = series.native_progress(hardware, pm, evidence)
        core.validate_owner(device.owner(), 'online2')
        pm.save(evidence / 'after.json', hardware.snapshot())
        result['state'] = 'generation2-four-PM-stages-and-real-deep-RTC-native-progress-verified'
        return result
    except BaseException as error:
        result.update(state='failed-no-automatic-retry', error=str(error))
        raise
    finally:
        pm.save(evidence / 'result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the verified second-generation boot')
    repeat, pm, single, series = helpers()
    configure(pm, single)
    core, continuation = repeat.load_tools()
    device = continuation.hardware(core, continuation.load_original())
    hardware = owner_hardware(core, device, pm)
    result = run(core, device, pm, single, series, hardware, arguments.execute)
    print(json.dumps({name: value for name, value in result.items() if name != 'native_progress'}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
