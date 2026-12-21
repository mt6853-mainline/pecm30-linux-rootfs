#!/usr/bin/env python3
"""Read the corrected cold boot's stock runtime and logger without IPC, cursor or power writes."""

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-source-coldboot-20261210')
FACTORY = BASE / 'observe-v1/pecm30-source-cold-state.py'
FACTORY_HASH = '58880a975d1980c66ebfb5b9e69b6cff9084bea9ed4ae3ec66d04f04afe1b185'
OBSERVER = Path('/var/lib/pecm30-radio-stock-profile-20261210/validate-stock-boot-once.py')
OBSERVER_HASH = '45250ed1a442fe38c4b953234c45fbb9014d662cf480106f79606aef68b8ca1a'
EVIDENCE = BASE / 'stock-evidence-v1'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('actual corrected cold stock dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def run():
    factory = load('corrected_cold_stock_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    device.radio.protected(OBSERVER)
    observer = load('corrected_cold_stock_observer', OBSERVER, OBSERVER_HASH)
    observer.BOOT_ID, observer.BASE = BOOT_ID, EVIDENCE
    observer.MODULE_HASH = 'fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a'
    observer.WRAPPER_HASH = '76136560d138bd3cea212514825e019edacd46e964da60dd3b7c9bc4050c067c'
    with device.lock():
        before = reader.snapshot()
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        observer.capture('after-modes')
        after = reader.snapshot()
        if any(after[name] != before[name] for name in ('owners', 'modules', 'records', 'stats')):
            raise ValueError('read-only stock capture changed actual ownership or PM history')
        core.save(EVIDENCE / 'after.json', after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print('{"hardware_access":false,"IPC_sent":false}')
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the corrected cold boot')
    run()


if __name__ == '__main__':
    os.umask(0o077)
    main()
