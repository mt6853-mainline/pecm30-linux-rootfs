#!/usr/bin/env python3
"""Stage same-owner IMS continuity without changing the cold admission protocol."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
WORK = ROOT / 'out/pecm30-ims-speech-handoff-20261213'
LOADER = ROOT / 'out/pecm30-ims-speech-owner-20261213/loader.mwfcjig2'
STACK = runpy.run_path(str(SCRIPTS / 'build-pecm30-ims-speech-stack.py'))
BASE = STACK['BASE']
require, sha, checked, canonical, once = (BASE[name] for name in ('require', 'sha', 'checked', 'canonical', 'once'))
PREVIOUS = 'a7657624e9895c6087a9fd318ec645b1f83aafe7b5332b203cf84efdebdcc06f'
PLUGIN = '5831623c58fbcad67d89c6a557dab316922c036758f6bd5f0aff882b28c18491'
PROVIDER = 'da07ae497c5b5ddff5528fede6317b92d3d86fa858f3fdfb3f9d31962fded665'
NOTE = '53a1fb3be704ca240668933f8b3ddcf619eeca4ebc491851ca767620393a47d4'
AGENT = 'isolated/pecm30-ims-netagent.py'
PRIVATE = 'isolated/pecm30-ims-private.py'


def adapt(source):
    modules = [(SCRIPTS / f'pecm30-ims-speech-{name}.py').read_text() for name in ('continuity', 'handoff')]
    source = once(source, 'class SessionIdentity:', '\n\n'.join([*modules, 'class SessionIdentity:']))
    source = once(source, '        self.speech_identity = None',
                  '        self.speech_identity = None\n        self.speech_handoff = None')
    return once(source, '''        speech = ColdSpeech.inspect(self, process, boot, generation)
        if self.speech_identity is None:
            self.speech_identity = speech
        require(self.speech_identity == speech, 'speech owner replaced during IMS setup')''', '''        if self.speech_handoff is None:
            self.speech_handoff = SpeechHandoff(self, process, boot, generation)
            self.speech_identity = self.speech_handoff.identity
        else:
            self.speech_handoff.check(self, process, boot, generation)
        require(self.speech_identity == self.speech_handoff.identity, 'replaced speech owner')''')


def inputs():
    stage, parent = STACK['inputs']()
    require(parent['delta'] == PREVIOUS and parent['inventory'] ==
            '898c743ab0583939762b52c9d4614a6ad495e187f998f32319d4b31c65bb08dd', 'wrong parent')
    files = {key[9:]: stage.pop(key) for key in list(stage) if key.startswith('delta-v1/')}
    manifest = json.loads(files.pop('delta.json'))
    source = WORK / 'mm-v1'
    record = json.loads(files['evidence/mm.json'])
    unit = 'pecm30-speech-backend.c'
    record['candidate_source'][unit] = sha((SCRIPTS / unit).read_bytes())
    record['candidate_plugin_sha256'] = PLUGIN
    require(len(record['candidate_source']) == 98 and json.loads((source / 'source-manifest.json').read_bytes()) == record,
            'unexpected MM changes')
    for name, digest in record['candidate_source'].items():
        checked(source / name, digest)
    files['evidence/mm.json'] = canonical(record)
    files['candidate/plugin'] = checked(source / 'libmm-plugin-pecm30.so', PLUGIN)
    module = LOADER / 'pecm30-md-loader.ko'
    files['candidate/loader'] = checked(module, PROVIDER)
    checked(LOADER / 'pecm30-ims-speech-owner.inc', sha((SCRIPTS / 'pecm30-ims-speech-owner.inc').read_bytes()))
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        note = Path(scratch) / 'build.note'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(note),
                        module, Path(scratch) / 'copy'], check=True)
        checked(note, NOTE)
    speech = json.loads(files['evidence/speech.json'])
    previous_note = speech['loader_note']
    files[AGENT] = adapt(files[AGENT].decode()).encode()
    helper = once(files[PRIVATE].decode(), previous_note, NOTE)
    helper = once(helper, STACK['PLUGIN'], PLUGIN)
    files[PRIVATE] = once(helper, '--serve-speech-idle-prefix-once', '--serve-speech-handoff-prefix-once').encode()
    speech.update(loader_note=NOTE, scope='fresh-then-continuous')
    for name in (AGENT, PRIVATE, 'loader', 'plugin'):
        speech['files'][name] = sha(files[name if name.startswith('isolated/') else 'candidate/' + name])
    files['evidence/speech.json'] = canonical(speech)
    bundle = json.loads(files['candidate/bundle'])
    pins = json.loads(files['candidate/pins'])
    pins[module.name] = PROVIDER
    files['candidate/pins'] = canonical(pins)
    for name in ('loader', 'pins'):
        relative = manifest['targets'][name].removeprefix(BASE['RUNTIME'])
        require(bundle['files'][relative] == manifest['files']['candidate/' + name], 'unknown radio asset')
        bundle['files'][relative] = sha(files['candidate/' + name])
    bundle['installed_files'][manifest['targets']['plugin']] = PLUGIN
    files['candidate/bundle'] = canonical(bundle)
    manifest.update(speech_stack_revision=PREVIOUS, candidate=sha(files['candidate/bundle']),
                    files={name: sha(data) for name, data in files.items()})
    files['delta.json'] = canonical(manifest)
    delta = sha(files['delta.json'])
    stage.update({'delta-v1/' + key: data for key, data in files.items()})
    adapter, installer = 'pecm30-ims-rsra-files.py', 'pecm30-ims-park-isolated.py'
    old = sha(stage[adapter])
    revised = once(stage[adapter].decode(), PREVIOUS, delta)
    stage[adapter] = once(revised, 'PARK_DELTA, EARLY_DELTA, ', f"PARK_DELTA, EARLY_DELTA, '{PREVIOUS}', ").encode()
    stage[installer] = once(stage[installer].decode(), old, sha(stage[adapter])).encode()
    reader = 'pecm30-ims-speech-check.py'
    view = once(BASE['reader'](delta, sha(stage[installer])).decode(), previous_note, NOTE)
    stage[reader] = once(view, "    return net.ColdSpeech.inspect(view, Path('/proc', str(manager[0])), boot, '1')",
                         "    return net.SpeechHandoff(view, Path('/proc', str(manager[0])), boot, '1').identity").encode()
    for name in (adapter, installer, reader, 'delta-v1/' + PRIVATE, 'delta-v1/' + AGENT):
        compile(stage[name], name, 'exec')
    return stage, dict(delta=delta, bundle=manifest['candidate'], installer=sha(stage[installer]),
                       reader=sha(stage[reader]), inventory=BASE['inventory'](stage), files=len(stage), deployed=False)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(STACK['publish'](WORK / 'stage-v1', *inputs(), options.verify_only), sort_keys=True))
