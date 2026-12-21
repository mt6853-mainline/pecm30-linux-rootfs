#!/usr/bin/env python3
"""Build the complete plugin-only state-notification delta over the verified voltage-sync bundle."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-md-voltage-sync-20261210/staging'
PLUGIN = ROOT / 'out/pecm30-modemmanager-creg-state-20261210/libmm-plugin-pecm30.so'
BASELINE_HASH = '6aea2bd22c4561fe42e88c988b731d9cc4c044eb3206739b8a428041ea88808a'
PLUGIN_HASH = '6e8a4b228e58d2e93bf786a4c00e4a90a3b1227b2d2f4dde49510fc06d56532d'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'state-only-preserve-EPS-location-v1'}
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['installed_files'][TARGET] = PLUGIN_HASH
    if candidate != expected:
        raise ValueError('only the reviewed MM plugin pin and CS notification metadata may change')


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('CREG package output must be new')
    if digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH or digest(PLUGIN) != PLUGIN_HASH:
        raise ValueError('verified baseline or reviewed plugin changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    if digest(ROOT / 'scripts/upgrade-pecm30-radio-plugin.py') != UTILITY_HASH:
        raise ValueError('verified plugin transaction utility changed')
    output.mkdir(mode=0o700)
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    shutil.copyfile(PLUGIN, output / 'install' / TARGET.lstrip('/'))
    candidate = json.loads(json.dumps(current))
    candidate.update(PROFILE)
    candidate['installed_files'][TARGET] = PLUGIN_HASH
    validate_delta(current, candidate)
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    for name in ('upgrade-pecm30-radio-plugin.py', 'upgrade-pecm30-creg-state.py',
                 'build-pecm30-creg-state.py', 'pecm30-md-recovery-once.py', 'pecm30-md-after-enospc.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-creg-state-20261210/staging')
    print(build(parser.parse_args().output))
