#!/usr/bin/env python3
"""Offline, reversible IMS prefix + terminal handoff delta for the LHIF-v1 installation."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-park-20261213'
SOURCE = ROOT / 'scripts/build-pecm30-ims-rsra.py'
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != 'ea453d3c9758ccdb9981ff855df611df2ce95a44fa74a533f9f2ba227429e1e5':
    raise ValueError('unexpected prefix builder')
RSRA = runpy.run_path(str(SOURCE))
TOOLS = RSRA['TOOLS']
checked, require, sha, canonical = (TOOLS[key] for key in ('checked', 'require', 'sha', 'canonical'))
PREFIX = 'b72bbe50ca93159b0611e0994a73fca1c6bd7aa342f2e9d41a39fd44f9055667'
METADATA = '469332f19334d6c0e604efc932d96d1188122bd03a3bc8ba520a065a69e163af'
RUNTIME = 'assets/pecm30-md-runtime-test'
MODULES = {
    'loader': ('b6a697278be3fb5eea06af0c0dee51f1aa91b71824f996d717aadd36678f1f41',
               'e6d4e5ee9b80e54b621023009b4bc816d1e05163efd906ea0f431784438c1ae3'),
    'dpmaif': ('902983a6ac0bfef7809e5197be1dfdaa5c805ced138f672192b397510d2100ab',
               '29a0c13cfc8077d6d0ae41c0486c6076a58199ebfbc2dabc42b72628040f97bb'),
}


def module(role):
    name, _, _, dependency = TOOLS['DRIVERS'][role]
    path = WORK / 'src' / role / (name + '.ko')
    digest, note = MODULES[role]
    content = checked(path, digest)
    TOOLS['elf'](content, 1)
    for field, value in (('name', name.replace('-', '_')), ('depends', dependency),
                         ('vermagic', TOOLS['KERNEL'] + ' SMP preempt mod_unload aarch64')):
        require(subprocess.check_output(['modinfo', '-F', field, path], text=True).strip() == value, field)
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        target = Path(scratch) / 'note'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(target),
                        path, Path(scratch) / 'copy'], check=True)
        checked(target, note)
    return content


def once(content, anchor, replacement):
    require(content.count(anchor) == 1, 'missing or ambiguous source anchor')
    return content.replace(anchor, replacement)


def inputs(*, historical=False):
    files = RSRA['inputs'](prefix=True)
    TOOLS['verify'](RSRA['PREFIX_WORK'] / 'delta-v1', files)
    require(sha(files['delta.json']) == PREFIX, 'not the pinned prefix revision')
    delta = json.loads(files.pop('delta.json'))
    inventory = json.loads(files['evidence/live.json'])
    parent = json.loads(checked(RSRA['PARENT'] / 'delta.json', RSRA['PREVIOUS']))
    targets = dict(parent['targets'], runtime=TOOLS['BASE'] + RUNTIME)
    for key in ('loader', 'pins', 'runtime'):
        path = (TOOLS['OLD'] / 'candidate/bundle' / RUNTIME if key == 'runtime' else
                RSRA['PARENT'] / 'candidate' / key)
        record = inventory[targets[key]]
        require(record['mode'] == '0o600', 'unexpected rollback permissions')
        files['rollback/' + key] = checked(path, record['sha256'])
    files['candidate/loader'] = module('loader')
    files['isolated/pecm30-dpmaif.ko'] = module('dpmaif')
    anchor = b'md_src_lock_en=1 speech_port=0\n'
    runtime = once(files['rollback/runtime'], anchor, anchor[:-1] + b' ims_stop_enabled=1\n')
    subprocess.run(['sh', '-n'], input=runtime, check=True)
    files['candidate/runtime'] = runtime
    helper = files['isolated/pecm30-ims-private.py']
    for source, target in ((RSRA['PREFIX_DRIVER'], MODULES['dpmaif'][0]),
                           (RSRA['PREFIX_NOTE'], MODULES['dpmaif'][1]),
                           (TOOLS['DRIVERS']['loader'][2], MODULES['loader'][1])):
        helper = once(helper, source.encode(), target.encode())
    anchor = b"        require(provider('pecm30_md_loader') == self.identity.providers[1], 'loader replaced')\n"
    helper = once(helper, anchor, anchor +
                  b"        require(self.parameter('pecm30_md_loader', 'ims_stop_enabled') == 'Y' and\n"
                  b"                self.parameter('pecm30_md_loader', 'ims_stop_stage') == '0' and\n"
                  b"                self.parameter('pecm30_md_loader', 'ims_stop_error') == '0', 'loader not ready')\n")
    compile(helper, 'pecm30-ims-private.py', 'exec')
    files['isolated/pecm30-ims-private.py'] = helper
    pins = json.loads(files['rollback/pins'])
    bundle = json.loads(files['candidate/bundle'])
    if not historical:
        directory = WORK / 'mm-v2'
        metadata = checked(directory / 'source-manifest.json', METADATA)
        updated = json.loads(metadata)
        previous = json.loads(files['evidence/mm.json'])['candidate_source']
        current = updated['candidate_source']
        require(current.keys() == previous.keys() and {key for key in current if current[key] != previous[key]} ==
                {'mm-ims-control-pecm30.c'}, 'not the registration generation fix')
        require(not updated['ims_configuration_enabled_by_default'] and not updated['native_speech_transport_automatic_open'],
                'not the passive revision')
        for name, digest in current.items():
            checked(directory / name, digest)
        plugin = checked(directory / 'libmm-plugin-pecm30.so', updated['candidate_plugin_sha256'])
        TOOLS['elf'](plugin, 3)
        files['candidate/plugin'] = plugin
        files['evidence/mm.json'] = metadata
        bundle['installed_files'][targets['plugin']] = sha(plugin)
    for key, name in (('loader', TOOLS['LOADER']), ('runtime', RUNTIME), ('pins', TOOLS['PINS'])):
        old = sha(files['rollback/' + key])
        require(bundle['files'][name] == old, 'inconsistent bundle predecessor')
        if key == 'pins':
            files['candidate/pins'] = canonical(pins)
        else:
            require(pins[Path(name).name] == old, 'inconsistent asset pin')
            pins[Path(name).name] = sha(files['candidate/' + key])
        bundle['files'][name] = sha(files['candidate/' + key])
    files['candidate/bundle'] = canonical(bundle)
    require(all(files['candidate/' + key] != files['rollback/' + key] for key in targets), 'empty swap')
    delta.update(schema='pecm30-ims-park-delta-v1' if historical else 'pecm30-ims-park-delta-v2',
                 targets=targets, candidate=sha(files['candidate/bundle']),
                 prefix_revision=PREFIX, terminal_interface=True, automatic_stop=False,
                 files={name: sha(content) for name, content in files.items()})
    files['delta.json'] = canonical(delta)
    return files


def build(directory, verify_only):
    os.umask(0o077)
    expected = inputs(historical=verify_only and directory.name == 'delta-v1')
    if not verify_only:
        require(directory.parent.resolve() == WORK.resolve() and directory.name == 'delta-v2', 'use delta-v2 under WORK')
        directory.mkdir(mode=0o700)
        for name, content in expected.items():
            path = directory / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(content)
    TOOLS['verify'](directory, expected)
    return dict(delta=sha(expected['delta.json']), candidate=sha(expected['candidate/bundle']),
                files=len(expected), deployed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.directory, options.verify_only), sort_keys=True))
