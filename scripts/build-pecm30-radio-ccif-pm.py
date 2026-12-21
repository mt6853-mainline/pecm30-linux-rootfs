#!/usr/bin/env python3
"""Build an explicit IRQ/PM trial; never replace the accepted stock or default startup package."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-radio-stock-profile-20261210/staging'
MODULE = ROOT / 'out/pecm30-md-ccif-pm-20261210/module'
BASELINE_HASH = '7514af5ac24d5aa73bed8551a5ca11a3fa084b7c7b2e121f399f329476825c37'
MODULE_HASH = 'f7892b11816af24707891908d456c2bffe0aefde49524d0191ffb3baab33d428'
WRAPPER_HASH = 'ca51edc76fc5f67099a178a6f61e4312465d535974be970e986e3d08ea33f2b0'
CHANGED = {'assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test', 'assets/pins.json'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('IRQ/PM trial output must be new')
    if (digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH or
            digest(MODULE / 'pecm30-md-loader.ko') != MODULE_HASH or
            digest(MODULE / 'pecm30-md-runtime-test') != WRAPPER_HASH):
        raise ValueError('accepted stock baseline or reviewed IRQ/PM candidate changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    parameters = subprocess.check_output(['modinfo', '-p', str(MODULE / 'pecm30-md-loader.ko')], text=True)
    for name in ('service_irq', 'svc_irq_active', 'svc_irq_fault', 'svc_pm_fault',
                 'svc_pm_preparing', 'svc_pm_suspended', 'svc_pm_noirq', 'svc_pm_worker_idle'):
        if name + ':' not in parameters:
            raise ValueError('candidate lacks IRQ/PM status: ' + name)
    subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-runtime-test')], check=True)
    output.mkdir()
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    assets = output / 'bundle/assets'
    pins = json.loads((assets / 'pins.json').read_text())
    for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test'):
        shutil.copyfile(MODULE / name, assets / name)
        pins[name] = digest(assets / name)
    (assets / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    for name in CHANGED:
        candidate['files'][name] = digest(output / 'bundle' / name)
    candidate['ccif_event_service'] = True
    candidate['online_md_pm'] = 'candidate-unverified'
    candidate['tty_atomic_tx_ready'] = False
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    sums = ''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                   for path in sorted(output.rglob('*')) if path.is_file())
    (output / 'SHA256SUMS').write_text(sums)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-ccif-pm-20261210/staging-v3')
    print(build(parser.parse_args().output))


if __name__ == '__main__':
    main()
