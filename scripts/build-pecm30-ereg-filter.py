#!/usr/bin/env python3
"""Package CS policy readback on the native network port, outside generic URC filtering."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-reg-quoted-20261210/staging'
PLUGIN = ROOT / 'out/pecm30-modemmanager-ereg-filter-20261210/libmm-plugin-pecm30.so'
BASELINE_HASH = 'e67dcb1ec32cf60eadbac1279f330ebd264383fb7b4a0a9fb55c8c9dbd785ed7'
PLUGIN_HASH = '0cadd10f6338eaf5e561011eae14298f24fefb6c181b9f76c76eb8f12065e746'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'native-EREG-version5-advertised-9-or-5-original0-restore-v11'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    expected['installed_files'][TARGET] = PLUGIN_HASH
    if candidate != expected:
        raise ValueError('only the native network CS policy plugin and its metadata may change')


def build(output):
    path = ROOT / 'scripts/build-pecm30-creg-state.py'
    if digest(path) != 'd5c6bf598e8e4afb0f7a96d247dc6b1ed5ba63eb6acddb5ef4e92bff7ad31875':
        raise ValueError('verified package backend changed')
    specification = importlib.util.spec_from_file_location('creg_native_package_backend', path)
    backend = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(backend)
    backend.BASELINE, backend.BASELINE_HASH = BASELINE, BASELINE_HASH
    backend.PLUGIN, backend.PLUGIN_HASH, backend.PROFILE = PLUGIN, PLUGIN_HASH, PROFILE
    output = backend.build(output)
    for name in ('build-pecm30-ereg-filter.py', 'upgrade-pecm30-ereg-filter.py', 'pecm30-reg-feature-live.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-ereg-filter-20261210/staging')
    print(build(parser.parse_args().output))
