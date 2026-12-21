#!/usr/bin/env python3
"""Read actual post-crash state, admitting only the sealed single automatic MM restart."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path('/var/lib/pecm30-creg-state-20261210/observe-tools-v12')
OBSERVER_HASH = 'fcdb1c126976530415e8d1c2cb1c9bb38018e7664322b3557cc26c409467e592'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed post-crash accessor dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def hardware():
    observer = load('ereg_recovered_observer', SOURCE / 'pecm30-ereg-lease-crash-observe-once.py', OBSERVER_HASH)
    crash = observer.load('ereg_recovered_controller', SOURCE / 'pecm30-ereg-lease-crash-once.py', observer.CRASH_HASH)
    factory = crash.load('ereg_recovered_factory', crash.FACTORY, crash.FACTORY_HASH)
    proof = json.loads((observer.EVIDENCE / 'result.json').read_text())
    if (proof['state'] != 'one-real-MM-SIGKILL-automatic-native-recovery-independently-verified' or
            proof['MM_after'] != observer.RECOVERED_PID or proof['automatic_restart_count'] != 1):
        raise ValueError('independent one-crash acceptance absent')
    before = json.loads((observer.ORIGINAL / 'before.json').read_text())
    core, device, pm, reader = factory.hardware()

    class RecoveredHardware(type(reader)):
        def snapshot(self):
            result = observer.snapshot(core, device, pm, self, before)
            crash.validate_after(before, result)
            return result

    return core, device, pm, RecoveredHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the independently recovered V12 boot')
    core, device, pm, reader = hardware()
    print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
