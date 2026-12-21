#!/usr/bin/env python3
"""Stage the bounded registration readback on the verified speech handoff."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-readback-20261213'
HANDOFF = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-speech-handoff.py'))
BASE = HANDOFF['BASE']
publish = HANDOFF['STACK']['publish']
require, sha, checked, canonical, once = (BASE[name] for name in ('require', 'sha', 'checked', 'canonical', 'once'))
PREVIOUS = '832a57bd09db03af98cf54587387d6e1a0d9389c62a8a507f405d64adbbecd68'
PLUGIN = '2baa0bb3c016c321987200360d7ab2adaa011911c2cc68e24c42022397291272'


def inputs():
    stage, parent = HANDOFF['inputs']()
    require(parent['delta'] == PREVIOUS and parent['inventory'] ==
            '3c661835efb7e180b2aaf54a4152b2604b655b315272a5054550ac6e8a4d44dd', 'unexpected speech handoff')
    publish(HANDOFF['WORK'] / 'stage-v1', stage, parent, True)
    return replace_plugin(stage, parent, WORK, 'mm-ims-control-pecm30.c',
                          '3f37894dc6a02af7666c4d77b610a799f40c606bd444d441fd92a94446bd1317',
                          PLUGIN, 'speech_handoff_revision')


def replace_plugin(stage, parent, work, unit, source_sha, plugin, revision, *, additional_sources=None):
    previous = parent['delta']
    files = {key[9:]: stage.pop(key) for key in list(stage) if key.startswith('delta-v1/')}
    manifest = json.loads(files.pop('delta.json'))
    source = work / 'mm-v1'
    record = json.loads(files['evidence/mm.json'])
    original_plugin = record['candidate_plugin_sha256']
    changes = {unit: source_sha, **(additional_sources or {})}
    require(len(changes) == 1 + len(additional_sources or {}) and changes.keys() <= record['candidate_source'].keys(),
            'unexpected or repeated source unit')
    record['candidate_source'].update(changes)
    record['candidate_plugin_sha256'] = plugin
    require(len(record['candidate_source']) == 98 and json.loads((source / 'source-manifest.json').read_bytes()) == record,
            'unexpected MM changes')
    for name, digest in record['candidate_source'].items():
        checked(source / name, digest)
    files['evidence/mm.json'] = canonical(record)
    files['candidate/plugin'] = checked(source / 'libmm-plugin-pecm30.so', plugin)
    helper = HANDOFF['PRIVATE']
    for name in (helper, 'candidate/bundle', 'evidence/speech.json'):
        files[name] = once(files[name].decode(), original_plugin, plugin).encode()
    files['evidence/speech.json'] = once(files['evidence/speech.json'].decode(), manifest['files'][helper], sha(files[helper])).encode()
    require(revision not in manifest, 'duplicate source revision')
    manifest[revision] = previous
    manifest.update(candidate=sha(files['candidate/bundle']),
                    files={name: sha(data) for name, data in files.items()})
    files['delta.json'] = canonical(manifest)
    delta = sha(files['delta.json'])
    stage.update({'delta-v1/' + key: data for key, data in files.items()})
    adapter, installer = 'pecm30-ims-rsra-files.py', 'pecm30-ims-park-isolated.py'
    original = sha(stage[adapter])
    revised = once(stage[adapter].decode(), previous, delta)
    stage[adapter] = once(revised, 'PARK_DELTA, EARLY_DELTA, ', f"PARK_DELTA, EARLY_DELTA, '{previous}', ").encode()
    stage[installer] = once(stage[installer].decode(), original, sha(stage[adapter])).encode()
    reader = 'pecm30-ims-speech-check.py'
    view = once(stage[reader].decode(), previous, delta)
    view = once(view, 'speech-' + previous[:8], 'speech-' + delta[:8])
    stage[reader] = once(view, parent['installer'], sha(stage[installer])).encode()
    for name in (adapter, installer, reader, 'delta-v1/' + helper):
        compile(stage[name], name, 'exec')
    require(not any(original_plugin.encode() in data for data in stage.values()), 'stale plugin pin')
    return stage, dict(delta=delta, bundle=manifest['candidate'], installer=sha(stage[installer]),
                       reader=sha(stage[reader]), inventory=BASE['inventory'](stage), files=len(stage), deployed=False)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(publish(WORK / 'stage-v1', *inputs(), options.verify_only), sort_keys=True))
