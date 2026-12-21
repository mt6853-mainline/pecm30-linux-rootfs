#!/usr/bin/env python3
"""Build the ACK/ifdown controller and bind all consumers to the same ARM64 plugin."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-ifdown-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-mmservice.py'))
sha, checked, canonical, inventory, require, once = (BASE[key] for key in
    ('sha', 'checked', 'canonical', 'inventory', 'require', 'once'))
PROOF = '1132920edc251246253c5e978a70d7e852716b916741489ee8060f91588c49e4'
BUILD = '33b9835e16c5be54d80b4d90f0cee30fb3642c28b1d93d5deba5fc52ed75f675'
HELPER = 'isolated/pecm30-ims-private.py'


def update_plugin(package, parent, manifest, source, build_hash, original, unit, daemon):
    build = json.loads(checked(source / 'source-manifest.json', build_hash))
    require(original['candidate_plugin_sha256'] == parent['plugin'] and len(build['candidate_source']) == 98 and
            original['candidate_source'].keys() == build['candidate_source'].keys(), 'wrong build parent')
    units = {unit} if isinstance(unit, str) else set(unit)
    require(units and units <= build['candidate_source'].keys(), 'unknown plugin source')
    for name, digest in build['candidate_source'].items():
        checked(source / name, digest)
        require((digest != original['candidate_source'][name]) == (name in units), 'source drift')
    plugin = build['candidate_plugin_sha256']
    package['candidate/plugin'] = checked(source / 'libmm-plugin-pecm30.so', plugin)
    service = once(package['rollback/service'].decode(), parent['plugin'], plugin)
    if daemon:
        old_path, new_path, new_digest = daemon
        require(manifest['service_inputs'][old_path] == parent['daemon'] and service.count(old_path) == 2 and
                new_path not in manifest['service_inputs'], 'wrong daemon source')
        service = once(service.replace(old_path, new_path), parent['daemon'], new_digest)
        manifest['service_inputs'][new_path] = new_digest
    package['candidate/service'] = service.encode()
    speech = json.loads(package['evidence/speech.json'])
    pins = speech['files']
    require(pins['plugin'] == json.loads(package['evidence/mm.json'])['candidate_plugin_sha256'] and
            pins[HELPER] == sha(package[HELPER]), 'wrong helper source')
    package[HELPER] = once(package[HELPER].decode(), f"plugin_sha == '{pins['plugin']}'",
                           f"plugin_sha == '{plugin}'").encode()
    pins.update(plugin=plugin)
    pins[HELPER] = sha(package[HELPER])
    package['evidence/speech.json'] = canonical(speech)
    package['evidence/mm.json'] = canonical(build)
    bundle = json.loads(package['rollback/bundle'])
    installed = bundle['installed_files']
    for name in ('plugin', 'service'):
        target = manifest['targets'][name]
        require(installed[target] == parent[name] == sha(package['rollback/' + name]), 'rollback drift')
        installed[target] = sha(package['candidate/' + name])
    package['candidate/bundle'] = canonical(bundle)


def verify_pins(package, manifest):
    plugin = sha(package['candidate/plugin'])
    installed = json.loads(package['candidate/bundle'])['installed_files']
    pins = json.loads(package['evidence/speech.json'])['files']
    require(pins['plugin'] == plugin == json.loads(package['evidence/mm.json'])['candidate_plugin_sha256'] and
            pins[HELPER] == sha(package[HELPER]) and package[HELPER].count(f"plugin_sha == '{plugin}'".encode()) == 1 and
            package['candidate/service'].count(plugin.encode()) == 1, 'mismatched service, helper or build pin')
    for name in ('plugin', 'service'):
        require(installed[manifest['targets'][name]] == sha(package['candidate/' + name]), 'bundle drift')


def transaction(text, record, previous, delta, prior_head, new_head):
    text = once(text, record['delta'], delta)
    anchor = "self.manifest['predecessor'] == "
    text = once(text, anchor + repr(previous), anchor + repr(record['delta']))
    text = once(text, f"self.head = self.parent / '{prior_head}-active.json'", f"self.head = self.parent / '{new_head}-active.json'")
    anchor = "        require(all(current[name]['sha256'] == data['sha256'] for name, data in self.records.items()),"
    return once(text, anchor, f'''        parent = self.parent / 'rsra-{record['delta']}'
        head = self.parent / '{prior_head}-active.json'
        require(FILES.capture(head, False)['sha256'] == {record['head']!r} and
                FILES.capture(parent / 'plan.json', False)['sha256'] == {record['plan']!r} and
                not os.path.lexists(parent / 'receipt'), 'MM predecessor not published')
        plan = BUILD.read_json(BUILD.read(parent / 'plan.json'))
        require(plan['delta'] == {record['delta']!r} and plan['boot'] == {record['masked']!r} and
                plan['before'] == current and set(plan['seeds']) == set(self.targets), 'MM plan changed')
        for name, target in self.targets.items():
            require(FILES.capture(parent / name, False) == current[target], 'MM rollback changed')
            current[target] = plan['seeds'][name]
''' + anchor)


def inputs():
    files, parent = BASE['inputs']()
    require(parent['inventory'] == 'bd5f0334990398f814def3196f53f5fc866972998e52fe0c1409197f156e2f55', 'wrong base')
    proof = checked(ROOT / 'artifacts/pecm30-ims-ifdown-20261214/proof.json', PROOF)
    original = json.loads((BASE['BASE']['WORK'] / 'mm-v1/source-manifest.json').read_bytes())
    return upgrade(files, parent, proof, 'mmservice', 'ifdown', WORK / 'mm-v2', BUILD, original, 'mm-ims-control-pecm30.c')


def upgrade(files, parent, proof, prior_head, new_head, source, build_hash, original, unit, daemon=None):
    record = json.loads(proof)
    require(record['delta'] == parent['delta'] and record['bundle'] == parent['candidate'] and
            record['anchors'] == 74 and record['nv_hashes_verified'] == 5 and record['audio'] == 'claimed-idle' and
            not record['ims_registered'] and not record['bearers'], 'unverified publication')
    package = {key[9:]: files.pop(key) for key in list(files) if key.startswith('delta-v1/')}
    manifest = json.loads(package.pop('delta.json'))
    previous = manifest['predecessor']
    live = json.loads(package['evidence/live.json'])
    require(set(manifest['targets']) == set(BASE['ORDER']), 'unexpected targets')
    for name, target in manifest['targets'].items():
        data = package['candidate/' + name]
        package['rollback/' + name] = data
        live[target].update(sha256=sha(data), bytes=len(data))
    package['evidence/live.json'] = canonical(live)
    update_plugin(package, parent, manifest, source, build_hash, original, unit, daemon)
    verify_pins(package, manifest)
    manifest.update(source_boot=record['boot'], source=record['bundle'], predecessor=record['delta'],
                    candidate=sha(package['candidate/bundle']), files={name: sha(data) for name, data in package.items()})
    package['delta.json'] = canonical(manifest)
    delta = sha(package['delta.json'])
    files.update({'delta-v1/' + name: data for name, data in package.items()})
    swap = 'pecm30-ims-rsra-files.py'
    installer = 'pecm30-ims-park-isolated.py'
    reader = 'pecm30-ims-speech-check.py'
    exit_tool = 'pecm30-ims-masked-exit.py'
    prior = files.copy()
    files['source-private.json'] = proof
    files[swap] = transaction(prior[swap].decode(), record, previous, delta, prior_head, new_head).encode()
    text = prior[installer].decode()
    for name in (swap, 'source-private.json'):
        text = once(text, sha(prior[name]), sha(files[name]))
    text = once(text, json.loads(prior['source-private.json'])['boot'], record['boot'])
    files[installer] = once(text, previous, record['delta']).encode()
    for name in (reader, exit_tool, 'pecm30-ims-admission.py'):
        dependency = installer if name == reader else reader
        text = once(prior[name].decode(), sha(prior[dependency]), sha(files[dependency]))
        text = once(text, record['delta'], delta)
        text = once(text, 'speech-' + record['delta'][:8], 'speech-' + delta[:8])
        if daemon and name == reader:
            text = once(once(text, daemon[0], daemon[1]), parent['daemon'], daemon[2])
        if name == exit_tool:
            text = once(text, record['bundle'], manifest['candidate'])
        files[name] = text.encode()
    for name, content in files.items():
        if name.endswith('.py'):
            compile(content, name, 'exec')
    return files, dict(delta=delta, candidate=manifest['candidate'], plugin=sha(package['candidate/plugin']),
                       daemon=daemon[2] if daemon else parent['daemon'], service=sha(package['candidate/service']), inventory=inventory(files))


if __name__ == '__main__':
    BASE['BASE']['PARENT']['publish'](WORK, inputs)
