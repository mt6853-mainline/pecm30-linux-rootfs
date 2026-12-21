#!/usr/bin/env python3
"""Build a plugin-only durable EREG lease delta over the accepted V11 bundle."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-ereg-filter-20261210/staging-v2'
BASELINE_HASH = '67c473c0c167c86f5b417f4cdcf4b91c022fce1c028da2bb3e91083f568eca54'
PLUGIN = ROOT / 'artifacts/pecm30-md-recovery-20261210/ereg-lease-v12-source/libmm-plugin-pecm30.so'
PLUGIN_HASH = '99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'native-EREG-version5-advertised-mode-original0-protected-runtime-lease-v12'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['installed_files'][TARGET] = PLUGIN_HASH
    if candidate != expected:
        raise ValueError('only the durable-lease plugin pin and notification metadata may change')


def build(output):
    path = ROOT / 'scripts/build-pecm30-creg-state.py'
    if digest(path) != 'd5c6bf598e8e4afb0f7a96d247dc6b1ed5ba63eb6acddb5ef4e92bff7ad31875':
        raise ValueError('frozen package backend changed')
    specification = importlib.util.spec_from_file_location('ereg_lease_package_backend', path)
    backend = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(backend)
    backend.BASELINE, backend.BASELINE_HASH = BASELINE, BASELINE_HASH
    backend.PLUGIN, backend.PLUGIN_HASH, backend.PROFILE = PLUGIN, PLUGIN_HASH, PROFILE
    output = backend.build(output)
    for name in ('build-pecm30-ereg-lease.py', 'upgrade-pecm30-ereg-lease.py',
                 'upgrade-pecm30-ereg-filter.py', 'pecm30-ereg-filter-live.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-ereg-lease-20261210/staging-v12')
    print(build(parser.parse_args().output))
