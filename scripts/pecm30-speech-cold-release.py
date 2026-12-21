#!/usr/bin/env python3
"""Package a passive IMS release and bind both one-shot handoffs to the same authorized file transaction."""

import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import uuid


sys.dont_write_bytecode = True
SOURCE = Path(__file__).absolute().parent
NAME = 'pecm30-speech-cold-release.py'
PAYLOAD = 'ca8280aa47eb15724dc822557425f29ab5bd5e91db8429932ebc86e7191bbf02'
CANDIDATE = 'c2eb2baba865d53deb28c7fbe0e810d4eae47575a9fd185581bbc4955fb34c3a'
PINS = {
    'pecm30-speech-cold-files.py': '2aa142bd74e83329fe40a73eeefc653f0503a62231b9059cc6abc485d5d4ef34',
    'pecm30-speech-cold-guard.py': 'c0dcf1a2903925e2d853397746bff6f2ed85fa1ac03cc5f5cc99430e16bd6d99',
    'pecm30-ims-apn-maintenance.py': '2a078faeb4bf187d1a7ab4acc8068a2cc47a93e2ad1db5b6af5974400967c941',
    'build-pecm30-speech-cold-payload.py': 'bdb5c9864f0908c3b17e2549a043241b193db628b1a950c48333b6d062b6380e',
}
STATE = Path('/var/lib/pecm30-ims-speech-maintenance-20261212')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(name):
    path = SOURCE / name
    for component in (path, *path.parents):
        metadata = component.lstat()
        require(metadata.st_uid in (0, os.geteuid()) and not metadata.st_mode & 0o022 and
                (stat.S_ISDIR(metadata.st_mode) if component != path else
                 stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1), 'unsafe release dependency')
    content = path.read_bytes()
    require(hashlib.sha256(content).hexdigest() == PINS[name], 'changed release dependency: ' + name)
    spec = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


FILES = pinned('pecm30-speech-cold-files.py')
BUILD = FILES.BUILD
GUARD = pinned('pecm30-speech-cold-guard.py')
MAINT = pinned('pecm30-ims-apn-maintenance.py')
PINS.update({'pecm30-ims-maintenance-reboot.py': MAINT.CONTROLLER,
             'pecm30-ims-mdota-maintenance.py': MAINT.STOP_CONTROL})
SCOPE = dict(MAINT.SCOPE, speech_enabled=False, speech_port=0, NV_floor_retained=True,
             protect_original_blocks_readonly=True, normal_data_registration_test=False,
             physical_handoffs=['source-to-masked', 'installed-to-normal'])


def release_manifest():
    return {'schema': 'pecm30-ims-speech-window-v2', 'serial': GUARD.SERIAL, 'kernel_version': GUARD.VERSION,
            'source_boot': GUARD.SOURCE_BOOT, 'handoff': MAINT.HANDOFF, 'APN_prerequisite': MAINT.PACKAGE,
            'payload': PAYLOAD, 'candidate_bundle': CANDIDATE, 'scope': SCOPE, 'physical_controller_included': True,
            'images': {'masked': 'ceb8b44875a320f2e2a205a00a0cb67896391eee336714444e362fc1656d6205',
                       'normal': '202aeb2ecf898ff9b2068107a23584b2b050649ccce4b563738c5ebac6d6a4de'},
            'scripts': {**PINS, NAME: BUILD.digest(BUILD.read(SOURCE / NAME))}}


def template(identity):
    return {'schema': 'pecm30-ims-speech-window-authorization-v2', 'approved': False,
            'release': identity, 'serial': GUARD.SERIAL, 'source_boot': GUARD.SOURCE_BOOT,
            'payload': PAYLOAD, 'candidate_bundle': CANDIDATE, 'images': release_manifest()['images'], 'scope': SCOPE}


def verify(directory, identity):
    directory = BUILD.protected(Path(directory).absolute())
    require(stat.S_IMODE(directory.stat().st_mode) == 0o700 and identity and
            BUILD.read(directory / 'release.json', identity) == BUILD.canonical(release_manifest()),
            'private release and exact external release digest required')
    require({entry.name for entry in directory.iterdir()} == set(PINS) | {NAME, 'payload', 'release.json', 'authorization-template.json'},
            'unknown or missing isolated release member')
    for name, expected in release_manifest()['scripts'].items():
        BUILD.read(directory / name, expected)
    require(BUILD.read(directory / 'authorization-template.json') == BUILD.canonical(template(identity)),
            'the packaged authorization template must remain unapproved')
    for entry in directory.iterdir():
        require(stat.S_IMODE(entry.lstat().st_mode) == (0o700 if entry.name == 'payload' else 0o600),
                'isolated release member permissions changed')
    payload = directory / 'payload'
    BUILD.verify(payload, PAYLOAD)
    BUILD.read(payload / 'candidate/bundle/bundle.json', CANDIDATE)
    for kind, digest in release_manifest()['images'].items():
        BUILD.read(payload / 'boot' / (kind + '.img'), digest)
    package = payload / 'prerequisite/apn'
    specification = BUILD.read_json(BUILD.read(package / 'cold-package.json', MAINT.PACKAGE))
    name = 'pecm30-ims-cold-release.py'
    apn = MAINT.load('speech_apn_floor', package / name, specification['files'][name])
    apn.verify_package(package, MAINT.PACKAGE)
    BUILD.read(package / 'handoff.json', MAINT.HANDOFF)
    return apn


def pack(payload, destination):
    payload = BUILD.protected(Path(payload).absolute())
    destination = BUILD.protected(Path(destination).absolute(), missing=True)
    BUILD.verify(payload, PAYLOAD)
    require(payload not in destination.parents, 'packaging inside the input payload is forbidden')
    destination.mkdir(mode=0o700)
    shutil.copytree(payload, destination / 'payload')
    manifest = release_manifest()
    for name, expected in manifest['scripts'].items():
        BUILD.write(destination / name, BUILD.read(SOURCE / name, expected))
    identity = BUILD.digest(BUILD.canonical(manifest))
    BUILD.write(destination / 'release.json', BUILD.canonical(manifest))
    BUILD.write(destination / 'authorization-template.json', BUILD.canonical(template(identity)))
    verify(destination, identity)
    return identity


def approval(path, expected, identity):
    require(path and expected and identity, 'explicit new authorization and digests are mandatory')
    MAINT.protected(path, private=True)
    wanted = dict(template(identity), approved=True)
    require(MAINT.same_json(BUILD.read_json(BUILD.read(path, expected)), wanted),
            'this exact release, source boot and two-stage scope must be separately approved')


class ProtectedInstall(FILES.ColdSpeechTransaction):
    def __init__(self, apn, identity, boot, guard, *, root=Path('/'), checkpoint=None):
        transaction = str(uuid.uuid5(uuid.NAMESPACE_URL, 'pecm30-ims-speech:' + identity))
        super().__init__(apn.SOURCE.parents[1], PAYLOAD, transaction, boot, root=root, guard=guard, checkpoint=checkpoint)
        self.apn = apn
        self.release_id = identity
        self.floor_id = str(uuid.uuid5(uuid.NAMESPACE_URL, 'pecm30-nv-floor:' + MAINT.PACKAGE + ':' + transaction))
        self.floor_head = {'transaction': self.floor_id, 'package': MAINT.PACKAGE}
        self.floor_runtime = {'boot': boot, 'source_boot': GUARD.SOURCE_BOOT, 'release': identity,
                              'payload': PAYLOAD, 'transaction': transaction}

    def prior_head(self):
        current = BUILD.read_json(BUILD.read(self.parent / 'active.json'))
        if current != self.floor_head:
            require(set(current) == {'transaction', 'package'} and current['package'] == self.apn.OLD_PACKAGE and
                    str(uuid.UUID(current['transaction'])) == current['transaction'], 'foreign cold release owns the deployment head')
            journal = BUILD.read_json(BUILD.read(self.parent / current['transaction'] / 'journal.json'))
            require(journal['package'] == current['package'] and journal['phase'] == 'installed-inactive',
                    'prior v24 deployment did not finish')
        return current

    def ensure_floor(self, rollback):
        self.boundary()
        self.quiet_directories()
        active = self.prior_head()
        state = self.parent / self.floor_id
        if os.path.lexists(self.head):
            require(active == self.floor_head and self.state.exists(), 'unexpected existing speech owner')
        if not os.path.lexists(state):
            require(not rollback and active != self.floor_head and not os.path.lexists(self.state) and
                    not os.path.lexists(self.state.with_name(self.transaction + '.prepare')), 'missing original floor state')
            require(shutil.disk_usage(self.parent).free >= 256 * 1024 * 1024, 'insufficient protected rollback space')
            original = BUILD.read_json(BUILD.read(self.base / 'bundle.json', self.apn.BASELINE))
            FILES.tree(self.base, original['files'])
        floor = self.apn.NvFloorTransaction(self.apn.SOURCE / 'nv-floor', MAINT.PACKAGE, state, root=self.root,
                                            checkpoint=lambda phase: self.checkpoint('floor:' + phase))
        if not os.path.lexists(state):
            floor.prepare({**self.floor_runtime, 'predecessor': active})
            self.checkpoint('floor:prepared')
        metadata = FILES.capture(state, False)
        require(metadata['directory'] and metadata['mode'] == 0o700 and metadata['gid'] == 0, 'unsafe floor state')
        with floor.lock():
            journal = floor.journal()
            runtime = journal['runtime']
            previous = runtime['predecessor']
            require(runtime == {**self.floor_runtime, 'predecessor': previous} and previous['package'] == self.apn.OLD_PACKAGE and
                    journal['phase'] in ('prepared', 'applying', 'applied', 'installed-inactive'),
                    'inconsistent or foreign NV floor transaction')
            if active != self.floor_head:
                require(not rollback and previous == active and journal['phase'] == 'prepared', 'unowned floor cannot be resumed')
                floor.known()
                self.boundary()
                self.apn.CORE.save(self.parent / 'active.json', self.floor_head)
                self.checkpoint('floor:head')
            if journal['phase'] != 'installed-inactive':
                require(not rollback and not os.path.lexists(self.state), 'incomplete floor cannot be reverted or skipped')
                self.boundary()
                floor.apply()
                self.boundary()
                floor.record(phase='installed-inactive', last_diagnostic_boot=self.boot)
                self.checkpoint('floor:protected')
            require(floor.journal()['last_diagnostic_boot'] == self.boot and self.prior_head() == self.floor_head,
                    'protected floor was not completed in this isolated boot')
            if not os.path.lexists(self.state):
                floor.verify(True)
            self.boundary()

    @contextmanager
    def locked(self):
        with super().locked():
            self.ensure_floor(self.reversing)
            yield
            self.boundary()
            require(self.prior_head() == self.floor_head, 'protected floor ownership changed')

    def run(self, rollback=False):
        self.reversing = rollback
        return super().run(rollback=rollback)

    def attest_installed(self):
        require(self.lock_descriptor is not None, 'installed attestation requires the global deployment lock')
        self.boundary()
        require(self.prior_head() == self.floor_head, 'wrong protection floor owner')
        floor = self.apn.NvFloorTransaction(self.apn.SOURCE / 'nv-floor', MAINT.PACKAGE,
                                            self.parent / self.floor_id, root=self.root)
        journal = floor.journal()
        runtime = journal['runtime']
        previous = runtime['predecessor']
        require(journal['phase'] == 'installed-inactive' and journal['last_diagnostic_boot'] == self.boot and
                runtime == {**self.floor_runtime, 'predecessor': previous} and previous['package'] == self.apn.OLD_PACKAGE,
                'the NV protection floor is incomplete or foreign')
        self.load_plan()
        require(self.plan['prepared_boot'] == self.boot and self.marker('head') and self.marker('applied') and
                not self.marker('rollback') and not self.marker('restored'), 'not the installed speech transaction')
        self.bundle_cache.clear()
        require(all(self.positions().values()), 'incomplete installed speech inventory')
        BUILD.read(self.base / 'bundle.json', CANDIDATE)
        BUILD.read(self.state / 'bundle/bundle.json', BUILD.digest(BUILD.read(
            self.payload / 'prerequisite/apn/nv-floor/bundle/bundle.json')))
        self.boundary()

    @contextmanager
    def installed(self):
        require(os.path.lexists(self.parent / 'deployment.lock'), 'missing deployment lock')
        with super().locked():
            self.attest_installed()
            yield


def establish_readonly(apn, guard):
    require(not guard.failed and not guard.closed and not guard.descriptors, 'only a new isolated guard can set initial block protection')
    media, _ = guard.scope()
    require(media.get('ALSA_open_fds') is False and media.get('media_processes') is False, 'media not quiescent')
    protected = apn.protect_original_nv(guard.boot)
    checked = guard()['original_nv']
    require(set(protected) == set(checked) == set(GUARD.NV), 'incomplete original NV protections')
    for name, record in checked.items():
        device = record['rdev']
        require(protected[name]['major_minor'] == f'{os.major(device)}:{os.minor(device)}' and
                protected[name]['size'] == record['size'] and protected[name]['block_readonly'] is True,
                'original NV device changed during initial protection')


def authorized(identity, authorization, authorization_hash):
    require(os.geteuid() == 0 and not any(name.startswith(MAINT.ROUTING_PREFIXES) for name in os.environ),
            'maintenance requires root and clean local service routing')
    apn = verify(SOURCE, identity)
    approval(authorization, authorization_hash, identity)
    reference = apn.read_handoff(apn.SOURCE / 'handoff.json')
    require(reference['boot'] == GUARD.SOURCE_BOOT and reference['kernel'] == GUARD.KERNEL,
            'incompatible handoff reference')
    return apn, reference


def operate(identity, boot, authorization, authorization_hash, rollback=False):
    apn, reference = authorized(identity, authorization, authorization_hash)
    directory = BUILD.protected(STATE / identity)
    require(stat.S_IMODE(directory.stat().st_mode) == 0o700, 'private physical evidence required')
    with MAINT.window_lock(directory), GUARD.InactiveSpeechGuard(boot) as guard:
        def authority():
            approval(authorization, authorization_hash, identity)
            MAINT.source_proof(directory, identity, reference, authorization_hash)
            require(not os.path.lexists(directory / 'isolated-attempt.json'), 'second handoff already claimed')

        authority()
        record = directory / 'files-boot.json'
        expected = {'release': identity, 'authorization': authorization_hash, 'boot': boot}
        if os.path.lexists(record):
            require(BUILD.read_json(BUILD.read(record)) == expected, 'a different isolated boot owns the release')
        else:
            require(not rollback, 'no prior file installation for rollback')
            guard.scope()
            MAINT.durable(record, expected)
            establish_readonly(apn, guard)
        guard()
        nv = MAINT.NvPolicy(reference)

        def boundary():
            authority()
            nv.check()
            return guard()

        return ProtectedInstall(apn, identity, boot, boundary).run(rollback=rollback)


def handoff(identity, boot, bundle, authorization, authorization_hash, *, isolated, execute=False):
    apn, reference = authorized(identity, authorization, authorization_hash)
    require(bundle == (CANDIDATE if isolated else reference['bundle']) and (boot == reference['boot']) != isolated,
            'incorrect boot or bundle for this handoff')
    MAINT.identity(boot, reference['kernel'])
    phase = 'isolated' if isolated else 'source'
    directory = BUILD.protected(STATE / identity, missing=not isolated)
    attempt = directory / (phase + '-attempt.json')

    def authority():
        approval(authorization, authorization_hash, identity)
        require(not os.path.lexists(attempt), 'handoff already attempted; no replay')
        if isolated:
            MAINT.source_proof(directory, identity, reference, authorization_hash)
            expected = {'release': identity, 'authorization': authorization_hash, 'boot': boot}
            require(MAINT.same_json(BUILD.read_json(BUILD.read(directory / 'files-boot.json')), expected),
                    'the installed files belong to another maintenance boot')
        else:
            require(not any(os.path.lexists(directory / name) for name in ('physical', 'source-nv-before.json',
                    'files-boot.json', 'isolated-attempt.json')), 'existing physical maintenance evidence')
            MAINT.source_gate(reference)

    with ExitStack() as stack:
        if isolated:
            require(os.path.lexists(directory / 'window.lock'), 'missing original window lock')
        if execute or isolated:
            stack.enter_context(MAINT.window_lock(directory))
            require(stat.S_IMODE(directory.stat().st_mode) == 0o700, 'private physical evidence required')
        authority()
        if isolated:
            guard = stack.enter_context(GUARD.InactiveSpeechGuard(boot))
            guard()
        nv = MAINT.NvPolicy(reference)
        if isolated:
            install = ProtectedInstall(apn, identity, boot, guard)
            stack.enter_context(install.installed())
        module = MAINT.controller(SOURCE, reference, bundle, nv)
        module.REFERENCE = apn.SOURCE / 'handoff.json'
        module.BASE = directory / 'physical'
        result = module.run(boot, bundle, execute=False, isolated=isolated)
        require(MAINT.same_json(result, {'preflight': 'passed', 'isolated': isolated, 'reset_sent': False}),
                'physical preflight did not pass for this phase')
        if isolated:
            install.attest_installed()
        authority()
        nv.check()
        if not execute:
            return result
        MAINT.durable(attempt, {'phase': phase, 'boot': boot, 'window': identity, 'package': MAINT.PACKAGE,
                                'authorization': authorization_hash, 'automatic_retry': False})
        MAINT.durable(directory / (phase + '-nv-before.json'), {'original_nv': nv.baseline, 'full_hashes_checked': True})
        return module.run(boot, bundle, execute=True, isolated=isolated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--pack', type=Path)
    action.add_argument('--verify', type=Path)
    action.add_argument('--install', action='store_true')
    action.add_argument('--rollback', action='store_true')
    action.add_argument('--preflight-handoff', choices=('source', 'isolated'))
    action.add_argument('--execute-handoff', choices=('source', 'isolated'))
    parser.add_argument('--expect-bundle-sha256')
    parser.add_argument('--payload', type=Path)
    parser.add_argument('--expect-release-sha256')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--authorization', type=Path)
    parser.add_argument('--expect-authorization-sha256')
    args = parser.parse_args()
    identity = args.expect_release_sha256
    if args.pack:
        if not args.payload:
            parser.error('--payload required')
        identity = pack(args.payload, args.pack)
    elif args.verify:
        verify(args.verify, identity)
    elif args.preflight_handoff or args.execute_handoff:
        if not all((identity, args.expect_boot_id, args.expect_bundle_sha256, args.authorization, args.expect_authorization_sha256)):
            parser.error('explicit release, phase boot, bundle and fresh authorization with digest required')
        return handoff(identity, args.expect_boot_id, args.expect_bundle_sha256, args.authorization,
                       args.expect_authorization_sha256, isolated=(args.preflight_handoff or args.execute_handoff) == 'isolated',
                       execute=bool(args.execute_handoff))
    elif args.install or args.rollback:
        if not all((identity, args.expect_boot_id, args.authorization, args.expect_authorization_sha256)):
            parser.error('explicit release, isolated boot, new authorization and both digests required')
        return operate(identity, args.expect_boot_id, args.authorization, args.expect_authorization_sha256, args.rollback)
    else:
        return {'hardware_access': False, 'install': False, 'reset': False, 'approved': False}
    return {'release': identity, 'payload': PAYLOAD, 'verified': True, 'approved': False, 'reset': False,
            'physical_controller_included': True, 'hardware_access': False}


if __name__ == '__main__':
    os.umask(0o077)
    print(json.dumps(main(), sort_keys=True))
