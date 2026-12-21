#!/usr/bin/env python3
"""Seal LTE validation to the actual managed generation-5 result and native service identities."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = Path('/var/lib/pecm30-creg-state-20261210')
OBSERVER = ROOT / 'scripts/pecm30-managed-generation5-state.py'
OBSERVER_HASH = 'cd08beffc2c1dd02e114bef6032e3c5e2a2886d92ed5ab87b12f8eff5fe2de81'


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed generation-5 LTE specialization changed')
    return source.replace(before, after)


def build(destination, evidence):
    if hashlib.sha256(OBSERVER.read_bytes()).hexdigest() != OBSERVER_HASH:
        raise ValueError('reviewed actual generation-5 observer changed')
    specification = importlib.util.spec_from_file_location('managed_validation_observer', OBSERVER)
    observer = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(observer)
    for name, expected in observer.RECORDS.items():
        if hashlib.sha256((evidence / name).read_bytes()).hexdigest() != expected:
            raise ValueError('actual generation-5 managed predecessor changed')
    baseline = json.loads((evidence / 'managed-online.json').read_text())
    controller = (ROOT / 'scripts/pecm30-fallback-lte-once.py').read_text()
    controller = replace_once(controller, 'GENERATION = 4\n', 'GENERATION = 5\n')
    controller = replace_once(controller, "SOURCE_ENABLED = '0'\n", "SOURCE_ENABLED = '1'\n")
    controller = replace_once(controller, "TOOLS = BASE / 'fallback-LTE-tools-v1'\n", "TOOLS = BASE / 'managed-LTE-tools-v1'\n")
    controller = replace_once(controller, "EVIDENCE = BASE / ('fallback-LTE-generation4-v1-' + BOOT_ID)\n",
                              "EVIDENCE = BASE / ('managed-LTE-generation5-v1-' + BOOT_ID)\n")
    controller = replace_once(controller, "FACTORY = BASE / 'managed-fallback-tools-v1/pecm30-managed-source-fallback-state.py'\n",
                              "FACTORY = BASE / 'managed-online-tools-v1/pecm30-managed-generation5-state.py'\n")
    controller = replace_once(controller, "FACTORY_HASH = '92300c8adc533ca96d33dc2a0712bf868d66e62df327a522528b5588ea8663d9'\n",
                              "FACTORY_HASH = '" + OBSERVER_HASH + "'\n")
    controller = replace_once(controller, "TIMER = 'pecm30-fallback-LTE-restore-v1-5521'\n",
                              "TIMER = 'pecm30-managed-LTE-restore-v1-5521'\n")
    owners = {unit: (fields['MainPID'], fields['NRestarts']) for unit, fields in baseline['owners'].items()}
    controller = replace_once(controller, "OWNERS = {'ModemManager': ('172382', '0'), 'pecm30-gsm-mux': ('172323', '0')}\n",
                              'OWNERS = ' + repr(owners) + '\n')
    destination.mkdir(mode=0o700)
    online, modes = destination / 'managed-online-tools-v1', destination / 'managed-LTE-tools-v1'
    online.mkdir(mode=0o700)
    modes.mkdir(mode=0o700)
    (online / OBSERVER.name).write_bytes(OBSERVER.read_bytes())
    name = 'pecm30-fallback-lte-once.py'
    (modes / name).write_text(controller)
    pins = {name: hashlib.sha256((modes / name).read_bytes()).hexdigest()}
    (modes / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    for path in destination.rglob('*'):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return {'observer': OBSERVER_HASH, **pins}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--managed-evidence', required=True, type=Path)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.destination, arguments.managed_evidence), indent=2, sort_keys=True))
