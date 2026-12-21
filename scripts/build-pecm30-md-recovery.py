#!/usr/bin/env python3
"""Build the once-only recovery tool without replacing the live radio startup bundle."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-recovery-20261210/module'
BASELINE = ROOT / 'out/pecm30-md-owner-atf-20261210/staging/bundle'


def build(output):
    specification = importlib.util.spec_from_file_location('recovery_package', ROOT / 'scripts/pecm30-md-recovery-once.py')
    recovery = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(recovery)
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('recovery output must be new')
    if recovery.digest(BASELINE / 'bundle.json') != recovery.MANIFEST_HASH:
        raise ValueError('accepted first-lease package changed')
    baseline = json.loads((BASELINE / 'bundle.json').read_text())
    for name, expected in baseline['files'].items():
        if recovery.digest(BASELINE / name) != expected:
            raise ValueError('accepted startup asset changed: ' + name)
    for name, expected in recovery.ASSETS.items():
        if recovery.digest(MODULE / name) != expected:
            raise ValueError('reviewed recovery asset changed: ' + name)
    stop = MODULE / 'pecm30-scp-stop.ko'
    if subprocess.check_output(['modinfo', '-F', 'vermagic', str(stop)], text=True).split()[0] != baseline['kernel_release']:
        raise ValueError('SCP stop helper kernel mismatch')
    if subprocess.check_output(['modinfo', '-F', 'depends', str(stop)], text=True).strip():
        raise ValueError('SCP stop helper must not hold an owner-client reference')
    subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-generation2-start')], check=True)
    controller = ROOT / 'scripts/pecm30-md-recovery-once.py'
    compile(controller.read_text(), str(controller), 'exec')
    continuation = ROOT / 'scripts/pecm30-md-recovery-after-refusal.py'
    compile(continuation.read_text(), str(continuation), 'exec')
    output.mkdir(mode=0o700)
    for name in recovery.ASSETS:
        shutil.copyfile(MODULE / name, output / name)
    shutil.copyfile(controller, output / controller.name)
    shutil.copyfile(continuation, output / continuation.name)
    manifest = {'serial': 'PECM30TEST000001', 'boot_id': recovery.BOOT_ID,
                'baseline_manifest': recovery.MANIFEST_HASH, 'from_generation': 1, 'to_generation': 2,
                'automatic_retry': False, 'system_reboot': False, 'data_enabled': False,
                'files': {path.name: recovery.digest(path) for path in sorted(output.iterdir())}}
    (output / 'package.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    (output / 'SHA256SUMS').write_text(''.join(f'{recovery.digest(path)}  {path.name}\n'
                                             for path in sorted(output.iterdir()) if path.is_file()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-md-recovery-20261210/staging')
    print(build(parser.parse_args().output))
