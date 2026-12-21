#!/usr/bin/env python3
"""Build offline inputs for the cold, claimed-idle IMS variant. No deployment entry point."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-tty-20261213'
BASE = ROOT / 'out/pecm30-ims-withdraw-20261213/stage-v1/delta-v1'
LOADER = WORK / 'loader/pecm30-md-loader.ko'
NOTE = 'dee31aa6af76c8f264da66692655addff6f5035df938f96e7a5ff4371a5c108e'
PLUGIN = '9fd9741fd677c4bc906ff1a9cc59732f09e5f4e9686a2278619618bca7bd8700'


def sha(content):
    return hashlib.sha256(content).hexdigest()


def pinned(path, expected):
    data = path.read_bytes()
    if sha(data) != expected:
        raise ValueError('wrong input: ' + path.name)
    return data


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('ambiguous speech adapter')
    return source.replace(old, new)


def inputs():
    runtime = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-speech-tty.py'))['runtime']()
    source = ROOT / 'scripts/pecm30-ims-speech-identity.py'
    adapter = source.read_text()
    config = runpy.run_path(str(source), init_globals={'Path': Path})['ColdSpeech'].policy + '\n'
    legacy = ROOT / 'out/pecm30-speech-cold-20261212/payload-v21/candidate/install/etc/pecm30-speech.ini'
    previous = pinned(legacy, '26ee2c3588e40801c53103e1fdb7ed7ac757ef56fece8445d6033a9d07b67ca7').decode()
    if config != once(previous, 'handset-nonbt-cold-idle', 'handset-wired-cold-idle'):
        raise ValueError('unexpected profile change')
    loader = pinned(LOADER, '305451d1382ec9b46bd2cff5da4c6d023e27f89d78386131fdeec81216cde590')
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        note = Path(scratch) / 'note'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(note),
                        LOADER, Path(scratch) / 'copy'], check=True)
        pinned(note, NOTE)
    parent = BASE / 'isolated'
    agent = pinned(parent / 'pecm30-ims-netagent.py', '205863e5c609442019c16f8c728c330852765957ab366355d6daa80dda073f0b').decode()
    agent = once(agent, 'class SessionIdentity:', adapter + '\n\nclass SessionIdentity:')
    agent = once(agent, "'speech_port') == 'N', 'expected passive HS2 loader'",
                 "'speech_port') == 'Y', 'expected speech HS2 loader'")
    agent = once(agent, '        self.providers = self.provider_identity()',
                 '        self.providers = self.provider_identity()\n        self.speech_identity = None')
    agent = once(agent, 'class LhifAuthority(SessionIdentity):', '''        speech = ColdSpeech.inspect(self, process, boot, generation)
        if self.speech_identity is None:
            self.speech_identity = speech
        require(self.speech_identity == speech, 'speech owner replaced during IMS setup')


class LhifAuthority(SessionIdentity):''')
    helper = pinned(parent / 'pecm30-ims-private.py', '25b8cf25b108cffa9338d4b5986d992f8ca7708f30394bbaadb50dfea49b0d65').decode()
    helper = once(helper, 'e6d4e5ee9b80e54b621023009b4bc816d1e05163efd906ea0f431784438c1ae3', NOTE)
    helper = once(helper, '--serve-prefix-once', '--serve-speech-idle-prefix-once')
    helper = once(helper, "re.fullmatch('[a-f0-9]{64}', plugin_sha)", f"plugin_sha == '{PLUGIN}'")
    helper = once(helper, 'require(authority.providers == self.identity.providers',
                  'require(authority.speech_identity == self.identity.speech_identity and\n'
                  '                authority.providers == self.identity.providers')
    compile(agent, 'speech-agent', 'exec')
    compile(helper, 'speech-private', 'exec')
    files = {'loader': loader, 'runtime': runtime, 'plugin': pinned(BASE / 'candidate/plugin', PLUGIN),
             'pecm30-speech.ini': config.encode(),
             '60-pecm30-speech.conf': pinned(ROOT / 'scripts/ModemManager-pecm30-speech.conf',
                                            '39fcf1f3c5ed4003a12554976cd805db6db391709c211ec9428836e638839200'),
             'isolated/pecm30-ims-netagent.py': agent.encode(), 'isolated/pecm30-ims-private.py': helper.encode(),
             'isolated/pecm30-netagent-codec.py': pinned(parent / 'pecm30-netagent-codec.py',
                                                         '4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147'),
             'isolated/pecm30-dpmaif.ko': pinned(parent / 'pecm30-dpmaif.ko',
                                               '488dd26613971ff1836e383993dc07467bb271bcfe4f4613f43271e35b158015')}
    metadata = dict(schema='pecm30-ims-speech-overlay-v1', installed=False, installable=False, calls=False,
                    scope='fresh-claimed-idle', loader_note=NOTE, files={key: sha(value) for key, value in files.items()})
    files['overlay.json'] = (json.dumps(metadata, indent=2, sort_keys=True) + '\n').encode()
    return files


def build(output, verify):
    files = inputs()
    if not verify:
        output.mkdir(mode=0o700)
        (output / 'isolated').mkdir(mode=0o700)
        for name, data in files.items():
            with (output / name).open('xb') as stream:
                stream.write(data)
    if output.is_symlink() or {str(path.relative_to(output)) for path in output.rglob('*')} != set(files) | {'isolated'}:
        raise ValueError('unexpected overlay layout')
    for name, data in files.items():
        path = output / name
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError('invalid speech overlay: ' + name)
    print(json.dumps(dict(overlay=sha(files['overlay.json']), files=len(files), installable=False)))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    build(args.output, args.verify_only)
