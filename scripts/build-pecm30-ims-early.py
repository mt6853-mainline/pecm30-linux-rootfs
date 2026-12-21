#!/usr/bin/env python3
"""Assemble the private masked #305 installer and reversible observer update offline."""

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-early-20261213'
SCRIPT = ROOT / 'scripts/build-pecm30-ims-park.py'
if hashlib.sha256(SCRIPT.read_bytes()).hexdigest() != '201f8d667cdd3706271b2a0e70f570fae8053846bcca8d17850ca7a1fbdb157c':
    raise ValueError('unexpected predecessor builder')
PARK = runpy.run_path(str(SCRIPT))
checked, require, sha, canonical = (PARK[key] for key in ('checked', 'require', 'sha', 'canonical'))
MANIFEST = '9c9fc59e59887e72aa7f42f6684f77afb9b5439ee3cb37f8a331eba6feb558f3'


def delta():
    files = PARK['inputs']()
    PARK['TOOLS']['verify'](PARK['WORK'] / 'delta-v2', files)
    previous = files.pop('delta.json')
    info = json.loads(previous)
    directory = WORK / 'mm-v1'
    manifest = checked(directory / 'source-manifest.json', MANIFEST)
    candidate = json.loads(manifest)
    old = json.loads(files['evidence/mm.json'])['candidate_source']
    new = candidate['candidate_source']
    require(old.keys() == new.keys() and len(new) == 96 and {key for key in new if old[key] != new[key]} ==
            {'mm-ims-control-pecm30.c', 'mm-ims-pecm30.c', 'mm-ims-pecm30.h'}, 'unexpected observer delta')
    require(not candidate['ims_configuration_enabled_by_default'] and not candidate['native_speech_transport_automatic_open'],
            'passive build required')
    for name, digest in new.items():
        checked(directory / name, digest)
    plugin = checked(directory / 'libmm-plugin-pecm30.so', candidate['candidate_plugin_sha256'])
    PARK['TOOLS']['elf'](plugin, 3)
    files['evidence/mm.json'] = manifest
    files['candidate/plugin'] = plugin
    bundle = json.loads(files['candidate/bundle'])
    bundle['installed_files'][info['targets']['plugin']] = sha(plugin)
    files['candidate/bundle'] = canonical(bundle)
    info.update(schema='pecm30-ims-early-delta-v1', candidate=sha(files['candidate/bundle']), park_revision=sha(previous),
                files={name: sha(content) for name, content in files.items()})
    files['delta.json'] = canonical(info)
    return files


def stage(files):
    source = ROOT / 'scripts/pecm30-ims-park-isolated.py'
    values = {node.targets[0].id: ast.literal_eval(node.value) for node in ast.parse(source.read_bytes()).body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and
              node.targets[0].id in ('DEPS', 'SOURCE', 'BACKUP')}
    dependencies = dict(values['DEPS'], **{
        'pecm30-ims-lhif-files.py': '3a25c317bfe6c8896efc4f33419d4e5608914b3a33d40ec79079a3362d8a87e5',
        'pecm30-speech-cold-files.py': '2aa142bd74e83329fe40a73eeefc653f0503a62231b9059cc6abc485d5d4ef34',
        'build-pecm30-speech-cold-payload.py': 'bdb5c9864f0908c3b17e2549a043241b193db628b1a950c48333b6d062b6380e',
    })
    expected = {name: checked(source.with_name(name), digest) for name, digest in dependencies.items()}
    expected[source.name] = source.read_bytes()
    expected['source-private.json'] = checked(ROOT / 'artifacts/pecm30-ims-park-20261213/source-private.json', values['SOURCE'])
    expected['nv-manifest.json'] = checked(ROOT / 'backups/pecm30-nv-current-20261211T123730Z/manifest.json', values['BACKUP'])
    expected.update({'delta-v1/' + name: content for name, content in files.items()})
    return expected


def build(kind, verify):
    os.umask(0o077)
    files = delta()
    target = WORK / (kind + '-v1')
    expected = files
    if kind == 'stage':
        PARK['TOOLS']['verify'](WORK / 'delta-v1', files)
        expected = stage(files)
    if not verify:
        target.mkdir(mode=0o700)
        for name, content in expected.items():
            path = target / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(content)
    directories = {target, *((target / name).parent for name in expected)}
    require({target, *target.rglob('*')} == directories | {target / name for name in expected}, 'wrong inventory')
    for path in directories:
        require(stat.S_ISDIR(path.lstat().st_mode) and stat.S_IMODE(path.lstat().st_mode) == 0o700, 'unprotected directory')
    for name, content in expected.items():
        path = target / name
        require(stat.S_IMODE(path.lstat().st_mode) == 0o600 and path.lstat().st_nlink == 1, 'unprotected file')
        checked(path, sha(content))
    return dict(files=len(expected), inventory=sha(canonical({name: sha(content) for name, content in expected.items()})),
                delta=sha(files['delta.json']), bundle=sha(files['candidate/bundle']), deployed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=('delta', 'stage'))
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    print(json.dumps(build(args.kind, args.verify_only), sort_keys=True))
