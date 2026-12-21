#!/usr/bin/env python3
"""Read-only accessors for the exact CS-state-only bundle and unchanged second MD lease."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
RADIO = Path('/var/lib/pecm30-radio-startup')
PACKAGE = Path('/var/lib/pecm30-creg-state-20261210/package-v1')
MANIFEST_HASH = '1bc9de6c59932b1f1dbae648e47af5828bc59d50aeb837b30317976702283d6b'
PLUGIN_HASH = '6e8a4b228e58d2e93bf786a4c00e4a90a3b1227b2d2f4dde49510fc06d56532d'
RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('verified read-only accessor dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def hardware():
    core = load('creg_live_core', PACKAGE / 'pecm30-md-recovery-once.py',
                'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029')

    class CurrentHardware(core.Hardware):
        def __init__(self):
            self.radio = load('creg_live_radio', RADIO / 'pecm30-radio-boot.py', RADIO_HASH)
            self.radio.protected(RADIO / 'pecm30-radio-boot.py')
            if self.radio.identity() != BOOT_ID or digest(RADIO / 'bundle.json') != MANIFEST_HASH:
                raise ValueError('wrong target, boot or CS-state-only bundle')
            self.radio.verify_bundle()
            if digest(Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')) != PLUGIN_HASH:
                raise ValueError('state-only CS registration plugin changed')
            self.startup = self.radio.load_startup()
            core.validate_owner(self.owner(), 'online2')
            self.startup.resource_owner_status()

    device = CurrentHardware()
    pm = load('creg_live_PM', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
              '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    pm.BOOT_ID, pm.MANIFEST_HASH, pm.RADIO_HASH = BOOT_ID, MANIFEST_HASH, RADIO_HASH

    class OwnerHardware(pm.Hardware):
        def guard(self):
            core.validate_owner(device.owner(), 'online2')
            device.startup.resource_owner_status()
            super().guard()

        def snapshot(self):
            result = super().snapshot()
            result['invariants']['persistent_owner'] = {'instance': 'voltage-sync-v1-' + BOOT_ID, **device.owner()}
            return result

    return core, device, pm, OwnerHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the unchanged second lease')
    core, device, pm, reader = hardware()
    print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
