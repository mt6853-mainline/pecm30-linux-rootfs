#!/usr/bin/env python3
"""Build a separately pinned, cold-only IMS voice installation and rollback pair."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-speech-stage-20261213'
PARENT = ROOT / 'out/pecm30-ims-withdraw-20261213/stage-v1'
SOURCE = ROOT / 'out/pecm30-speech-cold-20261212/release-v11/payload/candidate/install'
BOOT = ROOT / 'out/pecm30-ims-early-20261213'
PREVIOUS = 'a3b32c6cc0f88a5f5ac3e424c1e2264bcb72cab5ac4bba201a8799f8db0216d9'
INVENTORY = '46262dadabf98f6193cdb02cf886f8226cd26cc9c9fbc2b2b34cc8f899118b13'
OVERLAY = 'bfe389cdf00f7a3502c7d35097b0d20f5371631f7afa2710ddd6a7c5dacf789f'
RUNTIME = '/var/lib/pecm30-radio-startup/'
EXECUTABLES = {
    '/usr/bin/ModemManager': '271fd0f8bd4796e2f376a85725977e4d524d9ef4c44e9bca45f65ae9eac8d88a',
    '/usr/bin/setpriv': '395f9244208ba1ca9941dafcf8881673095f2c3e7e5b177e559bd76048fac500',
    '/usr/lib/systemd/system/ModemManager.service': '5dc77fc78a3e766f0f651943b7787ee091538ef4f0d963ff8b375fbb1fcd8305',
}
TARGETS = {'speech': '/etc/pecm30-speech.ini',
           'service': '/etc/systemd/system/ModemManager.service.d/40-pecm30-ims-stop.conf'}
IMAGES = {'boot/normal.img': '12ffc76b5fc480a9c0f8e818ac4cba7e7713a5e20a2df20f413351dd1e370128',
          'boot/masked.img': 'c68a6813914bd7cc2f35ee9768368e69e58e977d2899666f0396dea708c601a1',
          'kbuild/arch/arm64/boot/Image': 'db09547727426f3ce8b5c4555e92a55ba410cf9e5bf72314f5b71893c781cd73'}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return (json.dumps(data, indent=2, sort_keys=True) + '\n').encode()


def inventory(files):
    return sha(canonical({name: sha(data) for name, data in files.items()}))


def checked(path, digest):
    data = path.read_bytes()
    require(sha(data) == digest, 'unrecognized input: ' + path.name)
    return data


def once(data, before, after):
    require(data.count(before) == 1, 'lost stage anchor: ' + before[:44])
    return data.replace(before, after)


def transaction(data, delta):
    source = data.decode()
    source = once(source, 'import hashlib', 'import grp\nimport hashlib')
    source = once(source, PREVIOUS, delta)
    source = once(source, 'PARK_DELTA, EARLY_DELTA, ', f"PARK_DELTA, EARLY_DELTA, '{PREVIOUS}', ")
    source = once(source, "PARK_ORDER = ('loader', 'runtime', 'plugin', 'pins', 'bundle')",
                  "PARK_ORDER = ('loader', 'runtime', 'plugin', 'pins', 'speech', 'service', 'bundle')")
    source = once(source, '        revisions = (eif, prefix, park, early)', '''        require(early is True and not (eif or prefix or park), 'dedicated speech transaction required')
        revisions = (eif, prefix, park, early)''')
    source = once(source, '        self.targets = self.manifest[\'targets\']', '''        self.targets = self.manifest['targets']
        self.audio_gid = grp.getgrnam('audio').gr_gid
        require(self.audio_gid > 0 and self.manifest['speech_port'] == 1, 'invalid audio or speech policy')''')
    source = once(source, '        return proof\n', '''        self.speech_quiet()
        return proof

    def service_inputs(self):
        service = self.target(self.targets['service']).parent
        require({path.name for path in service.iterdir()} == {'20-radio-start.conf', '40-pecm30-ims-stop.conf'},
                'unexpected ModemManager service policy')
        for path, digest in self.manifest['service_inputs'].items():
            observed = FILES.capture(self.target(path), False, self.cache)
            expected = 0o644 if path.endswith('.service') else 0o755
            require(not observed['directory'] and observed['mode'] == expected and observed['gid'] == 0 and
                    observed['sha256'] == digest, 'changed MM service dependency: ' + path)

    def speech_quiet(self):
        self.service_inputs()
        for path in self.manifest['runtime_directories']:
            require(FILES.capture(self.target(path), False)['directory'], 'missing media ownership directory')
        FILES.ColdSpeechTransaction.quiet_directories(self)
        for path in ('/var/lib/pecm30-speech-media/owner.lock', '/run/pecm30-audio/route.lock'):
            require(FILES.capture(self.target(path), False)['bytes'] == 0, 'missing media lock')
''')
    source = once(source, '''            BUILD.write(work / key, self.payload('candidate/' + key))
            seeds[key] = FILES.capture(work / key, False)''', '''            mode = 0o644 if key == 'service' else 0o600
            seeds[key] = FILES.ColdSpeechTransaction.seed_file(self, work / key, self.payload('candidate/' + key), mode, 0)''')
    source = once(source, "old['mode'] == new['mode'] == 0o600", "old['mode'] == new['mode'] == (0o644 if key == 'service' else 0o600)")
    return source.encode()


def reader(delta, installer):
    source = checked(ROOT / 'scripts/pecm30-ims-normal-check.py',
                     'f10afb623885589fc37ef60b7ed61666fa66afe19b864ff63c2a75f060e5fb01').decode()
    source = once(source, 'withdraw cold exchange', 'speech-idle cold exchange')
    source = once(source, 'pecm30-ims-withdraw-a3b32c6c', 'pecm30-ims-speech-' + delta[:8])
    source = once(source, PREVIOUS, delta)
    source = once(source, '9fc1caeb0f64fc1cdd0990661028141457d328970df3def7ab5d909607b10fd4', installer)
    source = once(source, 'e6d4e5ee9b80e54b621023009b4bc816d1e05163efd906ea0f431784438c1ae3',
                  'dee31aa6af76c8f264da66692655addff6f5035df938f96e7a5ff4371a5c108e')
    source = once(source, "speech_port='N',", "speech_port='Y',\n                  ims_speech_state='claimed-idle',")
    source = once(source, '    files.verify_tree()', '    files.verify_tree()\n    files.service_inputs()')
    source = once(source, '        entry = record[key]', '''        require(key in record, 'missing IMS field: ' + key)
        entry = record[key]''')
    source = once(source, 'def process(name):', (ROOT / 'scripts/pecm30-ims-speech-normal.inc').read_text() +
                  '\n\ndef process(name):')
    source = once(source, '''    require(status['NoNewPrivs'].strip() == '1' and all(int(status[key], 16) == 0x201000 for key in
            ('CapEff', 'CapBnd', 'CapPrm')) and''', '''    check_service(name, status)
    require(''')
    source = once(source, "        'speech-audio': ('attempted', 'backend-attached'),\n", '')
    source = once(source, '    for group, keys in groups.items():',
                  "    check_idle_audio(field(status, 'speech-audio', 'a{sv}'), field)\n    for group, keys in groups.items():")
    source = once(source, '    return modules, manager, mux, unique, nm, rat, generations',
                  '    return modules, manager, mux, unique, nm, rat, generations, check_channel(helper, boot, modules, manager)')
    source = once(source, "'passive-before-transport-inspection'", "'speech-claimed-idle-before-transport-inspection'")
    source = once(source, "    require(snapshot(boot, masked, helper, plugin) == before,", "    published(STAGE, masked)\n    require(snapshot(boot, masked, helper, plugin) == before,")
    compile(source, 'pecm30-ims-speech-check.py', 'exec')
    return source.encode()


def inputs():
    for name, digest in IMAGES.items():
        checked(BOOT / name, digest)
    for name, digest in EXECUTABLES.items():
        checked(ROOT / 'out/pecm30-rootfs/staging' / name[1:], digest)
    stage = {path.relative_to(PARENT).as_posix(): path.read_bytes() for path in PARENT.rglob('*') if path.is_file()}
    require(inventory(stage) == INVENTORY, 'not the complete withdraw stage')
    script = ROOT / 'scripts/build-pecm30-ims-speech-overlay.py'
    checked(script, 'fe16ab1f2c762a3488f3adff0e900cf697594073e8973a25f43a0ed745718902')
    overlay = runpy.run_path(str(script))['inputs']()
    evidence = overlay.pop('overlay.json')
    require(sha(evidence) == OVERLAY, 'unverified speech overlay')
    files = {name[9:]: stage.pop(name) for name in list(stage) if name.startswith('delta-v1/')}
    old = files.pop('delta.json')
    require(sha(old) == PREVIOUS, 'wrong passive delta')
    manifest = json.loads(old)
    live = json.loads(files['evidence/live.json'])
    bundle = json.loads(files['candidate/bundle'])
    pins = json.loads(files['candidate/pins'])
    for name, path in TARGETS.items():
        original = checked(SOURCE / path[1:], live[path]['sha256'])
        require(bundle['installed_files'][path] == sha(original), 'unrecognized service or speech predecessor')
        files['rollback/' + name] = original
    require(files['rollback/speech'] == b'[speech]\nschema=1\nenabled=false\n' and
            files['rollback/service'].endswith(b'TimeoutStopSec=150s\n'), 'unexpected original policy')
    files['candidate/speech'] = overlay.pop('pecm30-speech.ini')
    capability = overlay.pop('60-pecm30-speech.conf').decode()
    require(capability.startswith('[Service]\n') and capability.count('[Service]') == 1, 'unexpected capability unit')
    files['candidate/service'] = files['rollback/service'] + capability.removeprefix('[Service]\n').encode()
    files['candidate/service'] += b'ExecStart=\nExecStart=/usr/bin/setpriv --inh-caps=-all -- /usr/bin/ModemManager\n'
    manifest['targets'].update(TARGETS)
    for name in ('loader', 'runtime', 'plugin'):
        files['candidate/' + name] = overlay.pop(name)
    for name in ('loader', 'runtime'):
        pins[Path(manifest['targets'][name]).name] = sha(files['candidate/' + name])
    files['candidate/pins'] = canonical(pins)
    for name in ('loader', 'runtime', 'pins'):
        relative = manifest['targets'][name].removeprefix(RUNTIME)
        require(relative in bundle['files'], 'missing radio pack entry')
        bundle['files'][relative] = sha(files['candidate/' + name])
    for name in ('plugin', 'service', 'speech'):
        bundle['installed_files'][manifest['targets'][name]] = sha(files['candidate/' + name])
    qualification = bundle['native_speech_qualification']
    qualification['kernel_image_sha256'] = IMAGES['kbuild/arch/arm64/boot/Image']
    qualification['policy'].update(speech_enabled=True, speech_port=1, claim_on_bind=True,
                                   capability_dropin_staged_only=False, speech_installer_included=True,
                                   profile='handset-wired-cold-idle', deployment_eligible=False)
    files['candidate/bundle'] = canonical(bundle)
    files['evidence/speech.json'] = evidence
    require(set(overlay) == {name for name in files if name.startswith('isolated/')}, 'incomplete isolated pair')
    files.update(overlay)
    manifest.update(schema='pecm30-ims-speech-idle-delta-v1', speech_port=1, withdraw_revision=PREVIOUS,
                    boot_images=IMAGES, service_inputs=EXECUTABLES, candidate=sha(files['candidate/bundle']),
                    runtime_directories={'/var/lib/pecm30-speech-owner': dict(group='root', mode='0700'),
                                         '/var/lib/pecm30-speech-media': dict(group='audio', mode='2750'),
                                         '/run/pecm30-audio': dict(group='audio', mode='0750')},
                    files={name: sha(data) for name, data in files.items()})
    files['delta.json'] = canonical(manifest)
    delta = sha(files['delta.json'])
    stage.update({'delta-v1/' + name: data for name, data in files.items()})
    adapter, installer = 'pecm30-ims-rsra-files.py', 'pecm30-ims-park-isolated.py'
    original = stage[adapter]
    stage[adapter] = transaction(original, delta)
    program = once(stage[installer].decode(), sha(original), sha(stage[adapter]))
    program = once(program, '    current = files.inventory()', '    files.speech_quiet()\n    current = files.inventory()')
    stage[installer] = program.encode()
    for name in (adapter, installer):
        compile(stage[name], name, 'exec')
    stage['pecm30-ims-speech-check.py'] = reader(delta, sha(stage[installer]))
    return stage, dict(delta=delta, bundle=manifest['candidate'], installer=sha(stage[installer]),
                       reader=sha(stage['pecm30-ims-speech-check.py']), inventory=inventory(stage),
                       files=len(stage), deployed=False)


def build(directory, verify):
    files, summary = inputs()
    if not verify:
        directory.mkdir(mode=0o700)
        for name, data in files.items():
            path = directory / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(data)
    directories = {directory, *((directory / name).parent for name in files)}
    require({directory, *directory.rglob('*')} == directories | {directory / name for name in files}, 'mixed stage')
    for path in directories:
        require(path.lstat().st_mode == stat.S_IFDIR | 0o700, 'unsafe stage directory')
    for name, data in files.items():
        path = directory / name
        info = path.lstat()
        require(info.st_mode == stat.S_IFREG | 0o600 and info.st_nlink == 1, 'unsafe stage file')
        checked(path, sha(data))
    return summary


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.verify_only), sort_keys=True))
