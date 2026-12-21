#!/usr/bin/env python3
"""Build a complete default-passive IMS release over the exact accepted kernel/firmware bundle."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'out/pecm30-recovery-budget-20261210/staging-v1'
CANDIDATE = ROOT / 'out/pecm30-ims-core-20261211/candidate-v19'
SPECIFICATION = importlib.util.spec_from_file_location('ims_release', ROOT / 'scripts/pecm30-ims-release.py')
RELEASE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RELEASE)


def build(destination, candidate_source=None):
    native = (candidate_source or CANDIDATE).resolve()
    native.relative_to(ROOT / 'out')
    if RELEASE.digest(BASE / 'bundle/bundle.json') != RELEASE.BASELINE:
        raise ValueError('accepted recovery-budget bundle changed')
    old = RELEASE.read_json(BASE / 'bundle/bundle.json')
    RELEASE.verify_tree(BASE / 'bundle', old['files'])
    RELEASE.verify_tree(BASE / 'install', old['installed_files'])
    source = RELEASE.read_json(native / 'source-manifest.json')
    RELEASE.verify_tree(native, source['candidate_source'])
    if (not source['ims_base_mux_preserved'] or source['ims_configuration_enabled_by_default'] or
            source['baseline_plugin'] != old['installed_files'][RELEASE.PLUGIN]):
        raise ValueError('candidate changes the accepted transport/default activation policy')
    mux = '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'
    if RELEASE.digest(native / 'pecm30-gsm-mux.py') != old['installed_files'][mux]:
        raise ValueError('live MUX must remain byte-identical')
    if RELEASE.digest(ROOT / 'scripts/78-mm-pecm30-native.rules') != RELEASE.OLD_RULE:
        raise ValueError('udev predecessor changed')
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    for name in ('bundle', 'install'):
        shutil.copytree(BASE / name, destination / name)
    replacements = {RELEASE.PLUGIN: native / 'libmm-plugin-pecm30.so',
                    RELEASE.RULE: native / '78-mm-pecm30-native.rules',
                    RELEASE.HELPER: native / 'pecm30-ims-shutdown.py',
                    RELEASE.DROPIN: native / 'ModemManager-pecm30-ims-stop.conf'}
    for name, path in replacements.items():
        target = destination / 'install' / name.lstrip('/')
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(path, target)
        target.chmod(0o600)
    radio = destination / 'bundle/pecm30-radio-boot.py'
    text = radio.read_text()
    before = "    '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py')"
    if text.count(before) != 1:
        raise ValueError('accepted radio inventory integration changed')
    after = before[:-1] + ',\n' + ''.join('    ' + repr(name) + ',\n' for name in (RELEASE.RULE, RELEASE.HELPER, RELEASE.DROPIN)) + ')'
    radio.write_text(text.replace(before, after))
    candidate = json.loads(json.dumps(old))
    candidate['files']['pecm30-radio-boot.py'] = RELEASE.digest(radio)
    candidate['installed_files'].update({name: RELEASE.digest(path) for name, path in replacements.items()})
    candidate['ims_control'] = RELEASE.PROFILE
    (destination / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(BASE / 'bundle/bundle.json', destination / 'accepted-bundle.json')
    shutil.copyfile(native / 'source-manifest.json', destination / 'native-source-manifest.json')
    for name in ('pecm30-ims-release.py', 'upgrade-pecm30-ims-bundle.py'):
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)
    package = {'version': 1, 'serial': RELEASE.SERIAL, 'baseline': RELEASE.BASELINE, 'profile': RELEASE.PROFILE,
               'candidate': RELEASE.digest(destination / 'bundle/bundle.json'),
               'installed': {name: candidate['installed_files'][name] for name in RELEASE.TARGETS},
               'old_installed': {RELEASE.PLUGIN: old['installed_files'][RELEASE.PLUGIN], RELEASE.RULE: RELEASE.OLD_RULE,
                                 RELEASE.HELPER: None, RELEASE.DROPIN: None},
               'files': {str(path.relative_to(destination)): RELEASE.digest(path)
                         for path in sorted(destination.rglob('*')) if path.is_file()}}
    (destination / 'package.json').write_text(json.dumps(package, indent=2, sort_keys=True) + '\n')
    expected = RELEASE.digest(destination / 'package.json')
    RELEASE.verify_package(destination, expected)
    (destination / 'SHA256SUMS').write_text(''.join(f'{RELEASE.digest(path)}  {path.relative_to(destination)}\n'
                                                   for path in sorted(destination.rglob('*')) if path.is_file()))
    return {'package': expected, 'bundle': package['candidate'], 'plugin': package['installed'][RELEASE.PLUGIN],
            'live_mux_changed': False, 'activation': 'explicit-only', 'deployed': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--candidate', type=Path)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.candidate), indent=2, sort_keys=True))
