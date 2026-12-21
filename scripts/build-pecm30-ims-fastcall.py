#!/usr/bin/env python3
"""Bind the fast outgoing call guard to the verified VoPS readback installation."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-fastcall-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-vops-probe.py'))
PIPELINE = BASE['PIPELINE']
BUILD = 'c0880c10a4b02a244089e206b470e27a8208bfa94d6b420669395cac5c3973fc'
PROOF = 'dc2cef7d22c7c892259a2666409ff0d4c4139c7b5f83f65d6e254bb4ec5d24ae'


def inputs():
    files, parent = BASE['inputs']()
    PIPELINE['require'](parent['inventory'] == 'cbf184001419182ac2454ec7ed70192288b64c5e7a833d6c01f467282f802be2',
                        'wrong VoPS readback installation')
    original = json.loads(files['delta-v1/evidence/mm.json'])
    proof = PIPELINE['checked'](ROOT / 'artifacts/pecm30-ims-fastcall-20261214/proof.json', PROOF)
    return PIPELINE['upgrade'](files, parent, proof, 'vops-probe', 'fastcall', WORK / 'mm-v1', BUILD, original,
                               'mm-ims-voice-pecm30.inc')


if __name__ == '__main__':
    PIPELINE['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
