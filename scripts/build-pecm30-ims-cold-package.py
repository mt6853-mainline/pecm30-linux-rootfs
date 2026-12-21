#!/usr/bin/env python3
"""Build the exact v22 cold-transport package; no reset, deployment or hardware access."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'out/pecm30-ims-operator-20261211/staging-v1'
NATIVE = ROOT / 'out/pecm30-ims-core-20261211/candidate-v22'
SPECIFICATION = importlib.util.spec_from_file_location('cold_release_build', ROOT / 'scripts/pecm30-ims-cold-release.py')
RELEASE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RELEASE)


def build(destination, handoff):
    core = RELEASE.CORE
    core.verify_package(BASE, RELEASE.OLD_PACKAGE)
    old = core.read_json(BASE / 'bundle/bundle.json')
    if core.digest(BASE / 'bundle/bundle.json') != RELEASE.BASELINE:
        raise ValueError('v19 predecessor bundle changed')
    source = core.read_json(NATIVE / 'source-manifest.json')
    core.verify_tree(NATIVE, source['candidate_source'])
    RELEASE.verify_handoff(core.read_json(handoff))
    if (core.digest(ROOT / 'scripts/pecm30-cellular-mm-worker.py') != RELEASE.OLD_WORKER or
            core.digest(NATIVE / 'libmm-plugin-pecm30.so') != RELEASE.NEW_PLUGIN):
        raise ValueError('old worker or approved native plugin changed')
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    for name in ('bundle', 'install'):
        shutil.copytree(BASE / name, destination / name)
    replacements = {core.PLUGIN: 'libmm-plugin-pecm30.so', core.RULE: '78-mm-pecm30-native.rules',
                    core.HELPER: 'pecm30-ims-shutdown.py', core.DROPIN: 'ModemManager-pecm30-ims-stop.conf',
                    RELEASE.MUX: 'pecm30-gsm-mux.py', RELEASE.WORKER: 'pecm30-cellular-mm-worker.py'}
    for name, filename in replacements.items():
        target = destination / 'install' / name.lstrip('/')
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(NATIVE / filename, target)
        target.chmod(0o600)
    shutil.copyfile(BASE / 'bundle/pecm30-radio-boot.py', destination / 'predecessor-radio-boot.py')
    boot = destination / 'bundle/pecm30-radio-boot.py'
    boot.write_text(RELEASE.radio_source(boot.read_text()))
    candidate = core.read_json(BASE / 'bundle/bundle.json')
    candidate['files']['pecm30-radio-boot.py'] = core.digest(boot)
    candidate['installed_files'].update({name: core.digest(NATIVE / filename) for name, filename in replacements.items()})
    candidate['ims_control'] = RELEASE.PROFILE
    core.save(destination / 'bundle/bundle.json', candidate)
    shutil.copyfile(BASE / 'bundle/bundle.json', destination / 'accepted-bundle.json')
    shutil.copyfile(handoff, destination / 'handoff.json')
    shutil.copyfile(NATIVE / 'source-manifest.json', destination / 'native-source-manifest.json')
    for name in RELEASE.CONTROL_FILES:
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)
    old_installed = {name: old['installed_files'][name] for name in RELEASE.TARGETS if name != RELEASE.WORKER}
    old_installed[RELEASE.WORKER] = RELEASE.OLD_WORKER
    package = {'version': 1, 'kind': 'pecm30-ims-cold-files', 'serial': core.SERIAL, 'baseline': RELEASE.BASELINE,
               'profile': RELEASE.PROFILE, 'candidate': core.digest(destination / 'bundle/bundle.json'),
               'installed': {name: candidate['installed_files'][name] for name in RELEASE.TARGETS},
               'old_installed': old_installed,
               'files': {str(path.relative_to(destination)): core.digest(path)
                         for path in sorted(destination.rglob('*')) if path.is_file()}}
    core.save(destination / 'cold-package.json', package)
    expected = core.digest(destination / 'cold-package.json')
    RELEASE.verify_package(destination, expected)
    core.atomic_bytes(destination / 'SHA256SUMS', ''.join(f'{core.digest(path)}  {path.relative_to(destination)}\n'
                      for path in sorted(destination.rglob('*')) if path.is_file()).encode())
    return {'package': expected, 'bundle': package['candidate'], 'plugin': package['installed'][core.PLUGIN],
            'transport': 'cold-eight-anchor', 'activation': 'explicit-only', 'deployed': False, 'hardware_access': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--handoff', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.handoff), indent=2, sort_keys=True))
