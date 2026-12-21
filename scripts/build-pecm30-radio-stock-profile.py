#!/usr/bin/env python3
"""Build a separate next-boot stock CCISM profile without changing the accepted baseline."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-radio-auto-recovery-20261210/staging'
MODULE = ROOT / 'out/pecm30-radio-stock-profile-20261210/module'
BASELINE_HASH = 'f1253cd7c693c3ea7f7ee7ec88f96f14ba3e1c5060c3ba32c1f76e1adf8fb69c'
MODULE_HASH = 'f323133ad5ad2598e1194fc5f44e29e22226e209dcc1af95f9bae299fa264d73'
WRAPPER_HASH = 'c28d984092340b7e32b4ffc66e545aafc53c84894e37951853b2c11c7904e8ef'
CHANGED = {'assets/pecm30-md-loader.ko', 'assets/pecm30-md-runtime-test', 'assets/pins.json'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('stock profile output must be new')
    if (digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH or
            digest(MODULE / 'pecm30-md-loader.ko') != MODULE_HASH or
            digest(MODULE / 'pecm30-md-runtime-test') != WRAPPER_HASH):
        raise ValueError('accepted baseline or tested module changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'),
                          (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    parameters = subprocess.check_output(['modinfo', '-p', str(MODULE / 'pecm30-md-loader.ko')], text=True)
    if 'ccism_scp_supported:' not in parameters:
        raise ValueError('candidate module lacks negotiated profile status')
    subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-runtime-test')], check=True)
    shutil.copytree(BASELINE, output)
    for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test'):
        shutil.copyfile(MODULE / name, output / 'bundle/assets' / name)
    assets = output / 'bundle/assets'
    pins = json.loads((assets / 'pins.json').read_text())
    for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test'):
        pins[name] = digest(assets / name)
    (assets / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    for name in CHANGED:
        candidate['files'][name] = digest(output / 'bundle' / name)
    candidate['ccism_boundary_snapshots'] = False
    candidate['scp_ccism_profile'] = 'stock-not-negotiated'
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(ROOT / 'scripts/upgrade-pecm30-radio-stock-profile.py', output / 'upgrade-pecm30-radio-stock-profile.py')
    (output / 'SHA256SUMS').unlink()
    sums = ''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                   for path in sorted(output.rglob('*')) if path.is_file())
    (output / 'SHA256SUMS').write_text(sums)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-radio-stock-profile-20261210/staging')
    print(build(parser.parse_args().output))


if __name__ == '__main__':
    main()
