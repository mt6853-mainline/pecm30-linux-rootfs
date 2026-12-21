#!/usr/bin/env python3
"""Publish the registration notification ordering fix on the verified cold package."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-admission-20261213'
READBACK = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-readback.py'))
PLUGIN = 'ad03e7b3f7bd2702887185bb2f5ccbe14470a80a9f29dbc66c7a9647c225bb7b'


def inputs():
    stage, parent = READBACK['inputs']()
    READBACK['require'](parent['delta'] == 'c0000e3c6a31437cf545e82466eeab0ba38121aa71edc88c49ba2b0817562e49' and
                        parent['inventory'] == '87821bcd950957672bc7556ee1972ea40b398e799110b5cc82753d75a025cd8f',
                        'wrong admission parent')
    READBACK['publish'](READBACK['WORK'] / 'stage-v1', stage, parent, True)
    return READBACK['replace_plugin'](stage, parent, WORK, 'mm-ims-pecm30.c',
                                      'ae89fe52a5194843f2b61384091530f91854b4ec87100267c2bc17eb94dab639',
                                      PLUGIN, 'readback_revision')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(READBACK['publish'](WORK / 'stage-v1', *inputs(), options.verify_only), sort_keys=True))
