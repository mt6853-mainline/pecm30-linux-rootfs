#!/usr/bin/env python3
"""Bind the radio preview client to the verified fastcall installation."""

import argparse
import hashlib
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'out/pecm30-ims-nr-ready-20261214'
STAGE = ROOT / 'out/pecm30-ims-fastcall-20261214/stage-v1'
ENTRY = 'pecm30-ims-admission.py'


def checked(path, expected):
    data = path.read_bytes()
    if path.is_symlink() or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('changed input: ' + str(path))
    return data


def build(verify):
    previous = checked(ROOT / 'artifacts/pecm30-ims-nr-ready-20261214/previous' / ENTRY,
                       'fb0ef8f51553d9b7d174916844f5c55a8adbc77f37146d8af197bc395589f44f')
    installed = checked(STAGE / ENTRY, 'ecef8dbd1d82531e71b8aab1655e15b607620530b6ef3091d951787243e7c2ec')
    candidate = checked(ROOT / 'scripts' / ENTRY, '28baffd16ca919e5edfa0f5bc4b3784516904cfe5995b2afef465068a054ab14')
    for before, after in zip(previous.splitlines(), installed.splitlines(), strict=True):
        if before == after:
            continue
        if not before.startswith((b'STAGE = ', b'READER = ', b'DELTA = ')) or candidate.count(before) != 1:
            raise ValueError('unexpected binding')
        candidate = candidate.replace(before, after)
    expected = '0c9461a81e87e8c07f813fe2353bdff9efbfc65a2dd3592362427e0430001347'
    if hashlib.sha256(candidate).hexdigest() != expected:
        raise ValueError('unexpected candidate')
    compile(candidate, ENTRY, 'exec')
    if not verify:
        OUTPUT.mkdir(mode=0o700, exist_ok=True)
        with (OUTPUT / ENTRY).open('xb') as stream:
            stream.write(candidate)
    checked(OUTPUT / ENTRY, expected)
    print(expected, OUTPUT / ENTRY)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    build(parser.parse_args().verify_only)
