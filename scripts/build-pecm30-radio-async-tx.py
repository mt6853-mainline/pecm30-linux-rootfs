#!/usr/bin/env python3
"""Build the tested atomic-TTY prerequisite without promoting it to a runtime or PM success."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-async-tx-20261210/module'
MODULE_HASH = '66ae8352947e684673dc7f645d344b35506326578551f2cfc306332d8b7ee5ab'
WRAPPER_HASH = 'bf0c3f62938e2faca168f762312c5ef1ad028966639c86251af00a4d0d9e6958'


def build(output):
    specification = importlib.util.spec_from_file_location('pm_package', ROOT / 'scripts/build-pecm30-radio-ccif-pm.py')
    package = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(package)
    package.MODULE, package.MODULE_HASH, package.WRAPPER_HASH = MODULE, MODULE_HASH, WRAPPER_HASH
    output = package.build(output)
    candidate = json.loads((output / 'bundle/bundle.json').read_text())
    candidate['tty_atomic_tx_ready'] = True
    (output / 'bundle/bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    for name in ('upgrade-pecm30-radio-async-tx.py', 'upgrade-pecm30-radio-plugin.py',
                 'upgrade-pecm30-radio-boundaries.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').unlink()
    sums = ''.join(f'{package.digest(path)}  {path.relative_to(output)}\n'
                   for path in sorted(output.rglob('*')) if path.is_file())
    (output / 'SHA256SUMS').write_text(sums)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-async-tx-20261210/staging')
    print(build(parser.parse_args().output))


if __name__ == '__main__':
    main()
