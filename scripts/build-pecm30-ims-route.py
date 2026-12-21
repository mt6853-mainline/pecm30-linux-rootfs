#!/usr/bin/env python3
"""Build a passive #305 SMS routing revision over the verified IMS watch package."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-route-20261213'
BUILDER = ROOT / 'scripts/build-pecm30-ims-watch.py'
if hashlib.sha256(BUILDER.read_bytes()).hexdigest() != 'e288e8162a1231542a55399484a88b6af301b1b48d0d8b15028bf08ed7471042':
    raise ValueError('unexpected watch predecessor')
WATCH = runpy.run_path(str(BUILDER))
checked, require, sha, canonical, once = (WATCH[key] for key in ('checked', 'require', 'sha', 'canonical', 'once'))
MANIFEST = '23856e9b2f2561e5aa31ca2ee033f3987e03440db94cb20f6eb210282553c129'
PREVIOUS = '96a2753b575e992db5a76fbb415c430a68248142e1f729967c189c9214966b26'


def inputs():
    require(WATCH['build'](True)['delta'] == PREVIOUS, 'watch package changed')
    files, staged = WATCH['inputs']()
    info = json.loads(files.pop('delta.json'))
    directory = WORK / 'mm-v1'
    metadata = checked(directory / 'source-manifest.json', MANIFEST)
    manifest = json.loads(metadata)
    old = json.loads(files['evidence/mm.json'])['candidate_source']
    new = manifest['candidate_source']
    require(len(new) == 98 and new.keys() == old.keys() and {name for name in new if new[name] != old[name]} ==
            {'mm-sms-receive-pecm30.c'}, 'unexpected SMS changes')
    require(not manifest['ims_configuration_enabled_by_default'] and not manifest['native_speech_transport_automatic_open']
            and manifest['ims_voice_mode20_list_merge'], 'expected passive configuration')
    for name, digest in new.items():
        checked(directory / name, digest)
    plugin = checked(directory / 'libmm-plugin-pecm30.so', manifest['candidate_plugin_sha256'])
    WATCH['PARK']['TOOLS']['elf'](plugin, 3)
    bundle = json.loads(files['candidate/bundle'])
    bundle['installed_files'][info['targets']['plugin']] = sha(plugin)
    files.update({'candidate/plugin': plugin, 'candidate/bundle': canonical(bundle), 'evidence/mm.json': metadata})
    info.update(schema='pecm30-ims-route-delta-v1', watch_revision=PREVIOUS, candidate=sha(files['candidate/bundle']),
                files={path: sha(content) for path, content in files.items()})
    files['delta.json'] = canonical(info)
    staged.update({'delta-v1/' + path: content for path, content in files.items()})
    transaction = 'pecm30-ims-rsra-files.py'
    controller = 'pecm30-ims-park-isolated.py'
    previous = staged[transaction]
    revised = once(previous, PREVIOUS.encode(), sha(files['delta.json']).encode())
    revised = once(revised, b'PARK_DELTA, EARLY_DELTA, ', b"PARK_DELTA, EARLY_DELTA, '" + PREVIOUS.encode() + b"', ")
    staged[transaction] = revised
    staged[controller] = once(staged[controller], sha(previous).encode(), sha(revised).encode())
    for name in (controller, transaction):
        compile(staged[name], name, 'exec')
    return files, staged


def build(verify):
    os.umask(0o077)
    files, staged = inputs()
    for name, expected in [('delta-v1', files), ('stage-v1', staged)]:
        directory = WORK / name
        if not verify:
            directory.mkdir(mode=0o700)
            for relative, content in expected.items():
                target = directory / relative
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open('xb') as stream:
                    stream.write(content)
        directories = {directory, *((directory / path).parent for path in expected)}
        require({directory, *directory.rglob('*')} == directories | {directory / path for path in expected}, 'mixed stage')
        for path in directories:
            require(stat.S_ISDIR(path.lstat().st_mode) and stat.S_IMODE(path.lstat().st_mode) == 0o700, 'unsafe directory')
        for relative, content in expected.items():
            path = directory / relative
            require(stat.S_IMODE(path.lstat().st_mode) == 0o600, 'unsafe file')
            checked(path, sha(content))
    return dict(delta=sha(files['delta.json']), bundle=sha(files['candidate/bundle']), files=len(staged),
                inventory=sha(canonical({path: sha(content) for path, content in staged.items()})), deployed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    print(json.dumps(build(parser.parse_args().verify_only), sort_keys=True))
