#!/usr/bin/env python3
"""Combine the matched RA payload and prefix synchronization with the bounded VoPS recovery plugin."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-vops-final-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-settle.py'))
SYNC = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-prefix-sync.py'))
PIPELINE = BASE['PIPELINE']
checked, sha, require, once, canonical = (PIPELINE[key] for key in ('checked', 'sha', 'require', 'once', 'canonical'))
PROOF = '62620f95cad3ac463dabc22ec48a6a79156e1cffccf4f0344a7e027a402073be'
BUILD = 'e3de2dd593452756fdfed0672a08ac1b8e16c3687fac7540d63e39bb576d89eb'
CLIENT = '6b0aa09b85641019f263430348718d625f4941610eb7e84c685e4c84d15cb2bd'


def synced_client(original, tested):
    source = original.decode()
    candidate = tested.decode()
    for opening, replacement, end in (('class Admission:', 'class PrefixAdvanced(', 'def private('),
                                      ('def confirmed_mapping(', 'def confirmed_mapping(', 'def mapping_proof(')):
        old = source[source.index(opening):source.index(end)]
        new = candidate[candidate.index(replacement):candidate.index(end)]
        source = once(source, old, new)
    require('PEER =' not in source and 'class PrefixAdvanced(' in source and 'def synchronized_prefix(' in source,
            'expected integrated admission')
    return source.encode()


def inputs():
    files, parent = BASE['inputs']()
    require(parent['inventory'] == '0c8d7768b138283bbf90b8c2b2b7dbcba02f427513fa2796892ef0a329fd3df2',
            'unverified settle release')
    proof = checked(ROOT / 'artifacts/pecm30-ims-vops-final-20261214/proof.json', PROOF)
    previous = json.loads(files['delta-v1/evidence/mm.json'])
    directory = SYNC['DIRECTORY'] + '/'
    entry = SYNC['ENTRY']
    candidate = SYNC['inputs']()
    client = candidate[directory + entry]
    require(sha(client) == CLIENT, 'unverified prefix client')
    files[entry] = synced_client(files[entry], client)
    speech = json.loads(files['delta-v1/evidence/speech.json'])
    for name, data in candidate.items():
        if name.startswith(directory) and name != directory + entry:
            relative = 'isolated/' + name.removeprefix(directory)
            require(sha(files['delta-v1/' + relative]) == speech['files'][relative], 'wrong peer baseline')
            files['delta-v1/' + relative] = data
            speech['files'][relative] = sha(data)
    files['delta-v1/evidence/speech.json'] = canonical(speech)
    files, record = PIPELINE['upgrade'](files, parent, proof, 'settle', 'vops-final', WORK / 'mm-v1', BUILD, previous,
                                        'mm-ims-control-pecm30.c')
    manifest = json.loads(files['delta-v1/delta.json'])
    pins = json.loads(files['delta-v1/evidence/speech.json'])['files']
    for name, digest in pins.items():
        if name.startswith('isolated/'):
            require(sha(files['delta-v1/' + name]) == manifest['files'][name] == digest, 'unpaired peer')
    require(record['plugin'] == pins['plugin'] and not manifest['isolated_autoload'] and
            not manifest['original_nv_writes'] and not manifest['cow_merge'], 'wrong install policy')
    return files, record


if __name__ == '__main__':
    PIPELINE['BASE']['BASE']['PARENT']['publish'](WORK, inputs)
