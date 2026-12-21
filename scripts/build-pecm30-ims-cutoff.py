#!/usr/bin/env python3
"""Bind the opt-in speech cancellation plugin and daemon to the verified ifdown installation."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-cutoff-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-ifdown.py'))
checked, require, sha = (BASE[key] for key in ('checked', 'require', 'sha'))
PROOF = '26270d8b3514091f666fe708c4a5ccc17c6f4cfd6b76486e553ae899e820be4d'
BUILD = 'd4a5624eec3dca6a3f5044a35dbbbf58131dd85533959496846a43d4c79c3f67'
DAEMON = '/var/lib/pecm30-mm-cutoff-c137ecd5/ModemManager'
DIGEST = 'c137ecd57ed20a9788bd758e47043a40b8f6628f524e558be04d0bd598539069'


def inputs():
    files, parent = BASE['inputs']()
    require(parent['inventory'] == 'befc7c4e8382a33215fbefbab27f52623d7dd157d5cdfae18b7b4b19e26a8572', 'source changed')
    proof = checked(ROOT / 'artifacts/pecm30-ims-cutlive-20261214/proof.json', PROOF)
    original = json.loads(files['delta-v1/evidence/mm.json'])
    marker = b'mm-voice-early-cleanup-v1'
    executable = checked(WORK / 'ModemManager', DIGEST)
    require(marker in executable and b'--test-enable' not in executable, 'wrong MM variant')
    old = BASE['BASE']['DAEMON']
    stage, result = BASE['upgrade'](files, parent, proof, 'ifdown', 'cutoff', WORK / 'mm-v1', BUILD,
                                    original, 'mm-speech-pecm30.c', (old, DAEMON, DIGEST))
    require(marker in stage['delta-v1/candidate/plugin'] and marker not in stage['delta-v1/rollback/plugin'],
            'expected opt-in transition')
    service = stage['delta-v1/candidate/service']
    require(service.count(DAEMON.encode()) == 2 and service.count(DIGEST.encode()) == 1 and old.encode() not in service and
            b'BindReadOnlyPaths=' + DAEMON.encode() + b':/usr/bin/ModemManager\n' in service, 'incorrect MM mount')
    return stage, result


if __name__ == '__main__':
    BASE['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
