#!/usr/bin/env python3
"""Rebind the cold speech candidate to the MM connection-aware plugin."""

import argparse
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-speech-stack-20261213'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-speech-stage.py'))
PREVIOUS = '85f3c9887310d21eca19af6d15046490197fc18ee789ab4581009581a48c680c'
PLUGIN = '38d158e9276337c802be858976f71ead4f16c67ae3dbc1bf6e216e6133d2d8db'
require, sha, checked, canonical, once = (BASE[name] for name in ('require', 'sha', 'checked', 'canonical', 'once'))


def inputs():
    stage, previous = BASE['inputs']()
    require(previous['delta'] == PREVIOUS and previous['inventory'] ==
            '512bf881fa70be66d08cc3504e46f3e32a0d88d969e8d5187c81ed570493c3d9', 'incorrect parent')
    files = {key[9:]: stage.pop(key) for key in list(stage) if key.startswith('delta-v1/')}
    manifest = json.loads(files.pop('delta.json'))
    original = sha(files['candidate/plugin'])
    source = WORK / 'mm-v1'
    record = json.loads(files['evidence/mm.json'])
    unit = 'mm-speech-platform-pecm30.c'
    record['candidate_source'][unit] = sha((ROOT / 'scripts' / unit).read_bytes())
    record['candidate_plugin_sha256'] = PLUGIN
    require(len(record['candidate_source']) == 98 and json.loads((source / 'source-manifest.json').read_bytes()) == record,
            'unexpected compiler inputs')
    for name, digest in record['candidate_source'].items():
        checked(source / name, digest)
    files['evidence/mm.json'] = canonical(record)
    files['candidate/plugin'] = checked(source / 'libmm-plugin-pecm30.so', PLUGIN)
    helper = 'isolated/pecm30-ims-private.py'
    for name in (helper, 'candidate/bundle', 'evidence/speech.json'):
        files[name] = once(files[name].decode(), original, PLUGIN).encode()
    files['evidence/speech.json'] = once(files['evidence/speech.json'].decode(), manifest['files'][helper], sha(files[helper])).encode()
    manifest.update(speech_idle_revision=PREVIOUS, candidate=sha(files['candidate/bundle']),
                    files={name: sha(data) for name, data in files.items()})
    files['delta.json'] = canonical(manifest)
    delta = sha(files['delta.json'])
    stage.update({'delta-v1/' + key: data for key, data in files.items()})
    adapter, installer = 'pecm30-ims-rsra-files.py', 'pecm30-ims-park-isolated.py'
    old = sha(stage[adapter])
    stage[adapter] = once(stage[adapter].decode(), PREVIOUS, delta).encode()
    stage[adapter] = once(stage[adapter].decode(), 'PARK_DELTA, EARLY_DELTA, ',
                          f"PARK_DELTA, EARLY_DELTA, '{PREVIOUS}', ").encode()
    stage[installer] = once(stage[installer].decode(), old, sha(stage[adapter])).encode()
    reader = 'pecm30-ims-speech-check.py'
    stage[reader] = BASE['reader'](delta, sha(stage[installer]))
    for name in (adapter, installer, reader, 'delta-v1/' + helper):
        compile(stage[name], name, 'exec')
    require(not any(original.encode() in data for data in stage.values()), 'stale plugin pin')
    return stage, dict(delta=delta, bundle=manifest['candidate'], installer=sha(stage[installer]),
                       reader=sha(stage[reader]), inventory=BASE['inventory'](stage), files=len(stage), deployed=False)


def publish(stage, files, summary, verify):
    if not verify:
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            path = stage / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('xb') as output:
                output.write(data)
    directories = {stage, *((stage / name).parent for name in files)}
    require({stage, *stage.rglob('*')} == directories | {stage / name for name in files}, 'mixed stage')
    for path in directories:
        require(path.lstat().st_mode == stat.S_IFDIR | 0o700, 'unexpected directory')
    for name, data in files.items():
        path = stage / name
        info = path.lstat()
        require(info.st_mode == stat.S_IFREG | 0o600 and info.st_nlink == 1, 'unsafe stage file')
        checked(path, sha(data))
    return summary


def build(verify):
    return publish(WORK / 'stage-v1', *inputs(), verify)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    print(json.dumps(build(parser.parse_args().verify_only), sort_keys=True))
