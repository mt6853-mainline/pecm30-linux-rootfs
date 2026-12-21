#!/usr/bin/env python3
"""Bind the frozen read-only accessor to the exact native-network CS-notification bundle."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = 'e67dcb1ec32cf60eadbac1279f330ebd264383fb7b4a0a9fb55c8c9dbd785ed7'
PLUGIN_HASH = '74c2cd3e900fbcab60576251de50588c700c02054faae5568cd38998bff74fca'
FACTORY = Path('/var/lib/pecm30-creg-state-20261210/observe-tools-v1/pecm30-creg-state-live.py')
FACTORY_HASH = 'f3cba847a64e154b4e2f883e85274096e642863840a7dcf04cd2897fc1176463'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('frozen native-network observer dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def hardware():
    factory = load('native_network_live_base', FACTORY, FACTORY_HASH)
    factory.MANIFEST_HASH, factory.PLUGIN_HASH = MANIFEST_HASH, PLUGIN_HASH
    return factory.hardware()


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
