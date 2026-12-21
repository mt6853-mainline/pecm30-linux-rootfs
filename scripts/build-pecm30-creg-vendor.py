#!/usr/bin/env python3
"""Package support for the real vendor CREG query mode 3, preserving the verified owner and transport."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-creg-network-20261210/staging'
PLUGIN = ROOT / 'out/pecm30-modemmanager-creg-vendor-20261210/libmm-plugin-pecm30.so'
BASELINE_HASH = '20658d3b911fc77942fd4a1c2c9b4beb0b0e8296314a714fc7d7a43588ad00a8'
PLUGIN_HASH = 'd783107e866aa64e27a7599a23dc171b437b63e9c2e8006013e6ad0aac465a68'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'native-network-state-only-vendor-mode3-verified-v3'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['installed_files'][TARGET] = PLUGIN_HASH
    if candidate != expected:
        raise ValueError('only the reviewed vendor-mode3 plugin and its CS policy metadata may change')


def build(output):
    path = ROOT / 'scripts/build-pecm30-creg-network.py'
    if digest(path) != '7fc3de637dcc7d4196e497b4904d9f277dd0f20326f15ce7fcb56eeca0f76207':
        raise ValueError('verified network-port package builder changed')
    specification = importlib.util.spec_from_file_location('creg_vendor_package_backend', path)
    backend = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(backend)
    backend.BASELINE, backend.BASELINE_HASH = BASELINE, BASELINE_HASH
    backend.PLUGIN, backend.PLUGIN_HASH, backend.PROFILE = PLUGIN, PLUGIN_HASH, PROFILE
    output = backend.build(output)
    for name in ('build-pecm30-creg-vendor.py', 'upgrade-pecm30-creg-vendor.py', 'pecm30-creg-network-live.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-creg-vendor-20261210/staging')
    print(build(parser.parse_args().output))
