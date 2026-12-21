#!/usr/bin/env python3
"""Bind the standalone admission client to an unchanged VoPS gate installation."""

import argparse
import hashlib
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / 'out/pecm30-ims-vops-gate-20261214/stage-v1'
OUTPUT = ROOT / 'out/pecm30-ims-recheck-20261214'
PREVIOUS = ROOT / 'artifacts/pecm30-ims-recheck-20261214/previous'
ENTRY = 'pecm30-ims-admission.py'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bind(data):
    for original, current in (
        ('speech-87629d55', 'speech-8d71ca2c'),
        ('e93617715c43fdef41e6b9e6a5152807fcb225283319adc47f0fe9733cb27503',
         digest((STAGE / 'pecm30-ims-speech-check.py').read_bytes())),
        ('87629d554bef7498d5d553a9de24a28751f95cc7d3c6940596363b09ae216e92',
         digest((STAGE / 'delta-v1/delta.json').read_bytes()))):
        if data.count(original.encode()) != 1:
            raise ValueError('client input differs')
        data = data.replace(original.encode(), current.encode())
    return data


def build(verify_only):
    original = (PREVIOUS / ENTRY).read_bytes()
    current = (STAGE / ENTRY).read_bytes()
    if digest(original) != '5e9830869ac997f11fbef88a306045fa16c18e6575f48a66da020c003cd7f194' or \
            digest(current) != '69d44a1f946c82255881ca19acde352ef1c46f8c21595639c98d973d613dada7' or bind(original) != current:
        raise ValueError('changed target installation')
    archived = (ROOT / 'artifacts/pecm30-ims-nr-ready-20261214/previous' / ENTRY).read_bytes()
    if digest(archived) != 'fb0ef8f51553d9b7d174916844f5c55a8adbc77f37146d8af197bc395589f44f':
        raise ValueError('wrong historical recheck client')
    data = bind(archived)
    compile(data, ENTRY, 'exec')
    target = OUTPUT / ENTRY
    if not verify_only:
        OUTPUT.mkdir(exist_ok=True)
        if not target.exists():
            with target.open('xb') as stream:
                stream.write(data)
    if target.is_symlink() or target.read_bytes() != data:
        raise ValueError('unexpected standalone client')
    print(digest(data), target)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    build(parser.parse_args().verify_only)
