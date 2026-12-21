#!/usr/bin/env python3
"""Build the scoped readback update on the installed VoPS gate and recheck client."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-vops-probe-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-regrant.py'))
PIPELINE = BASE['PIPELINE']
BUILD = '56b4672493b8f82337eb03d6ea4f99bc4e1716b4fa26404f433590dbd4c68177'
PROOF = '93de0bfc0dd7277df0fa7f98f92e15f6ba8f3e5c121a28a6d04dc2c90674ee92'
CLIENT = '1743420932037673a8d9bbc0dfbc48586ce15cc1ea81aefa1ca73386f1f39dd2'


def inputs():
    files, parent = BASE['inputs'](ROOT / 'out/pecm30-ims-vops-gate-20261214', BASE['GATE_BUILD'], 'vops-gate')
    PIPELINE['require'](parent['inventory'] == 'a3b31f817f4777b1dfc435deec3371d6e38fca29c9a3e8ec5c8bf137a6ee380e',
                        'wrong VoPS gate installation')
    entry = 'pecm30-ims-admission.py'
    files[entry] = PIPELINE['checked'](ROOT / 'out/pecm30-ims-recheck-20261214' / entry, CLIENT)
    original = json.loads(files['delta-v1/evidence/mm.json'])
    proof = PIPELINE['checked'](ROOT / 'artifacts/pecm30-ims-vops-probe-20261214/proof.json', PROOF)
    return PIPELINE['upgrade'](files, parent, proof, 'vops-gate', 'vops-probe', WORK / 'mm-v1', BUILD, original,
                               'mm-ims-control-pecm30.c')


if __name__ == '__main__':
    PIPELINE['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
