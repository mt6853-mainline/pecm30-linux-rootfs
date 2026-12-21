#!/usr/bin/env python3
"""Prepare the VoPS observation update on the verified match publication."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-vops-order-20261214'
PARENT = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-match.py'))
sha, checked, canonical, inventory, require, once = (PARENT[name] for name in
    ('sha', 'checked', 'canonical', 'inventory', 'require', 'once'))
PLUGIN = '2484226d24f05d7a0537432c6b8751c91f04a353b45d397a8ebaf24e0178b64f'
CLIENT = '5e9830869ac997f11fbef88a306045fa16c18e6575f48a66da020c003cd7f194'
PROOF = '8729a7890f5efe901371d52ef81c99c14d9e3789ee3739badcf26e6dc280bb9f'


def transaction(text, record, previous, delta):
    text = once(text, record['delta'], delta)
    anchor = "self.manifest['predecessor'] == "
    text = once(text, anchor + repr(previous), anchor + repr(record['delta']))
    text = once(text, "self.head = self.parent / 'match-active.json'", "self.head = self.parent / 'vops-order-active.json'")
    anchor = "        require(all(current[name]['sha256'] == data['sha256'] for name, data in self.records.items()),"
    return once(text, anchor, f'''        parent = self.parent / 'rsra-{record['delta']}'
        head = self.parent / 'match-active.json'
        require(FILES.capture(head, False)['sha256'] == {record['head']!r} and
                FILES.capture(parent / 'plan.json', False)['sha256'] == {record['plan']!r} and
                not os.path.lexists(parent / 'receipt'), 'match predecessor not published')
        plan = BUILD.read_json(BUILD.read(parent / 'plan.json'))
        require(plan['delta'] == {record['delta']!r} and plan['boot'] == {record['masked']!r} and
                plan['before'] == current and set(plan['seeds']) == set(self.targets), 'match plan changed')
        for name, target in self.targets.items():
            require(FILES.capture(parent / name, False) == current[target], 'match rollback changed')
            current[target] = plan['seeds'][name]
''' + anchor)


def inputs():
    files, parent = PARENT['inputs']()
    require(parent['inventory'] == 'ea6a8a806295ea11f9a0aae6002753b77048cdc42f7db469ddc0d4c29a6c7d5c', 'parent drift')
    evidence = checked(ROOT / 'artifacts/pecm30-ims-vops-order-20261214/proof.json', PROOF)
    record = json.loads(evidence)
    require(record['delta'] == parent['delta'] and record['bundle'] == parent['candidate'] and
            record['anchors'] == 74 and record['nv_hashes_verified'] == 5 and record['audio'] == 'claimed-idle' and
            not record['ims_registered'] and not record['bearers'], 'wrong predecessor')
    package = {key[9:]: files.pop(key) for key in list(files) if key.startswith('delta-v1/')}
    manifest = json.loads(package.pop('delta.json'))
    previous = manifest['predecessor']
    live = json.loads(package['evidence/live.json'])
    require(set(manifest['targets']) == {'plugin', 'bundle'}, 'not a plugin-only exchange')
    for name, target in manifest['targets'].items():
        data = package['candidate/' + name]
        package['rollback/' + name] = data
        live[target].update(sha256=sha(data), bytes=len(data))
    package['evidence/live.json'] = canonical(live)
    package['candidate/plugin'] = checked(WORK / 'mm-v1/libmm-plugin-pecm30.so', PLUGIN)
    bundle = json.loads(package['rollback/bundle'])
    plugin = manifest['targets']['plugin']
    require(bundle['installed_files'][plugin] == parent['plugin'] == sha(package['rollback/plugin']), 'plugin drift')
    bundle['installed_files'][plugin] = PLUGIN
    package['candidate/bundle'] = canonical(bundle)
    manifest.update(source_boot=record['boot'], source=record['bundle'], predecessor=record['delta'],
                    candidate=sha(package['candidate/bundle']), files={name: sha(data) for name, data in package.items()})
    package['delta.json'] = canonical(manifest)
    delta = sha(package['delta.json'])
    files.update({'delta-v1/' + name: data for name, data in package.items()})
    swap = 'pecm30-ims-rsra-files.py'
    installer = 'pecm30-ims-park-isolated.py'
    reader = 'pecm30-ims-speech-check.py'
    client = 'pecm30-ims-admission.py'
    old = files.copy()
    files['source-private.json'] = evidence
    files[swap] = transaction(files[swap].decode(), record, previous, delta).encode()
    text = files[installer].decode()
    for name in (swap, 'source-private.json'):
        text = once(text, sha(old[name]), sha(files[name]))
    text = once(text, json.loads(old['source-private.json'])['boot'], record['boot'])
    files[installer] = once(text, previous, record['delta']).encode()
    original = checked(ROOT / 'artifacts/pecm30-ims-recheck-20261214/previous' / client, CLIENT).decode()
    template_files, template = PARENT['PARENT']['inputs']()
    require(template['delta'] == previous, 'wrong client template')
    for name in (reader, 'pecm30-ims-masked-exit.py', client):
        dependency = installer if name == reader else reader
        source = previous if name == client else record['delta']
        text = original if name == client else files[name].decode()
        text = once(text, source, delta)
        text = once(text, 'speech-' + source[:8], 'speech-' + delta[:8])
        before = sha((template_files if name == client else old)[dependency])
        text = once(text, before, sha(files[dependency]))
        if name == 'pecm30-ims-masked-exit.py':
            text = once(text, record['bundle'], manifest['candidate'])
        files[name] = text.encode()
    for name, data in files.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    return files, dict(delta=delta, candidate=manifest['candidate'], plugin=PLUGIN, inventory=inventory(files))


if __name__ == '__main__':
    PARENT['publish'](WORK, inputs)
