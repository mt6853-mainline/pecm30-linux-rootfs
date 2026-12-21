#!/usr/bin/env python3
"""Package the compiled recovery-budget plugin over the exact actual PM7 startup assets."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-source-startup-20261210/staging-v4-fixed-argv'
PLUGIN = ROOT / 'out/pecm30-recovery-budget-20261210/candidate-v1/libmm-plugin-pecm30.so'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(destination):
    path = ROOT / 'scripts/upgrade-pecm30-recovery-budget.py'
    specification = importlib.util.spec_from_file_location('budget_package_policy', path)
    policy = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(policy)
    if digest(BASELINE / 'bundle/bundle.json') != policy.OLD_HASH or digest(PLUGIN) != policy.PLUGIN_HASH:
        raise ValueError('actual PM7 bundle or reviewed recovery-budget plugin changed')
    original = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((original['files'], BASELINE / 'bundle'), (original['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('actual PM7 baseline asset changed')
    for name, expected in (('upgrade-pecm30-radio-plugin.py', policy.UTILITY_HASH),
                           ('upgrade-pecm30-ereg-filter.py', policy.NATIVE_HASH),
                           ('upgrade-pecm30-ereg-lease.py', policy.LEASE_HASH)):
        if digest(ROOT / 'scripts' / name) != expected:
            raise ValueError('frozen plugin transaction dependency changed')
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700)
    for name in ('bundle', 'install'):
        shutil.copytree(BASELINE / name, destination / name)
    shutil.copyfile(PLUGIN, destination / 'install' / str(policy.TARGET).lstrip('/'))
    candidate = json.loads(json.dumps(original))
    candidate.update(policy.PROFILE)
    candidate['installed_files'][str(policy.TARGET)] = policy.PLUGIN_HASH
    policy.validate_delta(original, candidate)
    (destination / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(BASELINE / 'bundle/bundle.json', destination / 'accepted-bundle.json')
    for name in ('upgrade-pecm30-recovery-budget.py', 'upgrade-pecm30-radio-plugin.py',
                 'upgrade-pecm30-ereg-filter.py', 'upgrade-pecm30-ereg-lease.py'):
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)
    (destination / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(destination)}\n'
                                                   for path in sorted(destination.rglob('*')) if path.is_file()))
    return {'manifest_sha256': digest(destination / 'bundle/bundle.json'), 'plugin_sha256': digest(PLUGIN),
            'controller_sha256': digest(destination / 'upgrade-pecm30-recovery-budget.py')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
