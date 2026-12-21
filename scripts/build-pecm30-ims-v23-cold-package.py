#!/usr/bin/env python3
"""Build the pinned offline v23 cold package from v22 and an explicit protected handoff."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'out/pecm30-ims-cold-package-20261211/staging-v2'
NATIVE = ROOT / 'out/pecm30-ims-policy-20261211/mm-candidate-v2'
OUTPUT = ROOT / 'out/pecm30-ims-v23-cold-20261211'
SPECIFICATION = importlib.util.spec_from_file_location('ims_v23_cold_build', ROOT / 'scripts/pecm30-ims-v23-cold-release.py')
RELEASE = importlib.util.module_from_spec(SPECIFICATION)
exec(compile(SPECIFICATION.loader.get_data(SPECIFICATION.origin), SPECIFICATION.origin, 'exec'), RELEASE.__dict__)


def build(destination, handoff):
    core = RELEASE.CORE
    predecessor = RELEASE.verify_predecessor(BASE)
    reference = RELEASE.read_handoff(Path(handoff))
    native = RELEASE.verify_native(NATIVE / 'source-manifest.json')
    core.verify_tree(NATIVE, native['candidate_source'])
    for name, filename in RELEASE.NATIVE_ASSETS.items():
        expected = {core.PLUGIN: RELEASE.NEW_PLUGIN, RELEASE.MUX: RELEASE.NEW_MUX}.get(name, predecessor['installed'][name])
        if core.digest(NATIVE / filename) != expected:
            raise ValueError('native candidate changes a forbidden asset or differs from the exact v23 pins')
    destination = Path(destination).absolute()
    if '..' in destination.parts:
        raise ValueError('noncanonical v23 package output path')
    destination.relative_to(OUTPUT)
    if destination == OUTPUT or destination.exists() or destination.is_symlink():
        raise ValueError('output must be a new package below the fixed v23 output directory')
    if not OUTPUT.exists():
        core.protected(OUTPUT.parent)
        OUTPUT.mkdir(mode=0o700)
    core.protected(OUTPUT)
    relative = destination.relative_to(OUTPUT)
    current = OUTPUT
    for component in relative.parts[:-1]:
        current = current / component
        core.protected(current, missing=True)
        current.mkdir(mode=0o700, exist_ok=True)
    destination.mkdir(mode=0o700)
    for name in ('bundle', 'install'):
        shutil.copytree(BASE / name, destination / name)
    for name, filename in ((core.PLUGIN, 'libmm-plugin-pecm30.so'), (RELEASE.MUX, 'pecm30-gsm-mux.py')):
        core.atomic_bytes(destination / 'install' / name.lstrip('/'), (NATIVE / filename).read_bytes())
    worker = destination / 'install' / RELEASE.WORKER.lstrip('/')
    worker.chmod(0o644)
    candidate = core.read_json(BASE / 'bundle/bundle.json')
    candidate['installed_files'].update({core.PLUGIN: RELEASE.NEW_PLUGIN, RELEASE.MUX: RELEASE.NEW_MUX})
    core.save(destination / 'bundle/bundle.json', candidate)
    for source, name in ((BASE / 'bundle/bundle.json', 'accepted-bundle.json'),
                         (BASE / 'cold-package.json', 'predecessor-cold-package.json'),
                         (Path(handoff), 'handoff.json'), (NATIVE / 'source-manifest.json', 'native-source-manifest.json'),
                         (BASE / 'pecm30-ims-release.py', 'pecm30-ims-release.py'),
                         (BASE / 'install-pecm30-ims-cold.py', 'install-pecm30-ims-cold.py'),
                         (ROOT / 'scripts/pecm30-ims-v23-cold-release.py', 'pecm30-ims-cold-release.py')):
        core.atomic_bytes(destination / name, source.read_bytes())
    if RELEASE.read_handoff(destination / 'handoff.json') != reference:
        raise ValueError('handoff changed while copying')
    package = {'version': 1, 'kind': 'pecm30-ims-v23-cold-files', 'serial': core.SERIAL,
               'baseline': RELEASE.BASELINE, 'predecessor_package': RELEASE.OLD_PACKAGE,
               'native_manifest': RELEASE.NATIVE_MANIFEST, 'native_policy': RELEASE.NATIVE_POLICY,
               'profile': RELEASE.PROFILE, 'candidate': core.digest(destination / 'bundle/bundle.json'),
               'installed': {name: candidate['installed_files'][name] for name in RELEASE.TARGETS},
               'old_installed': dict(predecessor['installed']),
               'files': {str(path.relative_to(destination)): core.digest(path)
                         for path in sorted(destination.rglob('*')) if path.is_file()}}
    core.save(destination / 'cold-package.json', package)
    expected = core.digest(destination / 'cold-package.json')
    RELEASE.verify_package(destination, expected)
    core.atomic_bytes(destination / 'SHA256SUMS', ''.join(f'{core.digest(path)}  {path.relative_to(destination)}\n'
                      for path in sorted(destination.rglob('*')) if path.is_file()).encode())
    return {'package': expected, 'bundle': package['candidate'], 'predecessor_package': RELEASE.OLD_PACKAGE,
            'native_manifest': RELEASE.NATIVE_MANIFEST, 'handoff': core.digest(destination / 'handoff.json'),
            'plugin': RELEASE.NEW_PLUGIN, 'mux': RELEASE.NEW_MUX, 'worker': RELEASE.OLD_WORKER,
            'activation': 'explicit-only', 'business_validated': False, 'deployed': False, 'hardware_access': False}


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--handoff', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.handoff), indent=2, sort_keys=True))
