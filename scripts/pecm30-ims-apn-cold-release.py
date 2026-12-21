#!/usr/bin/env python3
"""Pinned APN pair and persistent NV-protection floor; no radio or reset operations."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import uuid


SOURCE = Path(__file__).resolve().parent
CORE_SHA256 = '07c3ff6ea77cb7a32454aa4601f0b5c1ff4192c213d005efdb262d79f76711bb'
BASELINE = '0b318f3291ea4b4f2c1dcb41a99cd71be3b952770e534522505268086b1e65d3'
OLD_PACKAGE = '766ffc3e39c20254398fad12a3d25b6c03f9ecacecf2aeca6b26247ef265dfe3'
NATIVE_MANIFEST = 'd08de9ac8aee836508cfa50be8b47466bf4cc61e3249a182ddddf5769b4eedae'
NEW_PLUGIN = 'bbca52b0e6adf111b6502879e66a0472483194791f9f382821380b38ee96ddbf'
NEW_WORKER = '38349168c3e202072d6b4a3a4ece9f65100234efc3a13b933ed5973b45cf4564'
OLD_PLUGIN = '7fe2a63b8b73da8db0c4bfc0092a7ebf752168b072bb59d78d42f2b527ce64a6'
OLD_WORKER = 'f5296e240e734a0cdad3439260da0b8cdb4e24497ae4a67909274f999c550edf'
MUX_SHA256 = '537b01077fe82e331868995f188079e51ce1692b8fa2754056522d0e89c64128'
STAGE_SHA256 = '83e3fd765645b718c33bc844db0ce5d53dd3f8d4b44d4adef66d3928a6d18fa0'
NV_PINS_SHA256 = '5b5b7f08337707b771bc0b02c7fc589c281256c81db70e4f5c4551a15977e569'
OLD_BOOT = 'f28fd3ef-a2e8-4bce-9f8d-015d362c09a0'
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
WORKER = '/usr/local/lib/pecm30-cellular-mm/pecm30-cellular-mm-worker.py'
MUX = '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'
NV = {
    'nvram': (67108864, 'd04952e0deb82214f01095c04ec78a33fbe9e7ba576c2155a45714e657fa1fc4'),
    'nvdata': (67108864, '0bbc1216ed4f7fafb409a214fbaf33a415e76808bfb68413ab3f487cdedb18b8'),
    'nvcfg': (33554432, 'b155721648cbd0b6025e792e2ad76932c9f7daf3c557b5aba1680b19b116f06e'),
    'protect1': (8388608, '76d7fd5191fe7d8c76ab89ad705c1369673e7c231d56217fb812873f0b1f2993'),
    'protect2': (8388608, '26869cff7acd3a7f7ab25e22add80fe396a0a2d74b9a25a1af9532569e632b33'),
}
PROTECTION = {'version': 1, 'partitions': sorted(NV), 'before_BROM': True,
              'per_boot_revalidation': True, 'original_NV_writes': False, 'COW_merge': False}
APN = {'version': 1, 'receipt_revision': 1, 'command_dlci': 1, 'profiles': ['ims', 'cmnet'],
       'full_table_clear': False, 'activation': 'explicit-only', 'live_validated': False}
NATIVE_POLICY = {
    'native_apn_data_worker_integrated': True, 'native_data_worker_legacy_full_table_clear': False,
    'native_apn_owner_full_table_clear': False, 'native_apn_worker_receipt_revision': 1,
    'native_apn_worker_binding_revalidated': True, 'native_apn_readonly_original_NV_required': True,
    'native_apn_command_dlci': 1, 'native_apn_profiles': ['ims', 'cmnet'],
    'native_apn_carrier': '46000', 'native_apn_live_validated': False,
    'ims_configuration_enabled_by_default': False, 'bearer_handshake_enabled_by_default': False,
    'ims_registration_validated': False, 'ims_registration_end_to_end_implemented': False,
    'voice_audio_implemented': False, 'hardware_access': False, 'live_deployment': False,
}


def load_core():
    path = SOURCE / 'pecm30-ims-release.py'
    for component in (path, *path.parents):
        metadata = component.lstat()
        if (metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or
                stat.S_ISLNK(metadata.st_mode)):
            raise ValueError('unprotected APN file primitives before import')
    if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_nlink != 1:
        raise ValueError('APN file primitives must be a unique regular file')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != CORE_SHA256:
        raise ValueError('pinned APN file primitives changed before import')
    specification = importlib.util.spec_from_file_location('apn_cold_files', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


CORE = load_core()
TARGETS = (CORE.PLUGIN, WORKER)
CONTROL_FILES = ('pecm30-ims-release.py', 'pecm30-ims-cold-release.py', 'install-pecm30-ims-cold.py')


def same_json(first, second):
    return json.dumps(first, sort_keys=True, separators=(',', ':')) == json.dumps(second, sort_keys=True, separators=(',', ':'))


def verify_handoff(value):
    fixed = {'schema': 'pecm30-ims-v24-apn-pair-handoff-v1', 'version': 1, 'serial': CORE.SERIAL,
             'boot': OLD_BOOT, 'kernel': KERNEL, 'bundle': BASELINE, 'plugin': OLD_PLUGIN,
             'worker': OLD_WORKER, 'mux': MUX_SHA256, 'ordinary_data': False, 'calls': [], 'bearers': [],
             'IMS_configuration': 'faulted-after-activation-with-unproved-cleanup', 'apn_intent_absent': True,
             'IMS_cached_control': {'configuration_accepted': False, 'engine_off_proved': False,
                                    'command_pending': False, 'durable_intent': True},
             'nv_original': {name: {'size': size, 'sha256': digest, 'readonly': True}
                             for name, (size, digest) in NV.items()}}
    extra = {'MM', 'MUX', 'module_inodes', 'generation', 'intents'}
    if (not isinstance(value, dict) or set(value) != set(fixed) | extra or
            any(not same_json(value.get(name), expected) for name, expected in fixed.items())):
        raise ValueError('unsupported v24 faulted handoff, NV protection or business state')
    providers = {'pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                 'pecm30_scp_logger', 'pecm30_scp_sensor_event'}
    inodes = value['module_inodes']
    if (not isinstance(inodes, dict) or set(inodes) != providers or
            any(type(number) is not int or not 0 < number < 2**64 for number in inodes.values()) or
            len(set(inodes.values())) != len(providers) or
            type(value['generation']) is not int or not 0 < value['generation'] < 2**64):
        raise ValueError('invalid archived provider identity')
    for name, pid in (('MM', 2799), ('MUX', 2773)):
        owner = value[name]
        if (not isinstance(owner, dict) or set(owner) != {'pid', 'starttime'} or
                type(owner['pid']) is not int or owner['pid'] != pid or
                type(owner['starttime']) is not int or not 1 < owner['starttime'] < 2**64):
            raise ValueError('invalid archived process identity')
    binding = f"{OLD_BOOT}:{CORE.SERIAL}:{inodes['pecm30_md_resource_owner']}:{inodes['pecm30_md_loader']}:{value['generation']}"
    intents = value['intents']
    if not isinstance(intents, dict) or set(intents) != {'configuration', 'notification', 'EREG'}:
        raise ValueError('all three old intents must remain archived')
    transactions = []
    for name, magic in (('configuration', 'PECM30-IMS-CONTROL2'), ('notification', 'PECM30-IMS-NOTIFY2')):
        raw = intents[name]
        if not isinstance(raw, str):
            raise ValueError('invalid raw IMS intent')
        lines = raw.splitlines()
        if (len(lines) != 8 or raw != '\n'.join(lines) + '\n' or
                lines[:6] != [magic, binding, str(value['MM']['pid']), str(value['MM']['starttime']), '0', '1'] or
                lines[7] != '0' or str(uuid.UUID(lines[6])) != lines[6]):
            raise ValueError('archived IMS ownership or uncertain/off boundary changed')
        transactions.append(lines[6])
    if transactions[0] != transactions[1]:
        raise ValueError('archived IMS transactions differ')
    if intents['EREG'] != '\n'.join(['PECM30-EREG1', binding, str(value['MM']['pid']),
                                    str(value['MM']['starttime']), '0', '5', '']):
        raise ValueError('archived EREG ownership changed')
    return value


def read_handoff(path):
    CORE.protected(path)
    if stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ValueError('handoff must be mode 0600')
    return verify_handoff(CORE.read_json(path))


def floor_manifest(old, pins_hash):
    result = json.loads(json.dumps(old))
    result['files'].update({'assets/pecm30-md-stage-start.py': STAGE_SHA256, 'assets/pins.json': pins_hash})
    result['nv_original_protection'] = PROTECTION
    return result


def verify_package(source, expected):
    CORE.protected(source / 'cold-package.json')
    if CORE.digest(source / 'cold-package.json') != expected:
        raise ValueError('explicit APN pair package hash mismatch')
    package = CORE.read_json(source / 'cold-package.json')
    fixed = {'version': 1, 'kind': 'pecm30-ims-shared-apn-cold-files', 'serial': CORE.SERIAL,
             'original_baseline': BASELINE, 'predecessor_package': OLD_PACKAGE,
             'native_manifest': NATIVE_MANIFEST, 'native_policy': NATIVE_POLICY,
             'protection': PROTECTION, 'apn': APN}
    if (set(package) != set(fixed) | {'baseline', 'candidate', 'installed', 'old_installed', 'files'} or
            any(not same_json(package[name], value) for name, value in fixed.items())):
        raise ValueError('unexpected paired release identity or safety policy')
    predecessor = source / 'predecessor-cold-package.json'
    old_path = source / 'nv-floor/accepted-bundle.json'
    if CORE.digest(predecessor) != OLD_PACKAGE or CORE.digest(old_path) != BASELINE:
        raise ValueError('pinned v24 predecessor changed')
    old_package = CORE.read_json(predecessor)
    old = CORE.read_json(old_path)
    if (old_package['kind'] != 'pecm30-ims-v24-cold-files' or old_package['candidate'] != BASELINE or
            old['installed_files'][CORE.PLUGIN] != OLD_PLUGIN or old['installed_files'][WORKER] != OLD_WORKER or
            old['installed_files'][MUX] != MUX_SHA256):
        raise ValueError('unsupported original v24 inventory')
    expected_files = {*CONTROL_FILES, 'accepted-bundle.json', 'predecessor-cold-package.json',
                      'predecessor-pins.json', 'native-source-manifest.json', 'handoff.json',
                      'nv-floor/accepted-bundle.json', 'nv-floor/handoff.json',
                      'nv-floor/bundle/bundle.json', 'bundle/bundle.json',
                      *('nv-floor/bundle/' + name for name in old['files']),
                      *('bundle/' + name for name in old['files']),
                      *('install/' + name.lstrip('/') for name in old['installed_files'])}
    if set(package['files']) != expected_files:
        raise ValueError('unexpected pair or NV-floor file inventory')
    CORE.verify_tree(source, package['files'])
    for path in source.rglob('*'):
        CORE.protected(path)
        if not path.is_dir() and (not path.is_file() or str(path.relative_to(source)) not in expected_files | {'cold-package.json', 'SHA256SUMS'}):
            raise ValueError('unlisted APN pair file')
    if CORE.digest(source / 'pecm30-ims-release.py') != CORE_SHA256:
        raise ValueError('paired transaction primitives changed')
    if CORE.digest(source / 'predecessor-pins.json') != old['files']['assets/pins.json']:
        raise ValueError('original startup pins changed')
    pins = CORE.read_json(source / 'predecessor-pins.json')
    pins['pecm30-md-stage-start.py'] = STAGE_SHA256
    floor = CORE.read_json(source / 'nv-floor/bundle/bundle.json')
    if (CORE.digest(source / 'nv-floor/bundle/assets/pins.json') != NV_PINS_SHA256 or
            not same_json(CORE.read_json(source / 'nv-floor/bundle/assets/pins.json'), pins) or
            not same_json(floor, floor_manifest(old, CORE.digest(source / 'nv-floor/bundle/assets/pins.json'))) or
            CORE.digest(source / 'nv-floor/bundle/bundle.json') != package['baseline'] or
            CORE.digest(source / 'accepted-bundle.json') != package['baseline']):
        raise ValueError('NV protection floor changed beyond the approved startup guard and pins')
    wanted_old = {CORE.PLUGIN: OLD_PLUGIN, WORKER: OLD_WORKER}
    wanted_new = {CORE.PLUGIN: NEW_PLUGIN, WORKER: NEW_WORKER}
    if not same_json(package['old_installed'], wanted_old) or not same_json(package['installed'], wanted_new):
        raise ValueError('plugin and worker must be replaced and restored as an exact pair')
    wanted = json.loads(json.dumps(floor))
    wanted['installed_files'].update(wanted_new)
    wanted['ims_shared_apn'] = APN
    candidate = CORE.read_json(source / 'bundle/bundle.json')
    if not same_json(candidate, wanted) or CORE.digest(source / 'bundle/bundle.json') != package['candidate']:
        raise ValueError('paired candidate changed unrelated assets or startup policy')
    for directory, bundle in ((source / 'nv-floor/bundle', floor), (source / 'bundle', candidate)):
        CORE.verify_tree(directory, bundle['files'])
    CORE.verify_tree(source / 'install', candidate['installed_files'])
    reference = read_handoff(source / 'handoff.json')
    if not same_json(read_handoff(source / 'nv-floor/handoff.json'), reference):
        raise ValueError('floor and APN pair handoffs differ')
    if CORE.digest(source / 'native-source-manifest.json') != NATIVE_MANIFEST:
        raise ValueError('pinned shared APN native manifest changed')
    native = CORE.read_json(source / 'native-source-manifest.json')
    if any(not same_json(native.get(name), value) for name, value in NATIVE_POLICY.items()):
        raise ValueError('native passive or APN coexistence policy changed')
    for target, filename in ((WORKER, 'pecm30-cellular-mm-worker.py'), (MUX, 'pecm30-gsm-mux.py'),
                             (CORE.RULE, '78-mm-pecm30-native.rules'), (CORE.HELPER, 'pecm30-ims-shutdown.py'),
                             (CORE.DROPIN, 'ModemManager-pecm30-ims-stop.conf')):
        if candidate['installed_files'][target] != native['candidate_source'][filename]:
            raise ValueError('installed native asset does not match the approved source')
    return package


class ColdFileTransaction(CORE.FileTransaction):
    targets = TARGETS
    package_verifier = staticmethod(verify_package)

    def __init__(self, source, package_hash, state, root=Path('/'), checkpoint=None):
        self.baseline = verify_package(source, package_hash)['baseline']
        super().__init__(source, package_hash, state, root, checkpoint)

    def installed_mode(self, name):
        return 0o644 if name == WORKER else 0o600


def verify_floor(source, expected):
    package = verify_package(source.parent, expected)
    return {'candidate': package['baseline'], 'installed': {}, 'old_installed': {}}


class NvFloorTransaction(CORE.FileTransaction):
    targets = ()
    baseline = BASELINE
    package_verifier = staticmethod(verify_floor)
    bundle_updates = ('assets/pecm30-md-stage-start.py', 'assets/pins.json', 'pecm30-radio-boot.py', 'bundle.json')
    rollback_allowed = False

    def restore(self):
        raise ValueError('NV-protection floor cannot be removed by APN rollback')


def load_nv_guard():
    assets = SOURCE / 'nv-floor/bundle/assets'
    if CORE.digest(assets / 'pins.json') != NV_PINS_SHA256:
        raise ValueError('pinned NV guard dependencies changed before import')
    pins = CORE.read_json(assets / 'pins.json')
    CORE.verify_tree(assets, pins)
    if pins['pecm30-md-stage-start.py'] != STAGE_SHA256:
        raise ValueError('NV protector source changed before import')
    path = assets / 'pecm30-md-stage-start.py'
    specification = importlib.util.spec_from_file_location('apn_cold_nv_guard', path)
    module = importlib.util.module_from_spec(specification)
    sys.dont_write_bytecode = True
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def protect_original_nv(boot):
    return load_nv_guard().protect_nv_partitions(boot)
