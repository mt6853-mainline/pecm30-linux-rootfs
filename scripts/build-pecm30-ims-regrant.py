#!/usr/bin/env python3
"""Bind service restoration to the installed bearer/interface interlock."""

import json
from pathlib import Path
import runpy
import sys


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-regrant-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-interlock.py'))
PIPELINE = BASE['BASE']['BASE']
PROOF = '304925cfba7b34841382d659afb5c6b6714e941d575c5c0295ea952adf987ed2'
BUILD = '87eff1af8ea1e0dbcd0ed691c8b7737000051cd37bc349ddb4a5ac655963a68d'
GATE_BUILD = 'a2d816bd42d2c19e0202a2d38209a42bfcd150256835707d0930a8056eb22fd9'


def inputs(work=WORK, build=BUILD, head='regrant'):
    files, parent = BASE['inputs']()
    PIPELINE['require'](parent['inventory'] == '7042902c1f4734c49d63bd77fee7701dea77c8904918e67f912b715382f9af04',
                        'wrong interlock installation')
    original = json.loads(files['delta-v1/evidence/mm.json'])
    proof = PIPELINE['checked'](ROOT / 'artifacts/pecm30-ims-regrant-20261214/proof.json', PROOF)
    return PIPELINE['upgrade'](files, parent, proof, 'interlock', head, work / 'mm-v1', build, original,
                               'mm-ims-control-pecm30.c')


if __name__ == '__main__':
    publish = PIPELINE['BASE']['BASE']['PARENT']['publish']
    if sys.argv[1:2] == ['--vops-gate']:
        del sys.argv[1]
        directory = ROOT / 'out/pecm30-ims-vops-gate-20261214'
        publish(directory, lambda: inputs(directory, GATE_BUILD, 'vops-gate'))
    else:
        publish(WORK, inputs)
