#!/usr/bin/env python3
"""Build an undeployed IMS receive candidate without replacing native recovery or EREG ownership."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-recovery-budget-20261210/candidate-v1'
MANIFEST_HASH = 'efd9a1797f564b4757b6cdd500c9d51aa425c411d78f23cbd001724ed7a4b1b5'
BASELINE_PLUGIN = '8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100'
IMPLEMENTATION = ROOT / 'scripts/pecm30-ims-sms-receive.c'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(destination):
    manifest_path = SOURCE / 'source-manifest.json'
    if digest(manifest_path) != MANIFEST_HASH or digest(SOURCE / 'libmm-plugin-pecm30.so') != BASELINE_PLUGIN:
        raise ValueError('deployed recovery-budget baseline identity changed')
    originals = json.loads(manifest_path.read_text())['candidate_source']
    for name, expected in originals.items():
        if digest(SOURCE / name) != expected:
            raise ValueError('native source identity changed: ' + name)
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700)
    for name in originals:
        shutil.copyfile(SOURCE / name, destination / name)
    shutil.copyfile(IMPLEMENTATION, destination / 'mm-sms-receive-pecm30.c')
    manifest = {'baseline_plugin': BASELINE_PLUGIN, 'baseline_source': originals,
                'candidate_source': {name: digest(destination / name) for name in originals},
                'hardware_access': False, 'live_deployment': False,
                'ims_registration_implemented': False,
                'policy': 'native-IMS-deliver-CNMA-status-report-ECDSCNMA'}
    (destination / 'source-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
