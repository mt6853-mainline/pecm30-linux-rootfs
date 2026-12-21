#!/usr/bin/env python3
"""Build a cold plugin-only exchange over the verified PECM30 speech installation."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-match-20261213'
PARENT = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-alive.py'))
sha, checked, canonical, inventory, require, once = (PARENT[name] for name in
    ('sha', 'checked', 'canonical', 'inventory', 'require', 'once'))
PLUGIN = 'd42efbcd2717552301bfdc6c57578a0421fe67ed33bf0d3236f06b17efc61dbb'
CLIENT = '92416bcc703df740ec9226c6a778d535680b337e26f54b1714bacee2ce056b32'
PROOF = 'e3aacd8d9e2817c070f181e5af73484fc84332f031cce64c4c409ad640fca98e'
ORDER = ('plugin', 'bundle')


def transaction(text, record, delta):
    previous = record['delta']
    text = once(text, previous, delta)
    text = once(text, "self.manifest['predecessor'] == " + repr(PARENT['OLD']),
                "self.manifest['predecessor'] == " + repr(previous))
    text = once(text, 'PARK_ORDER = ' + repr(PARENT['ORDER']), 'PARK_ORDER = ' + repr(ORDER))
    text = once(text, "self.head = self.parent / 'alive-active.json'", "self.head = self.parent / 'match-active.json'")
    text = once(text, "self.target(self.targets['service'])", "self.target(self.manifest['parent_targets']['service'])")
    anchor = "        require(all(current[name]['sha256'] == data['sha256'] for name, data in self.records.items()),"
    return once(text, anchor, f'''        parent = self.parent / 'rsra-{previous}'
        head = self.parent / 'alive-active.json'
        require(FILES.capture(head, False)['sha256'] == {record['head']!r} and
                FILES.capture(parent / 'plan.json', False)['sha256'] == {record['plan']!r} and
                not os.path.lexists(parent / 'receipt'), 'speech predecessor not published')
        plan = BUILD.read_json(BUILD.read(parent / 'plan.json'))
        require(plan['delta'] == {previous!r} and plan['boot'] == {record['masked']!r} and
                plan['before'] == current and set(plan['seeds']) == set(self.manifest['speech_targets']),
                'speech publication does not continue the previous exchange')
        for name, target in self.manifest['speech_targets'].items():
            require(FILES.capture(parent / name, False) == current[target], 'speech rollback changed')
            current[target] = plan['seeds'][name]
''' + anchor)


def inputs():
    files, parent = PARENT['inputs']()
    require(parent['inventory'] == '1c12eb184cc4951df8ebfe5c0b6837a1ffb52b88c31346d0bcfa1c5923ccca9d', 'parent changed')
    evidence = checked(ROOT / 'artifacts/pecm30-ims-match-20261213/proof.json', PROOF)
    record = json.loads(evidence)
    require(record['bundle'] == parent['candidate'] and record['delta'] == parent['delta'] and
            record['nv_hashes_verified'] == 5 and record['audio'] == 'claimed-idle' and
            not record['ims_registered'] and record['bearers'] == 0, 'wrong installed baseline')
    package = {key[9:]: files.pop(key) for key in list(files) if key.startswith('delta-v1/')}
    manifest = json.loads(package.pop('delta.json'))
    previous = manifest['targets']
    inventory_before = json.loads(package['evidence/live.json'])
    for key, target in previous.items():
        data = package.pop('candidate/' + key)
        package.pop('rollback/' + key)
        inventory_before[target].update(sha256=sha(data), bytes=len(data))
        if key in ORDER:
            package['rollback/' + key] = data
    package['evidence/live.json'] = canonical(inventory_before)
    package['candidate/plugin'] = checked(WORK / 'mm-v1/libmm-plugin-pecm30.so', PLUGIN)
    bundle = json.loads(package['rollback/bundle'])
    require(bundle['installed_files'][previous['plugin']] == sha(package['rollback/plugin']), 'wrong source plugin')
    bundle['installed_files'][previous['plugin']] = PLUGIN
    package['candidate/bundle'] = canonical(bundle)
    manifest.update(source_boot=record['boot'], source=record['bundle'], predecessor=record['delta'],
                    speech_targets=previous, targets={name: previous[name] for name in ORDER},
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
    files[swap] = transaction(files[swap].decode(), record, delta).encode()
    text = files[installer].decode()
    for name in (swap, 'source-private.json'):
        text = once(text, sha(old[name]), sha(files[name]))
    text = once(text, json.loads(old['source-private.json'])['boot'], record['boot'])
    files[installer] = once(text, PARENT['OLD'], record['delta']).encode()
    files[client] = checked(ROOT / 'artifacts/pecm30-ims-vops-order-20261214/previous' / client, CLIENT)
    for name in (reader, 'pecm30-ims-masked-exit.py', client):
        text = once(files[name].decode(), record['delta'], delta)
        text = once(text, 'speech-' + record['delta'][:8], 'speech-' + delta[:8])
        dependency = installer if name == reader else reader
        text = once(text, sha(old[dependency]), sha(files[dependency]))
        if name == 'pecm30-ims-masked-exit.py':
            text = once(text, record['bundle'], manifest['candidate'])
            require(text.count('(3, True)') == 2, 'missing exchange guards')
            text = text.replace('(3, True)', '(2, True)').replace('three published', 'two published')
        files[name] = text.encode()
    for name, data in files.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    return files, dict(delta=delta, candidate=manifest['candidate'], plugin=PLUGIN, inventory=inventory(files))


def publish(work, build):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    files, summary = build()
    package = work / 'stage-v1'
    if not options.verify_only:
        package.mkdir(mode=0o700)
        for name, data in files.items():
            path = package / name
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with path.open('xb') as stream:
                stream.write(data)
    expected = {package / name for name in files}
    for path in package.rglob('*'):
        require(not path.is_symlink(), 'unexpected link')
        if path.is_dir():
            require(any(path in entry.parents for entry in expected) and path.stat().st_mode == 0o40700, 'extra directory')
            continue
        require(path in expected and path.stat().st_mode == 0o100600 and path.stat().st_nlink == 1, 'unexpected file')
        checked(path, sha(files[str(path.relative_to(package))]))
    require(all(path.is_file() for path in expected), 'incomplete package')
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    publish(WORK, inputs)
