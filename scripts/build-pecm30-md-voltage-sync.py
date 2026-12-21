#!/usr/bin/env python3
"""Package the startup-only voltage resynchronization as a complete verified bundle delta."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-md-owner-atf-20261210/staging'
MODULE = ROOT / 'out/pecm30-md-voltage-sync-20261210/module'
BASELINE_HASH = '8199ef7fd2c9e65d9039da4e9fa579dab7846b59bc1a5b627e09aacecea871b0'
MODULE_HASH = '3aa131aff1536f67cfcf309eb14a70e2bbca7cfae07791eb54c8ee5481332358'
OWNER_NAME = 'assets/pecm30-md-resource-owner.ko'
PROFILE = {'startup_voltage_reapply': 'regulator-sync-before-MD-power-on-v1'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate, original_pins, candidate_pins):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['files'][OWNER_NAME] = MODULE_HASH
    expected['files']['assets/pins.json'] = candidate['files']['assets/pins.json']
    if candidate != expected or candidate['files']['assets/pins.json'] == current['files']['assets/pins.json']:
        raise ValueError('only the reviewed owner, pins and startup-voltage profile may change')
    if candidate_pins != {**original_pins, 'pecm30-md-resource-owner.ko': MODULE_HASH}:
        raise ValueError('unrelated startup pin changed')


def owner_exports(path):
    return [line.split()[:2] + line.split()[3:] for line in path.read_text().splitlines()
            if line.split()[2] == 'pecm30-md-resource-owner']


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('voltage-sync output must be new')
    if digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH:
        raise ValueError('accepted first-lease baseline changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('accepted baseline asset changed: ' + name)
    owner = MODULE / 'pecm30-md-resource-owner.ko'
    if digest(owner) != MODULE_HASH:
        raise ValueError('reviewed voltage-sync owner changed')
    release = subprocess.check_output(['modinfo', '-F', 'vermagic', str(owner)], text=True).split()[0]
    if release != current['kernel_release']:
        raise ValueError('candidate owner kernel mismatch')
    if subprocess.check_output(['modinfo', '-F', 'depends', str(owner)], text=True).strip():
        raise ValueError('owner must not depend on its MD client')
    if owner_exports(MODULE / 'Module.symvers') != owner_exports(BASELINE.parent / 'module/Module.symvers'):
        raise ValueError('published owner API changed')
    output.mkdir(mode=0o700)
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    shutil.copyfile(owner, output / 'bundle' / OWNER_NAME)
    pins_path = output / 'bundle/assets/pins.json'
    original_pins = json.loads(pins_path.read_text())
    candidate_pins = {**original_pins, owner.name: MODULE_HASH}
    pins_path.write_text(json.dumps(candidate_pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    candidate.update(PROFILE)
    candidate['files'][OWNER_NAME] = MODULE_HASH
    candidate['files']['assets/pins.json'] = digest(pins_path)
    validate_delta(current, candidate, original_pins, candidate_pins)
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-voltage-sync-20261210/staging')
    print(build(parser.parse_args().output))
