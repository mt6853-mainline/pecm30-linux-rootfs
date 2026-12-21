#!/usr/bin/env python3
"""Build the matched private peer and registration controller for the #305 cold exchange."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-watch-20261213'
BUILDER = ROOT / 'scripts/build-pecm30-ims-voice.py'
if hashlib.sha256(BUILDER.read_bytes()).hexdigest() != '0f26c69ab9ff477befb9d0cf04c98c13f769edcb842fd99ba88b87c92421bf7c':
    raise ValueError('unexpected predecessor builder')
VOICE = runpy.run_path(str(BUILDER))
PARK = VOICE['EARLY']['PARK']
checked, require, sha, canonical, once = (PARK[key] for key in ('checked', 'require', 'sha', 'canonical', 'once'))
MANIFEST = '6ab734e16bb67fe39a7b338ed087d88264c8349c06daf0991733f8111c240905'
HELPER = 'bf6b09a71daee7a65eec17b44c4fa628c34d26f3196453851b8de1a8e387c0c2'
PREVIOUS = '602efada0d08db57b920e538759e5172de6b0e27b58a6a55997c862bdf6cefbe'


def inputs():
    require(VOICE['build'](True)['delta'] == PREVIOUS, 'wrong predecessor')
    files, staged = VOICE['inputs']()
    info = json.loads(files.pop('delta.json'))
    directory = WORK / 'mm-v1'
    metadata = checked(directory / 'source-manifest.json', MANIFEST)
    manifest = json.loads(metadata)
    old = json.loads(files['evidence/mm.json'])['candidate_source']
    new = manifest['candidate_source']
    require(len(new) == 98 and new.keys() == old.keys() and {name for name in new if new[name] != old[name]} ==
            {'mm-ims-control-pecm30.c'}, 'unexpected plugin changes')
    require(not manifest['ims_configuration_enabled_by_default'] and not manifest['native_speech_transport_automatic_open']
            and manifest['ims_voice_mode20_list_merge'], 'expected passive configuration')
    for name, digest in new.items():
        checked(directory / name, digest)
    plugin = checked(directory / 'libmm-plugin-pecm30.so', manifest['candidate_plugin_sha256'])
    PARK['TOOLS']['elf'](plugin, 3)
    bundle = json.loads(files['candidate/bundle'])
    bundle['installed_files'][info['targets']['plugin']] = sha(plugin)
    files.update({'candidate/plugin': plugin, 'candidate/bundle': canonical(bundle), 'evidence/mm.json': metadata})
    name = 'pecm30-ims-private.py'
    frozen = PARK['RSRA']['PREFIX_WORK'] / 'frozen' / name
    original = checked(frozen, PARK['RSRA']['PREFIX_AGENTS'][name])
    current = checked(WORK / 'frozen' / name, HELPER)
    middle = slice(original.index(b'MODULE_SHA ='), original.index(b'def receive(peer):'))
    require(current.count(original[middle]) == 1, 'changed DMA guard')
    pinned = files['isolated/' + name]
    helper = once(current, original[middle], pinned[pinned.index(b'MODULE_SHA ='):pinned.index(b'def receive(peer):')])
    require(sha(files['isolated/pecm30-dpmaif.ko']).encode() in helper and b'ims_stop_enabled' in helper,
            'missing DMA or loader pins')
    compile(helper, name, 'exec')
    files['isolated/' + name] = helper
    info.update(schema='pecm30-ims-watch-delta-v1', voice_revision=PREVIOUS, candidate=sha(files['candidate/bundle']),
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
