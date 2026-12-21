#!/usr/bin/env python3
"""Build only the reviewed q6 receiver delta over the boot-tested async-TTY bundle."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-md-async-tx-20261210/staging'
MODULE = ROOT / 'out/pecm30-md-unowned-ims-20261210/module'
BASELINE_HASH = '71be2f0a7c08efcc0c886ffc9111135b555eea8f411050da4dc88bb9812d62ee'
MODULE_HASH = '5b15498898e7e6d4ee95565159d219114491a8c603df3087f0cc1461336c40bc'
WRAPPER_HASH = 'bf0c3f62938e2faca168f762312c5ef1ad028966639c86251af00a4d0d9e6958'


def build(output):
    specification = importlib.util.spec_from_file_location('ims_package', ROOT / 'scripts/build-pecm30-radio-ccif-pm.py')
    package = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(package)
    package.BASELINE, package.BASELINE_HASH = BASELINE, BASELINE_HASH
    package.MODULE, package.MODULE_HASH, package.WRAPPER_HASH = MODULE, MODULE_HASH, WRAPPER_HASH
    parameters = subprocess.check_output(['modinfo', '-p', str(MODULE / 'pecm30-md-loader.ko')], text=True)
    for name in ('ims_rx_unowned_frames', 'ims_rx_unowned_bytes', 'ims_rx_last_channel'):
        if name + ':' not in parameters:
            raise ValueError('q6 receiver status missing: ' + name)
    output = package.build(output)
    manifest = json.loads((output / 'bundle/bundle.json').read_text())
    manifest.update(tty_atomic_tx_ready=True, unowned_ims_rx='stock-unopened-drop-only')
    (output / 'bundle/bundle.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    for name in ('upgrade-pecm30-radio-unowned-ims.py', 'upgrade-pecm30-radio-async-tx.py',
                 'upgrade-pecm30-radio-plugin.py', 'upgrade-pecm30-radio-boundaries.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    (output / 'SHA256SUMS').write_text(''.join(f'{package.digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-unowned-ims-20261210/staging')
    print(build(parser.parse_args().output))


if __name__ == '__main__':
    main()
