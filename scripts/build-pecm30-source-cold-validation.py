#!/usr/bin/env python3
"""Seal standard-MM LTE validation to the actual corrected cold boot, not an old same-boot generation."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BOOT = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
RECEIPT = ROOT / 'artifacts/pecm30-md-recovery-20261210/source-coldboot-host-v2/new-boot-accepted.json'
RECEIPT_HASH = '2e22500fa3cc4bb430309791abd1464449684cb8beae76971b0b6473f7ff4131'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed actual cold LTE specialization changed')
    return source.replace(before, after)


def build(destination):
    if digest(RECEIPT) != RECEIPT_HASH:
        raise ValueError('actual corrected cold-boot witness changed')
    destination.mkdir(mode=0o700)
    observer, modes = destination / 'observe-v1', destination / 'LTE-tools-v1'
    observer.mkdir(mode=0o700)
    modes.mkdir(mode=0o700)
    state = ROOT / 'scripts/pecm30-source-cold-state.py'
    shutil.copyfile(state, observer / state.name)
    shutil.copyfile(RECEIPT, observer / RECEIPT.name)
    source = (ROOT / 'scripts/pecm30-fallback-lte-once.py').read_text()
    source = replace_once(source, "BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'", "BOOT_ID = '" + BOOT + "'")
    source = replace_once(source, 'GENERATION = 4', 'GENERATION = 1')
    source = replace_once(source, "SOURCE_ENABLED = '0'", "SOURCE_ENABLED = '1'")
    source = replace_once(source, "BASE = Path('/var/lib/pecm30-creg-state-20261210')",
                          "BASE = Path('/var/lib/pecm30-source-coldboot-20261210')")
    source = replace_once(source, "TOOLS = BASE / 'fallback-LTE-tools-v1'", "TOOLS = BASE / 'LTE-tools-v1'")
    source = replace_once(source, "EVIDENCE = BASE / ('fallback-LTE-generation4-v1-' + BOOT_ID)",
                          "EVIDENCE = BASE / ('LTE-corrected-cold-v1-' + BOOT_ID)")
    source = replace_once(source, "FACTORY = BASE / 'managed-fallback-tools-v1/pecm30-managed-source-fallback-state.py'",
                          "FACTORY = BASE / 'observe-v1/pecm30-source-cold-state.py'")
    source = replace_once(source, "FACTORY_HASH = '92300c8adc533ca96d33dc2a0712bf868d66e62df327a522528b5588ea8663d9'",
                          "FACTORY_HASH = '" + digest(state) + "'")
    source = replace_once(source, "TIMER = 'pecm30-fallback-LTE-restore-v1-5521'", "TIMER = 'pecm30-cold-LTE-restore-v1-86fd'")
    source = replace_once(source, "OWNERS = {'ModemManager': ('172382', '0'), 'pecm30-gsm-mux': ('172323', '0')}",
                          "OWNERS = {'ModemManager': ('2896', '0'), 'pecm30-gsm-mux': ('2867', '0')}")
    source = source.replace('generation-4', 'corrected-cold-generation1').replace('generation4', 'generation1')
    path = modes / 'pecm30-fallback-lte-once.py'
    path.write_text(source)
    pins = {path.name: digest(path)}
    (modes / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    for path in destination.rglob('*'):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return {'observer': digest(state), **pins}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
