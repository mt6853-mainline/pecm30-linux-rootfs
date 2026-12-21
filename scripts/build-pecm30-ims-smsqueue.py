#!/usr/bin/env python3
"""Build the multipart SMS interlock on the independently verified admission release."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-smsqueue-20261213'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-admission.py'))
BUILDER = BASE['READBACK']
PLUGIN = '0e48890d6151c6cf7d32ddb2d2ff2595399c7c5406160bcdc7ace3a9adf2e76d'


def inputs():
    stage, parent = BASE['inputs']()
    BUILDER['require'](parent['delta'] == 'f122041823138b36f8cfa5d701d9509ca4b25c28b98468888412842e7395faf1' and
                       parent['inventory'] == '555b5fab3a9c9a147a014c41c775142f2605ff8355ef049bdfbc10a9367c3956',
                       'unexpected admission package')
    BUILDER['publish'](BASE['WORK'] / 'stage-v1', stage, parent, True)
    return BUILDER['replace_plugin'](stage, parent, WORK, 'mm-sms-pecm30.c',
        'a2c4362c596661bec4556cc59131cd5377537f0e567e42aca897625ec53e8893', PLUGIN, 'admission_revision',
        additional_sources={
            'mm-sms-receive-pecm30.c': '55ee47a869fd69db5a2fcca1cab1f2375ef5c50b77cba3330a08dabc526e395a',
            'mm-sms-receive-pecm30.h': 'd370b6a869d9e1e2faba4b583dcdb5a07719e88b39936af855abf9bee7e45657',
        })


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(BUILDER['publish'](WORK / 'stage-v1', *inputs(), options.verify_only), sort_keys=True))
