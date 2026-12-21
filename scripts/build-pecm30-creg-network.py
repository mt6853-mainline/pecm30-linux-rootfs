#!/usr/bin/env python3
"""Extend the verified state-only plugin to the modem's native network control port."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-creg-state-20261210/staging'
PLUGIN = ROOT / 'out/pecm30-modemmanager-creg-network-20261210/libmm-plugin-pecm30.so'
BASELINE_HASH = '1bc9de6c59932b1f1dbae648e47af5828bc59d50aeb837b30317976702283d6b'
PLUGIN_HASH = '7d764284c0fcac2b39332378dc887a1b70d7de09b0dd056bd576419f89c76327'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'state-only-native-network-and-parent-ports-v2'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['installed_files'][TARGET] = PLUGIN_HASH
    if candidate != expected:
        raise ValueError('only the reviewed native-network notification plugin may change')


def build(output):
    path = ROOT / 'scripts/build-pecm30-creg-state.py'
    if digest(path) != 'd5c6bf598e8e4afb0f7a96d247dc6b1ed5ba63eb6acddb5ef4e92bff7ad31875':
        raise ValueError('verified full-package builder changed')
    specification = importlib.util.spec_from_file_location('creg_network_package_backend', path)
    backend = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(backend)
    backend.BASELINE, backend.BASELINE_HASH = BASELINE, BASELINE_HASH
    backend.PLUGIN, backend.PLUGIN_HASH, backend.PROFILE = PLUGIN, PLUGIN_HASH, PROFILE
    output = backend.build(output)
    for name in ('build-pecm30-creg-network.py', 'upgrade-pecm30-creg-network.py', 'pecm30-creg-state-live.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-creg-network-20261210/staging')
    print(build(parser.parse_args().output))
