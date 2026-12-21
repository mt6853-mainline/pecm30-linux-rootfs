#!/usr/bin/env python3
"""Add the fixed own-device board-data source without modifying firmware images or the AP IMU policy."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-md-unowned-ims-20261210/staging'
MODULE = ROOT / 'out/pecm30-scp-template-20261210/module'


def build(output):
    specification = importlib.util.spec_from_file_location('template_update', ROOT / 'scripts/upgrade-pecm30-radio-scp-template.py')
    update = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(update)
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('template output must be new')
    if (update.digest(BASELINE / 'bundle/bundle.json') != update.BASELINE_HASH or
            update.digest(MODULE / 'scp-pwr2.ko') != update.MODULE_HASH or
            update.digest(MODULE / 'pecm30-md-runtime-test') != update.WRAPPER_HASH):
        raise ValueError('accepted baseline or reviewed template module changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'), (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if update.digest(parent / name.lstrip('/')) != expected:
                raise ValueError('baseline asset changed: ' + name)
    parameters = subprocess.check_output(['modinfo', '-p', str(MODULE / 'scp-pwr2.ko')], text=True)
    if any(name + ':' not in parameters for name in ('use_sensor_template', 'sensor_template_used', 'ap_owns_imu')):
        raise ValueError('template status interface missing')
    subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-runtime-test')], check=True)
    output.mkdir()
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    assets = output / 'bundle/assets'
    pins = json.loads((assets / 'pins.json').read_text())
    for name in ('scp-pwr2.ko', 'pecm30-md-runtime-test'):
        shutil.copyfile(MODULE / name, assets / name)
        pins[name] = update.digest(assets / name)
    (assets / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    for name in update.CHANGED:
        candidate['files'][name] = update.digest(output / 'bundle' / name)
    candidate['scp_sensor_template'] = update.TEMPLATE_HASH
    update.validate_change(current, candidate)
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    for name in ('upgrade-pecm30-radio-scp-template.py', *update.UTILITIES):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').write_text(''.join(f'{update.digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-scp-template-20261210/staging')
    print(build(parser.parse_args().output))
