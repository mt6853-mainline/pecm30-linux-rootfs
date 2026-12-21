#!/usr/bin/env python3
"""Single-use #304 IMS handoffs. No automatic activation, third boot, flashing or fallback."""

import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys


BASE = Path(__file__).absolute().parent
STATE = Path('/var/lib/pecm30-ims-lhif-window-b460fa21')
PINS = {
    'pecm30-ims-lhif-source.py': '9f997964fdf9ef8b6cff7919821ee769340055394efc080fe88f581b502b44f1',
    'pecm30-ims-lhif-files.py': '3a25c317bfe6c8896efc4f33419d4e5608914b3a33d40ec79079a3362d8a87e5',
    'pecm30-ims-apn-maintenance.py': '2a078faeb4bf187d1a7ab4acc8068a2cc47a93e2ad1db5b6af5974400967c941',
    'pecm30-ims-maintenance-reboot.py': 'c22f250bbc6ef47784b581b40baccadd6a22eff91ed4e703ee7ce44905febb80',
    'pecm30-ims-mdota-maintenance.py': '7febf3f3ea1f75894f9715e089e6122f492c517a52d5caf9dafda9b38168b969',
    'pecm30-speech-cold-guard.py': 'c0dcf1a2903925e2d853397746bff6f2ed85fa1ac03cc5f5cc99430e16bd6d99',
    'pecm30-speech-cold-files.py': '2aa142bd74e83329fe40a73eeefc653f0503a62231b9059cc6abc485d5d4ef34',
    'build-pecm30-speech-cold-payload.py': 'bdb5c9864f0908c3b17e2549a043241b193db628b1a950c48333b6d062b6380e',
}
IMAGES = {'masked': 'ceb8b44875a320f2e2a205a00a0cb67896391eee336714444e362fc1656d6205',
          'normal': '202aeb2ecf898ff9b2068107a23584b2b050649ccce4b563738c5ebac6d6a4de'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(name):
    path = BASE / name
    for component in (path, *path.parents):
        info = component.lstat()
        require(info.st_uid in (0, os.geteuid()) and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode),
                'untrusted maintenance dependency')
    content = path.read_bytes()
    require(path.lstat().st_nlink == 1 and hashlib.sha256(content).hexdigest() == PINS[name], 'dependency changed')
    spec = importlib.util.spec_from_file_location('lhif_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


SOURCE = load('pecm30-ims-lhif-source.py')
MAINT = load('pecm30-ims-apn-maintenance.py')
FILES = load('pecm30-ims-lhif-files.py')
GUARD = load('pecm30-speech-cold-guard.py')
SCOPE = dict(MAINT.SCOPE, speech_port=0, speech_enabled=False, NV_floor_retained=True,
             private_driver_manual_only=True, AP_TX=False, physical_handoffs=['source-to-masked', 'installed-to-normal'])


def window(reference, manifest):
    return dict(schema='pecm30-lhif-window-v1', serial=SOURCE_SERIAL, delta=SOURCE.DELTA,
                source_boot=reference['boot'], source=SOURCE.REFERENCE, candidate=manifest['candidate'],
                images=IMAGES, scope=SCOPE, controller=MAINT.digest(Path(__file__)))


SOURCE_SERIAL = MAINT.SERIAL


def permit(expected, evidence, identity):
    require(identity and len(identity) == 64 and evidence, 'missing new physical maintenance scope')
    contents = json.loads(SOURCE.private(Path(evidence), identity), object_pairs_hook=MAINT.fields)
    require(MAINT.same_json(contents, dict(expected, approved=True)), 'wrong release, authority or boot budget')


def checked_source(reference, manifest):
    require(SOURCE_SERIAL == manifest['serial'] == reference['serial'] and reference['boot'] == manifest['source_boot'] and
            reference['bundle'] == manifest['source'] and FILES.DELTA == SOURCE.DELTA, 'incompatible source records')
    require(os.uname().version == SOURCE.KERNEL and not any(name.startswith(MAINT.ROUTING_PREFIXES) for name in os.environ),
            'unexpected kernel or service routing')


def protector(boot, guard, records):
    guard.scope()
    for name, record in records.items():
        if name.startswith('/var/lib/pecm30-radio-startup/assets/') and name.endswith('.py'):
            MAINT.protected(Path(name))
            require(MAINT.digest(Path(name)) == record['sha256'], 'NV guard dependency mismatch')
    stage = MAINT.RADIO / 'assets/pecm30-md-stage-start.py'
    tool = MAINT.load('isolated_nv_protector', stage, records[str(stage)]['sha256'])
    protected = tool.protect_nv_partitions(boot)
    verified = guard()['original_nv']
    require(set(verified) == set(protected) == set(GUARD.NV), 'NV guard incomplete')
    for name, record in verified.items():
        device = record['rdev']
        require(protected[name]['major_minor'] == f'{os.major(device)}:{os.minor(device)}' and
                protected[name]['size'] == record['size'] and protected[name]['block_readonly'] is True,
                'NV identity changed during protection')


def physical(reference, bundle, check):
    tool = load('pecm30-ims-maintenance-reboot.py')
    stop = load('pecm30-ims-mdota-maintenance.py')
    tool.BASE = STATE / 'physical'
    tool.REFERENCE = BASE / 'handoff.json'
    tool.REFERENCE_HASH = SOURCE.REFERENCE
    tool.prepare_normal_stop = stop.prepare_stop
    original = tool.load

    def guarded(name, path, expected):
        module = original(name, path, expected)
        if name == 'radio':
            verify = module.verify_bundle

            def verify_bundle(*args, **kwargs):
                result = verify(*args, **kwargs)
                require(MAINT.digest(MAINT.RADIO / 'bundle.json') == bundle, 'active bundle changed')
                check()
                return result

            module.verify_bundle = verify_bundle
        return module

    def normal_exit(device, archived, evidence):
        check()
        require(MAINT.same_json(reference, archived), 'handoff changed')
        stop.stop_control(device, archived, evidence)
        check()

    tool.load = guarded
    tool.graceful_stop = normal_exit
    return tool


def operate(action, boot, evidence=None, approval=None):
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode, 'isolated root process required')
    require(action in ('source-check', 'source', 'install', 'rollback', 'isolated-check', 'isolated'), 'invalid operation')
    reference = json.loads(SOURCE.private(BASE / 'handoff.json', SOURCE.REFERENCE))
    package = BASE / 'delta-v1'
    manifest = json.loads(SOURCE.private(package / 'delta.json', SOURCE.DELTA))
    checked_source(reference, manifest)
    MAINT.identity(boot, reference['kernel'])
    isolated = action not in ('source-check', 'source')
    require((boot == reference['boot']) != isolated, 'incorrect boot phase')
    expected = window(reference, manifest)
    window_hash = hashlib.sha256(FILES.BUILD.canonical(expected)).hexdigest()
    phase = 'isolated' if isolated else 'source'
    attempted = STATE / (phase + '-attempt.json')
    record = STATE / 'files-boot.json'
    installation = dict(window=window_hash, authorization=approval, boot=boot)
    bundle = manifest['candidate'] if isolated else reference['bundle']

    def authority():
        if action != 'source-check':
            permit(expected, evidence, approval)
        require(not os.path.lexists(attempted), 'handoff already attempted; no replay')
        if isolated:
            MAINT.source_proof(STATE, window_hash, reference, approval)
            if os.path.lexists(record):
                require(MAINT.same_json(MAINT.read_json(record), installation), 'installation belongs to another boot')
            else:
                require(action == 'install', 'no registered isolated installation')
        else:
            require(not any(os.path.lexists(STATE / name) for name in ('physical', 'source-nv-before.json',
                        'files-boot.json', 'isolated-attempt.json')), 'prior evidence prevents another maintenance attempt')

    authority()
    with ExitStack() as stack:
        if action != 'source-check':
            stack.enter_context(MAINT.window_lock(STATE))
            require(stat.S_IMODE(STATE.stat().st_mode) == 0o700, 'private maintenance state required')
            authority()
        if isolated:
            guard = stack.enter_context(GUARD.InactiveSpeechGuard(boot))
            guard.scope()
            if not os.path.lexists(record):
                MAINT.durable(record, installation)
            records = json.loads(SOURCE.private(package / 'evidence/live.json', manifest['files']['evidence/live.json']))
            protector(boot, guard, records)
        else:
            lock_check = stack.enter_context(SOURCE.quiet_apn(reference))
            SOURCE.owners(reference)
            SOURCE.inventory(package, reference)
        nv = MAINT.NvPolicy(reference)

        def check():
            nv.check()
            if not isolated:
                lock_check()
            else:
                require(not os.path.lexists('/run/pecm30-apn'), 'unexpected isolated APN owner')

        if isolated:
            def boundary():
                authority()
                check()
                return dict(guard(), lhif_delta=SOURCE.DELTA, verified_source_boot=reference['boot'],
                            nv_hashes_checked=True, isolated_install=True)

            files = FILES.LhifFiles(package, boot, boundary)
            if action in ('install', 'rollback'):
                result = files.run(rollback=action == 'rollback')
                MAINT.NvPolicy(reference).check()
                return {'bundle': result, 'reset_sent': False}
            stack.enter_context(files.locked())
            files.verify_tree()
            require(files.position() == (4, True), 'candidate publication not proved')
        tool = physical(reference, bundle, check)
        result = tool.run(boot, bundle, execute=False, isolated=isolated)
        require(MAINT.same_json(result, dict(preflight='passed', reset_sent=False, isolated=isolated)), 'preflight failed')
        if isolated:
            require(files.position() == (4, True), 'candidate changed before handoff')
        else:
            SOURCE.owners(reference)
        authority()
        check()
        if action.endswith('-check'):
            return dict(result, window=window_hash)
        MAINT.durable(attempted, dict(phase=phase, boot=boot, window=window_hash, package=MAINT.PACKAGE,
                                     authorization=approval, automatic_retry=False))
        MAINT.durable(STATE / (phase + '-nv-before.json'), dict(original_nv=nv.baseline, full_hashes_checked=True))
        return tool.run(boot, bundle, execute=True, isolated=isolated)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('source-check', 'source', 'install', 'rollback', 'isolated-check', 'isolated'))
    parser.add_argument('--boot', required=True)
    parser.add_argument('--approval-file')
    parser.add_argument('--approval-sha256')
    args = parser.parse_args()
    print(json.dumps(operate(args.action, args.boot, args.approval_file, args.approval_sha256), sort_keys=True))
