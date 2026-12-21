#!/usr/bin/env python3
"""Read-only accessors for the exact deployed V12 durable notification lease bundle."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
MANIFEST_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
PLUGIN_HASH = '99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b'
FACTORY = Path('/var/lib/pecm30-creg-state-20261210/package-v12b/pecm30-ereg-filter-live.py')
FACTORY_HASH = '850394957a1fda76c2e3317b7701953474f07a705743faa7907f7e6024d3f229'


def hardware():
    if hashlib.sha256(FACTORY.read_bytes()).hexdigest() != FACTORY_HASH:
        raise ValueError('frozen current-bundle observer changed')
    specification = importlib.util.spec_from_file_location('ereg_lease_live_base', FACTORY)
    factory = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(factory)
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
        parser.error('--expect-boot-id must name the accepted V12 boot')
    core, device, pm, reader = hardware()
    print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
