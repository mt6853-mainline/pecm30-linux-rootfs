#!/usr/bin/env python3
"""Build the first cold child of the installed #305 speech release."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-alive-20261213'
PARENT = ROOT / 'out/pecm30-ims-smsqueue-20261213/stage-v1'
SOURCE = ROOT / 'artifacts/pecm30-ims-alive-20261213/predecessor.json'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-speech-stage.py'))
sha, canonical, once, require, checked, inventory = (BASE[name] for name in
    ('sha', 'canonical', 'once', 'require', 'checked', 'inventory'))
PLUGIN = '1d0126d23580be39735954fa7d8abf900f46454b58ef8e0e63b57116c77fb4b9'
OLD = '1288451da32575ee07ceac9b945187fe869bef168ab8a97cebbad466a37a6184'
ORDER = ('plugin', 'service', 'bundle')


def transaction(text, delta, record):
    text = once(text, OLD, delta)
    text = once(text, '== PARENT.DELTA,', f'== {OLD!r},')
    text = once(text, "PARK_ORDER = ('loader', 'runtime', 'plugin', 'pins', 'speech', 'service', 'bundle')",
                f'PARK_ORDER = {ORDER!r}')
    text = once(text, "self.head = self.parent / 'rsra-active.json'", "self.head = self.parent / 'alive-active.json'")
    text = once(text, "    def boundary(self):", f'''        self.verify_parent()

    def verify_parent(self):
        parent = self.parent / 'rsra-{OLD}'
        head = self.parent / 'rsra-active.json'
        require(FILES.capture(head, False)['sha256'] == {record['head']!r} and
                FILES.capture(parent / 'plan.json', False)['sha256'] == {record['plan']!r} and
                not os.path.lexists(parent / 'receipt'), 'predecessor not published')
        plan = BUILD.read_json(BUILD.read(parent / 'plan.json'))
        require(plan['delta'] == {OLD!r} and set(plan['before']) == set(self.records), 'foreign parent plan')
        current = plan['before'].copy()
        for name, target in self.manifest['parent_targets'].items():
            require(FILES.capture(parent / name, False) == current[target], 'parent rollback changed')
            current[target] = plan['seeds'][name]
        require(all(current[name]['sha256'] == data['sha256'] for name, data in self.records.items()),
                'different installed generation')
        self.source_inventory = current

    def boundary(self):
        self.verify_parent()''')
    text = once(text, '        original = self.inventory()', '''        original = self.inventory()
        require(original == self.source_inventory, 'installed source replaced')''')
    text = once(text, "require(plan['boot'] == self.boot", "require(plan['before'] == self.source_inventory and plan['boot'] == self.boot")
    return text.replace('deployed LHIF v1', 'published speech')


def inputs():
    files = {str(path.relative_to(PARENT)): path.read_bytes() for path in PARENT.rglob('*') if path.is_file()}
    require(inventory(files) == '3bcef2bedb3ea906bf6e49a5ca4373f557dfaf236f3b94bf47b45a5a3ef21b1f', 'parent changed')
    source = checked(SOURCE, '94cf8b37b3f5daa4072e6c278797cd0e68e0007c0755e284df7dfb8bd0a7212f')
    record = json.loads(source)
    package = {key[9:]: files.pop(key) for key in list(files) if key.startswith('delta-v1/')}
    manifest = json.loads(package.pop('delta.json'))
    require(record['delta'] == OLD and manifest['candidate'] == record['bundle'], 'wrong parent')
    for name, digest in manifest['boot_images'].items():
        checked(BASE['BOOT'] / name, digest)
    live = json.loads(package['evidence/live.json'])
    targets = manifest['targets']
    for name, target in targets.items():
        previous = package.pop('candidate/' + name)
        package.pop('rollback/' + name)
        live[target].update(sha256=sha(previous), bytes=len(previous))
        if name in ORDER:
            package['rollback/' + name] = previous
    package['evidence/live.json'] = canonical(live)
    package['candidate/plugin'] = checked(WORK / 'mm-v1/libmm-plugin-pecm30.so', PLUGIN)
    package['candidate/service'] = once(package['rollback/service'].decode(), '[Service]\n',
                                       '[Service]\nUser=\nSendSIGKILL=no\n').encode()
    bundle = json.loads(package['rollback/bundle'])
    for name in ('plugin', 'service'):
        require(bundle['installed_files'][targets[name]] == sha(package['rollback/' + name]), 'old target mismatch')
        bundle['installed_files'][targets[name]] = sha(package['candidate/' + name])
    package['candidate/bundle'] = canonical(bundle)
    manifest.update(source=record['bundle'], source_boot=record['boot'], predecessor=OLD, parent_targets=targets,
                    targets={name: targets[name] for name in ORDER}, candidate=sha(package['candidate/bundle']),
                    files={name: sha(data) for name, data in package.items()})
    package['delta.json'] = canonical(manifest)
    delta = sha(package['delta.json'])
    files.update({'delta-v1/' + name: data for name, data in package.items()})
    files['source-private.json'] = source
    swap = 'pecm30-ims-rsra-files.py'
    install = 'pecm30-ims-park-isolated.py'
    check = 'pecm30-ims-speech-check.py'
    files[swap] = transaction(files[swap].decode(), delta, record).encode()
    text = files[install].decode()
    for name in (swap, 'source-private.json'):
        text = once(text, sha((PARENT / name).read_bytes()), sha(files[name]))
    text = once(text, '65074539-a982-47d8-8dd3-911ba68700f0', record['boot'])
    text = once(text, 'edc7240f8ddf2b4e6593a32b83b8631b9fb8ec5067b5a005a5b4873a49f8fda4',
                '53a1fb3be704ca240668933f8b3ddcf619eeca4ebc491851ca767620393a47d4')
    text = once(text, """record['handoff_allowed'] is False and set(record['intents']) == {'configuration', 'notification', 'EREG'} and
            record['anchors'] == 74 and record['mapping_generation'] == 2, 'missing old transaction evidence'""",
                f"record['anchors'] == 74 and record['delta'] == '{OLD}', 'wrong installed parent'")
    text = once(text, 'require(len(current) == 74', 'require(current == files.source_inventory and len(current) == 74')
    files[install] = text.replace('intact LHIF v1', 'published speech').encode()
    text = once(files[check].decode(), sha((PARENT / install).read_bytes()), sha(files[install]))
    text = once(text, "require(plan['boot'] == masked", "require(plan['before'] == files.source_inventory and plan['boot'] == masked")
    files[check] = text.encode()
    for name in (check, 'pecm30-ims-masked-exit.py', 'pecm30-ims-admission.py'):
        if name == 'pecm30-ims-admission.py':
            text = checked(ROOT / 'artifacts/pecm30-ims-finalcheck-20261213/previous' / name,
                           'b2a3438e7fa367ea07e4804966f54b6c8de00c6e4e27c86a5034c4356de51b30').decode()
        else:
            text = files[name].decode() if name == check else (ROOT / 'scripts' / name).read_text()
        text = once(once(text, OLD, delta), 'speech-1288451d', 'speech-' + delta[:8])
        if name != check:
            text = once(text, sha((PARENT / check).read_bytes()), sha(files[check]))
        if name == 'pecm30-ims-masked-exit.py':
            text = once(text, record['bundle'], manifest['candidate'])
            text = text.replace('(7, True)', '(3, True)').replace('seven published', 'three published')
        files[name] = text.encode()
    for name, data in files.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    return files, dict(delta=delta, candidate=manifest['candidate'], plugin=PLUGIN, inventory=inventory(files))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    arguments = parser.parse_args()
    stage, summary = inputs()
    output = WORK / 'stage-v1'
    if not arguments.verify_only:
        output.mkdir(mode=0o700)
        for name, data in stage.items():
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with target.open('xb') as stream:
                stream.write(data)
    require({str(path.relative_to(output)) for path in output.rglob('*') if path.is_file()} == set(stage), 'mixed stage')
    for name, data in stage.items():
        checked(output / name, sha(data))
    print(json.dumps(summary, sort_keys=True))
