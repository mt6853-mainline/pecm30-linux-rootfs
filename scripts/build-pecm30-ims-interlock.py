#!/usr/bin/env python3
"""Bind the bearer/interface scheduling change to the verified cutoff installation."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-interlock-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-cutoff.py'))
PROOF = '74f626f62a89da7c4711b52aac148600bdaebaa84b9a9c04fe479ee1b9d04efb'
BUILD = 'e0a268cab82d7d7689226b8441f43340ab07981cc17a32496289e780eb2b5d70'


def inputs():
    files, parent = BASE['inputs']()
    BASE['require'](parent['inventory'] == '2949e4f02b856c85dedac4fb5534dc3f3c93131f68203ab177ee88a5cff61d46',
                    'wrong cutoff installation')
    original = json.loads(files['delta-v1/evidence/mm.json'])
    proof = BASE['checked'](ROOT / 'artifacts/pecm30-ims-interlock-20261214/proof.json', PROOF)
    units = {'mm-ims-control-pecm30.c', 'mm-ims-bearer-pecm30.c', 'mm-ims-bearer-pecm30.h'}
    return BASE['BASE']['upgrade'](files, parent, proof, 'cutoff', 'interlock', WORK / 'mm-v1', BUILD, original, units)


if __name__ == '__main__':
    BASE['BASE']['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
