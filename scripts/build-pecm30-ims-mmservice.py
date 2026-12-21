#!/usr/bin/env python3
"""Prepare the three-file cold alternative to the uninstalled VoPS delta."""

import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-mmservice-20261214'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-vops-order.py'))
sha, checked, canonical, inventory, require, once = (BASE[key] for key in
    ('sha', 'checked', 'canonical', 'inventory', 'require', 'once'))
DAEMON = '/var/lib/pecm30-mm-incall-bab35d4c/ModemManager'
DAEMON_HASH = 'bab35d4c173cbb5502e74ad2130eae14ce43fa010b08527abc41aa0d5c53f583'
LIBRARY = '/usr/lib/libmm-glib.so.0.11.0'
LIBRARY_HASH = '2cc3d5cee93457932dc2ebf44f35eb52c97d547332902842100d753ae2f63579'
EXECUTABLE = '/usr/bin/ModemManager'
ORDER = ('plugin', 'service', 'bundle')


def policy(service, plugin):
    pins = {EXECUTABLE: DAEMON_HASH, plugin: BASE['PLUGIN'], LIBRARY: LIBRARY_HASH}
    preflight = ("import hashlib,pathlib,sys; "
                 f"sys.exit(not (pathlib.Path('{EXECUTABLE}').samefile('{DAEMON}') and "
                 f"pathlib.Path('/usr/lib/libmm-glib.so.0').samefile('{LIBRARY}') and "
                 f"all(hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()==digest for path,digest in {pins!r}.items())))")
    compile(preflight, 'service preflight', 'exec')
    require(service.endswith(b'\n') and b'BindReadOnlyPaths' not in service and b'ExecStartPre=' not in service,
            'unexpected service policy')
    return service + (f'BindReadOnlyPaths={DAEMON}:{EXECUTABLE}\n'
                      f'ExecStartPre=/usr/bin/python3 -IB -c "{preflight}"\n').encode()


def revise(text, original, delta):
    text = once(text, original, delta)
    text = once(text, "PARK_ORDER = ('plugin', 'bundle')", 'PARK_ORDER = ' + repr(ORDER))
    text = once(text, "self.head = self.parent / 'vops-order-active.json'",
                "self.head = self.parent / 'mmservice-active.json'")
    text = once(text, '        self.lock_descriptor = None',
                f"        self.alternates.append(self.parent / 'rsra-{original}')\n        self.lock_descriptor = None")
    text = once(text, "set(plan['seeds']) == set(self.targets), 'match plan changed'",
                "set(plan['seeds']) == set(self.manifest['match_targets']), 'match plan changed'")
    return once(text, "for name, target in self.targets.items():\n            require(FILES.capture(parent / name",
                "for name, target in self.manifest['match_targets'].items():\n            require(FILES.capture(parent / name")


def inputs():
    files, previous = BASE['inputs']()
    require(previous['inventory'] == 'ea25fbc4decf370e83d20d6a0ce5dfa5b4ed7593c6c06bb79712e5f448e9b974', 'wrong base')
    checked(ROOT / 'out/pecm30-ims-incall-20261214/ModemManager', DAEMON_HASH)
    checked(ROOT / 'out/pecm30-rootfs/staging' / LIBRARY[1:], LIBRARY_HASH)
    package = {key[9:]: files.pop(key) for key in list(files) if key.startswith('delta-v1/')}
    manifest = json.loads(package.pop('delta.json'))
    live = json.loads(package['evidence/live.json'])
    service = manifest['speech_targets']['service']
    old_service = checked(ROOT / 'out/pecm30-ims-alive-20261213/stage-v1/delta-v1/candidate/service', live[service]['sha256'])
    require(manifest['source_boot'] == 'e5b4894a-7f73-42cc-a5ad-db04bcf43f47' and
            live[service]['mode'] == '0o644' and set(manifest['targets']) == {'plugin', 'bundle'}, 'wrong parent')
    package['rollback/service'] = old_service
    package['candidate/service'] = policy(old_service, manifest['targets']['plugin'])
    bundle = json.loads(package['candidate/bundle'])
    require(bundle['installed_files'][service] == sha(old_service), 'different original service')
    bundle['installed_files'][service] = sha(package['candidate/service'])
    package['candidate/bundle'] = canonical(bundle)
    manifest['match_targets'] = manifest['targets']
    manifest['targets'] = dict(manifest['targets'], service=service)
    manifest['service_inputs'].update({DAEMON: DAEMON_HASH, LIBRARY: LIBRARY_HASH})
    manifest.update(candidate=sha(package['candidate/bundle']), files={key: sha(value) for key, value in package.items()})
    package['delta.json'] = canonical(manifest)
    delta = sha(package['delta.json'])
    files.update({'delta-v1/' + name: data for name, data in package.items()})
    swap = 'pecm30-ims-rsra-files.py'
    installer = 'pecm30-ims-park-isolated.py'
    reader = 'pecm30-ims-speech-check.py'
    exit_tool = 'pecm30-ims-masked-exit.py'
    client = 'pecm30-ims-admission.py'
    prior = files.copy()
    files[swap] = revise(prior[swap].decode(), previous['delta'], delta).encode()
    files[installer] = once(prior[installer].decode(), sha(prior[swap]), sha(files[swap])).encode()
    for name in (reader, exit_tool, client):
        dependency = installer if name == reader else reader
        text = once(prior[name].decode(), sha(prior[dependency]), sha(files[dependency]))
        text = once(text, previous['delta'], delta)
        text = once(text, 'speech-' + previous['delta'][:8], 'speech-' + delta[:8])
        if name == reader:
            text = once(text, '    check_service(name, status)', f'''    check_service(name, status)
    if name == 'ModemManager':
        executable = current / 'exe'
        require(os.readlink(executable) == '{EXECUTABLE}' and executable.samefile('{DAEMON}') and
                not executable.samefile('{EXECUTABLE}') and digest(executable) == '{DAEMON_HASH}',
                'wrong MM private executable')''')
        if name == exit_tool:
            text = once(text, previous['candidate'], manifest['candidate'])
            require(text.count('(2, True)') == 2, 'missing position checks')
            text = text.replace('(2, True)', '(3, True)').replace('two published', 'three published')
        files[name] = text.encode()
    for name, content in files.items():
        if name.endswith('.py'):
            compile(content, name, 'exec')
    return files, dict(delta=delta, candidate=manifest['candidate'], plugin=BASE['PLUGIN'], daemon=DAEMON_HASH,
                       service=sha(package['candidate/service']), inventory=inventory(files))


if __name__ == '__main__':
    BASE['PARENT']['publish'](WORK, inputs)
