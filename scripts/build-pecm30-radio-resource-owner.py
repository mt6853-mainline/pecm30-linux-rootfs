#!/usr/bin/env python3
"""Build the full persistent-owner startup trial, preserving the accepted baseline."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-scp-template-20261210/staging'
MODULE = ROOT / 'out/pecm30-md-owner-atf-20261210/module'
SCP = ROOT / 'out/pecm30-scp-cleanup-20261210/module/scp-pwr2.ko'


def build(output):
    specification = importlib.util.spec_from_file_location(
        'owner_package_policy', ROOT / 'scripts/upgrade-pecm30-radio-resource-owner.py')
    policy = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(policy)
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('owner package output must be new')
    if policy.digest(BASELINE / 'bundle/bundle.json') != policy.BASELINE_HASH:
        raise ValueError('accepted template baseline changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if policy.digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    sources = {name: SCP if name == 'assets/scp-pwr2.ko' else MODULE / Path(name).name
               for name in policy.REPLACEMENTS}
    for name, source in sources.items():
        if policy.digest(source) != policy.REPLACEMENTS[name]:
            raise ValueError('reviewed owner asset changed: ' + name)
        if source.suffix == '.ko':
            release = subprocess.check_output(['modinfo', '-F', 'vermagic', str(source)], text=True).split()[0]
            if release != current['kernel_release']:
                raise ValueError('owner module kernel mismatch')
    if subprocess.check_output(['modinfo', '-F', 'depends', str(MODULE / 'pecm30-md-loader.ko')], text=True).strip() != 'pecm30-md-resource-owner':
        raise ValueError('MD does not depend on the persistent owner')
    subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-runtime-test')], check=True)
    for name in ('pecm30-md-stage-start.py', 'pecm30-radio-boot.py'):
        compile((MODULE / name).read_text(), name, 'exec')
    for name, expected in policy.UTILITIES.items():
        if policy.digest(ROOT / 'scripts' / name) != expected:
            raise ValueError('accepted transaction utility changed')
    output.mkdir(mode=0o700)
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    for name, source in sources.items():
        shutil.copyfile(source, output / 'bundle' / name)
    pins_path = output / 'bundle/assets/pins.json'
    old_pins = json.loads(pins_path.read_text())
    pins = dict(old_pins)
    pins.update({Path(name).name: expected for name, expected in policy.REPLACEMENTS.items()
                 if name.startswith('assets/')})
    policy.validate_pins(old_pins, pins)
    pins_path.write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    candidate.update(policy.PROFILE)
    for name in policy.CHANGED | policy.ADDED:
        candidate['files'][name] = policy.digest(output / 'bundle' / name)
    policy.validate_change(current, candidate)
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(BASELINE / 'bundle/pecm30-radio-boot.py', output / 'accepted-radio-boot.py')
    for name in ('upgrade-pecm30-radio-resource-owner.py', *policy.UTILITIES):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').write_text(''.join(
        f'{policy.digest(path)}  {path.relative_to(output)}\n'
        for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-owner-atf-20261210/staging')
    print(build(parser.parse_args().output))
