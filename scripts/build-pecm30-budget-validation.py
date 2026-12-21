#!/usr/bin/env python3
"""Bind a distinct standard-MM LTE round trip to the actual warm budget-plugin deployment and PM7."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-source-coldboot-20261210/validation-v1/LTE-tools-v1/pecm30-fallback-lte-once.py'
SOURCE_HASH = '1df3dda4beeb6f13c1efa68d8642711e72a67652f2721f25821316b51f958004'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed budget-plugin LTE specialization site changed')
    return source.replace(before, after)


def build(destination):
    if digest(SOURCE) != SOURCE_HASH:
        raise ValueError('actual cold LTE controller changed')
    destination.mkdir(mode=0o700)
    state = ROOT / 'scripts/pecm30-budget-plugin-state.py'
    observer, modes = destination / 'observe-v1', destination / 'LTE-tools-v1'
    observer.mkdir(mode=0o700)
    modes.mkdir(mode=0o700)
    shutil.copyfile(state, observer / state.name)
    source = SOURCE.read_text()
    source = replace(source, "BASE = Path('/var/lib/pecm30-source-coldboot-20261210')",
                     "BASE = Path('/var/lib/pecm30-recovery-budget-20261210')")
    source = replace(source, "EVIDENCE = BASE / ('LTE-corrected-cold-v1-' + BOOT_ID)",
                     "EVIDENCE = BASE / ('LTE-budget-plugin-v1-' + BOOT_ID)")
    source = replace(source, "FACTORY = BASE / 'observe-v1/pecm30-source-cold-state.py'",
                     "FACTORY = BASE / 'observe-v1/pecm30-budget-plugin-state.py'")
    source = replace(source, "FACTORY_HASH = '58880a975d1980c66ebfb5b9e69b6cff9084bea9ed4ae3ec66d04f04afe1b185'",
                     "FACTORY_HASH = '" + digest(state) + "'")
    source = replace(source, "TIMER = 'pecm30-cold-LTE-restore-v1-86fd'", "TIMER = 'pecm30-budget-LTE-restore-v1-86fd'")
    source = replace(source, "'ModemManager': ('2896', '0')", "'ModemManager': ('30291', '0')")
    source = replace(source, "if any(device.read(MD / name) != '0' for name in fields):",
                     "expected_PM = {'svc_pm_attempts': '7', 'svc_pm_suspends': '7', 'svc_pm_resumes': '7', 'svc_pm_noirq_count': '6'}\n"
                     "        if any(device.read(MD / name) != expected_PM.get(name, '0') for name in fields):")
    source = source.replace('corrected-cold-generation1', 'budget-plugin-generation1').replace('source-disabled transport', 'source-managed transport')
    path = modes / 'pecm30-fallback-lte-once.py'
    path.write_text(source)
    (modes / 'pins.json').write_text(json.dumps({path.name: digest(path)}, indent=2, sort_keys=True) + '\n')
    for path in destination.rglob('*'):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return {'observer': digest(state), 'controller': digest(modes / 'pecm30-fallback-lte-once.py')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
