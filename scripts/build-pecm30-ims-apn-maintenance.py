#!/usr/bin/env python3
"""Prepare a pinned local maintenance capsule; never grants approval, deploys or resets."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / 'out/pecm30-ims-apn-cold-20261212/staging-v1'
OUTPUT = ROOT / 'out/pecm30-ims-apn-maintenance-20261212'
DEPENDENCIES = {
    'out/pecm30-modemmanager-creg-state-20261210/staging/pecm30-md-recovery-once.py':
        'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029',
    'out/pecm30-source-clock-once-v3-20261210/pecm30-source-clock-once.py':
        '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e',
    'out/pecm30-recovery-budget-20261210/cold-tools-v1/release-contract.py':
        'c3f251c2d43bac1c9f3102e7fc2211aa6579e85819f78b5edb54ac72abc3f822',
    'artifacts/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py':
        'd92910c875a042ef027574f81be9b52834b72ba81684ff009ebc309865a430ab',
}
IMAGES = {
    'isolated': ('out/pecm30-ims-cold-package-20261211/boot-radio-masked-v1.img',
                 '931af06014b812cd91ae2519c4a8ad026a8b514aabc60692ebbcc9caa3dfdf26'),
    'normal': ('out/pecm30-radio-startup-20261210/boot-rootfs-radio-auto.img',
               'fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37'),
}


def load(path):
    specification = importlib.util.spec_from_file_location('apn_window_build_control', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def build(destination):
    control = load(ROOT / 'scripts/pecm30-ims-apn-maintenance.py')
    for name, expected in {**DEPENDENCIES, **{path: expected for path, expected in IMAGES.values()}}.items():
        path = ROOT / name
        control.protected(path)
        if control.digest(path) != expected:
            raise ValueError('retained hardware dependency or boot image changed: ' + name)
    control.protected(PACKAGE_DIR / 'cold-package.json')
    if control.digest(PACKAGE_DIR / 'cold-package.json') != control.PACKAGE:
        raise ValueError('paired cold package changed')
    manifest = control.read_json(PACKAGE_DIR / 'cold-package.json')
    release = control.load('apn_window_build_release', PACKAGE_DIR / 'pecm30-ims-cold-release.py',
                           manifest['files']['pecm30-ims-cold-release.py'])
    release.verify_package(PACKAGE_DIR, control.PACKAGE)
    if control.digest(PACKAGE_DIR / 'handoff.json') != control.HANDOFF:
        raise ValueError('source handoff changed')
    for name, expected in (('pecm30-ims-maintenance-reboot.py', control.CONTROLLER),
                           ('pecm30-ims-mdota-maintenance.py', control.STOP_CONTROL)):
        control.protected(ROOT / 'scripts' / name)
        if control.digest(ROOT / 'scripts' / name) != expected:
            raise ValueError('reviewed physical shutdown controller changed')
    destination = Path(destination).absolute()
    destination.relative_to(OUTPUT)
    if '..' in destination.parts or destination == OUTPUT or destination.exists() or destination.is_symlink():
        raise ValueError('maintenance output must be a new directory below the fixed output root')
    OUTPUT.mkdir(mode=0o700, exist_ok=True)
    control.protected(destination.parent)
    destination.mkdir(mode=0o700)
    shutil.copytree(PACKAGE_DIR, destination / 'cold-package')
    for name in ('pecm30-ims-apn-maintenance.py', 'pecm30-ims-maintenance-reboot.py', 'pecm30-ims-mdota-maintenance.py'):
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)
        (destination / name).chmod(0o600)
    window = {'version': 1, 'kind': 'pecm30-shared-apn-two-stage-window', 'serial': control.SERIAL,
              'package': control.PACKAGE, 'handoff': control.HANDOFF, 'controller': control.CONTROLLER,
              'stop_control': control.STOP_CONTROL, 'scope': control.SCOPE,
              'files': {str(path.relative_to(destination)): control.digest(path)
                        for path in sorted(destination.rglob('*')) if path.is_file()}}
    release.CORE.save(destination / 'window.json', window)
    window_hash = control.digest(destination / 'window.json')
    control.verify_window(destination, window_hash)
    release.CORE.atomic_bytes(destination / 'SHA256SUMS', ''.join(
        f'{control.digest(path)}  {path.relative_to(destination)}\n'
        for path in sorted(destination.rglob('*')) if path.is_file()).encode())
    reference = release.read_handoff(destination / 'cold-package/handoff.json')
    return {'window': window_hash, 'package': control.PACKAGE, 'source_boot': reference['boot'],
            'source_bundle': reference['bundle'], 'candidate_bundle': manifest['candidate'],
            'retained_dependencies': DEPENDENCIES,
            'boot_images': {name: {'path': path, 'sha256': expected} for name, (path, expected) in IMAGES.items()},
            'authorization_template': {'schema': 'pecm30-apn-maintenance-authorization-v1', 'approved': False,
                'window': window_hash, 'package': control.PACKAGE, 'source_boot': reference['boot'], 'scope': control.SCOPE},
            'hardware_access': False, 'reset_sent': False, 'deployed': False}


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
