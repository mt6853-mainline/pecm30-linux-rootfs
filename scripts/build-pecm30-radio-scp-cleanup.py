#!/usr/bin/env python3
"""Package only the tested SCP mapping cleanup over the live template bundle; never deploy it."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-scp-template-20261210/staging'
BASELINE_HASH = '2cb1f81239a7cd72bddb380f2338cc9403fdda0fe9ca06791f30b8ec8e5ed220'
MODULE = ROOT / 'out/pecm30-scp-cleanup-20261210/module/scp-pwr2.ko'
MODULE_HASH = '725cbce86a2625449d243739a7d855172108207ea44eb4709d301c3c8cf158b8'
POLICY = 'idempotent-mapping-unwind-v1'
CHANGED = {'assets/scp-pwr2.ko', 'assets/pins.json'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_change(current, candidate):
    if (set(candidate) != set(current) | {'scp_mapping_cleanup'} or
            candidate['scp_mapping_cleanup'] != POLICY):
        raise ValueError('only the mapping-cleanup annotation may be added')
    if any(candidate[name] != current[name] or type(candidate[name]) is not type(current[name])
           for name in set(current) - {'files'}):
        raise ValueError('installed software, firmware or ownership policy changed')
    if set(candidate['files']) != set(current['files']):
        raise ValueError('asset inventory changed')
    changed = {name for name in current['files'] if candidate['files'][name] != current['files'][name]}
    if changed != CHANGED or candidate['files']['assets/scp-pwr2.ko'] != MODULE_HASH:
        raise ValueError('only the reviewed SCP cleanup module and its pins may change')


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('cleanup package output must be new')
    if digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH or digest(MODULE) != MODULE_HASH:
        raise ValueError('accepted template baseline or reviewed cleanup module changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    vermagic = subprocess.check_output(['modinfo', '-F', 'vermagic', str(MODULE)], text=True)
    if vermagic.split()[0] != current['kernel_release']:
        raise ValueError('SCP cleanup module kernel mismatch')
    parameters = subprocess.check_output(['modinfo', '-p', str(MODULE)], text=True)
    if any(name + ':' not in parameters for name in
           ('use_sensor_template', 'sensor_template_used', 'ap_owns_imu', 'sensor_policy_ready')):
        raise ValueError('original template/ownership interface missing')
    output.mkdir(mode=0o700)
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    assets = output / 'bundle/assets'
    pins = json.loads((assets / 'pins.json').read_text())
    shutil.copyfile(MODULE, assets / 'scp-pwr2.ko')
    pins['scp-pwr2.ko'] = MODULE_HASH
    (assets / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    candidate['scp_mapping_cleanup'] = POLICY
    for name in CHANGED:
        candidate['files'][name] = digest(output / 'bundle' / name)
    validate_change(current, candidate)
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(
        f'{digest(path)}  {path.relative_to(output)}\n' for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-scp-cleanup-20261210/staging')
    print(build(parser.parse_args().output))
