#!/usr/bin/env python3
"""Derive the pre-MUX speech runtime from pinned inputs. Never runs it."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = ROOT / 'out/pecm30-ims-withdraw-20261213/stage-v1/delta-v1/candidate/runtime'
LEGACY = ROOT / 'out/pecm30-speech-cold-20261212/payload-v21/candidate/bundle/assets/pecm30-md-runtime-test'
PROBE = ROOT / 'scripts/pecm30-speech-boot-tty.py'
START = b'''python3 - "$evidence_dir/at.log" <<'PY'\n'''
STOP = b'\nPY\n\nsleep 2\nfor parameter in ccism_hs2_seen'


def digest(content):
    return hashlib.sha256(content).hexdigest()


def runtime():
    source = PREVIOUS.read_bytes()
    legacy = LEGACY.read_bytes()
    if (digest(source) != '4aba091f6a404b72e8930ce100c6f915abe273d0d80e655459dcc49fbe6e2bd9' or
            digest(legacy) != '755109c933623d40594ab0668142863d76a2202e161c2402cd14bf27ab68df5d' or
            source.replace(b'speech_port=0 ims_stop_enabled=1', b'speech_port=1') != legacy):
        raise ValueError('unexpected passive or legacy speech runtime')
    before, marker, rest = source.partition(START)
    previous, boundary, after = rest.partition(STOP)
    if not marker or not boundary or previous.count(b'/dev/ccci_at') != 1:
        raise ValueError('unexpected pre-MUX test')
    probe = PROBE.read_bytes() + b'\nimport sys\nstartup(sys.argv[1])'
    compile(probe, 'speech-tty-probe', 'exec')
    result = (before.replace(b'speech_port=0', b'speech_port=1') + START.replace(b'python3 - ', b'python3 -IB - ')
              + probe + boundary + after)
    if b'/dev/ccci_at' in result or result.count(b'speech_port=1 ims_stop_enabled=1') != 1:
        raise ValueError('mixed AT paths or speech policy')
    subprocess.run(['sh', '-n'], input=result, check=True)
    return result


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    content = runtime()
    if args.verify_only:
        if args.output.read_bytes() != content:
            raise ValueError('cold voice runtime mismatch')
    else:
        with args.output.open('xb') as stream:
            stream.write(content)
    print(json.dumps(dict(runtime=digest(content), probe=digest(PROBE.read_bytes()), deployed=False,
                          standalone_installable=False, hardware_access=False), sort_keys=True))
