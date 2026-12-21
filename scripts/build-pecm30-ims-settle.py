#!/usr/bin/env python3
"""Bind the final IMS readback window to the verified fastcall installation."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-settle-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-fastcall.py'))
PIPELINE = BASE['PIPELINE']
BUILD = '7d3b693c2779c548902aa496772dfb9d64374d31fc2dcb66c51ca271ecdfa6d7'
PROOF = '69cc958c2f39c6b0b69a00c76914b8122dff4426ff30786cc32dd10b4086e1f7'
CLIENT = '0c9461a81e87e8c07f813fe2353bdff9efbfc65a2dd3592362427e0430001347'


def inputs():
    files, parent = BASE['inputs']()
    PIPELINE['require'](parent['inventory'] == '94b1449665083459cd7826b4b186c078ea0e27ec03adb3551abcb4feed07db27',
                        'wrong fastcall installation')
    entry = 'pecm30-ims-admission.py'
    files[entry] = PIPELINE['checked'](ROOT / 'out/pecm30-ims-nr-ready-20261214' / entry, CLIENT)
    original = json.loads(files['delta-v1/evidence/mm.json'])
    proof = PIPELINE['checked'](ROOT / 'artifacts/pecm30-ims-settle-20261214/proof.json', PROOF)
    return PIPELINE['upgrade'](files, parent, proof, 'fastcall', 'settle', WORK / 'mm-v1', BUILD, original,
                               'mm-ims-control-pecm30.c')


if __name__ == '__main__':
    PIPELINE['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
