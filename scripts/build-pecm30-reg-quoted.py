#!/usr/bin/env python3
"""Package CS policy readback on the native network port, outside generic URC filtering."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-ecreg-query-20261210/staging'
PLUGIN = ROOT / 'out/pecm30-modemmanager-reg-quoted-20261210/libmm-plugin-pecm30.so'
BASELINE_HASH = 'c6d4f1cfbd88e9afe35aafd0cc1018a455553a62efbdcb9dedadc38e568ad58b'
PLUGIN_HASH = '74c2cd3e900fbcab60576251de50588c700c02054faae5568cd38998bff74fca'
TARGET = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
PROFILE = {'CS_registration_notifications': 'native-quoted-EMDVER-version-and-original-EREG-read-only-query-v10'}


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
    for name in ('build-pecm30-reg-quoted.py', 'upgrade-pecm30-reg-quoted.py', 'pecm30-ecreg-query-live.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-modemmanager-reg-quoted-20261210/staging')
    print(build(parser.parse_args().output))
