#!/usr/bin/env python3
"""Pin only the native voice-list revision on top of the protected #305 cold exchange."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-voice-20261213'
BUILDER = ROOT / 'scripts/build-pecm30-ims-early.py'
if hashlib.sha256(BUILDER.read_bytes()).hexdigest() != '2fa0ff1302cd4d155330a4baf6b47b3b402ede55121d1e3e70c62402a3e76fb0':
    raise ValueError('reviewed early exchange builder changed')
EARLY = runpy.run_path(str(BUILDER))
checked, require, sha, canonical = (EARLY[key] for key in ('checked', 'require', 'sha', 'canonical'))
MANIFEST = '8bd2b42c63b7c696cb5038facf5071c2dfdaf5d7988758e65735c885e195565e'
EARLY_INVENTORY = '8f9a7010b545582954daee1964b03042661ecfd313fb7996a6adf389ea99dc1b'


def inputs():
    before = EARLY['build']('stage', True)
    require(before['inventory'] == EARLY_INVENTORY, 'wrong masked installation predecessor')
    files = EARLY['delta']()
    source = files.pop('delta.json')
    info = json.loads(source)
    directory = WORK / 'mm-v3'
    metadata = checked(directory / 'source-manifest.json', MANIFEST)
    candidate = json.loads(metadata)
    old = json.loads(files['evidence/mm.json'])['candidate_source']
    new = candidate['candidate_source']
    require(set(new) - set(old) == {'mm-ims-voice-pecm30.inc', 'pecm30-ims-voice.h'} and
            {name for name in old if old[name] != new[name]} ==
            {'mm-plugin-pecm30.c', 'mm-ims-control-pecm30.c', 'mm-ims-control-pecm30.h'}, 'unexpected voice change')
    for name, digest in new.items():
        checked(directory / name, digest)
    require(candidate['ims_voice_mode20_list_merge'] and not candidate['ims_voice_progress_validated_on_hardware'] and
            not candidate['ims_configuration_enabled_by_default'] and not candidate['native_speech_transport_automatic_open'],
            'non-passive voice candidate')
    plugin = checked(directory / 'libmm-plugin-pecm30.so', candidate['candidate_plugin_sha256'])
    EARLY['PARK']['TOOLS']['elf'](plugin, 3)
    bundle = json.loads(files['candidate/bundle'])
    bundle['installed_files'][info['targets']['plugin']] = sha(plugin)
    files.update({'candidate/plugin': plugin, 'candidate/bundle': canonical(bundle), 'evidence/mm.json': metadata})
    info.update(schema='pecm30-ims-voice-delta-v1', early_revision=sha(source), candidate=sha(files['candidate/bundle']),
                files={name: sha(content) for name, content in files.items()})
    files['delta.json'] = canonical(info)
    staged = EARLY['stage'](files)
    transaction = 'pecm30-ims-rsra-files.py'
    controller = 'pecm30-ims-park-isolated.py'
    previous = staged[transaction]
    once = EARLY['PARK']['once']
    revised = once(previous, sha(source).encode(), sha(files['delta.json']).encode())
    revised = once(revised, b'PARK_INITIAL, PARK_DELTA, EARLY_DELTA)',
                   b"PARK_INITIAL, PARK_DELTA, EARLY_DELTA, '" + sha(source).encode() + b"')")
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
