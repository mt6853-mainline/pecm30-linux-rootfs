#!/usr/bin/env python3
"""Pinned v22-to-v23 cold file adapter; no device operations or activation policy changes."""

import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import uuid


SOURCE = Path(__file__).resolve().parent
CORE_SHA256 = '756022d544a504f7c3395872bbc37022389fc500a795e817adab4f183f4947fb'
INSTALLER_SHA256 = 'eb6b4d7aab1401b7e68945d7c8ea8f44bb910e382cfff8e715a07f329697da24'
BASELINE = 'c6b65b40ef0854ac94e70971459b93ea88f52eb056a1df264e95c19cd5d5521b'
OLD_PACKAGE = 'd26dadc674fc61b619e579c49ee9639d1bede6fee9d40c36b8c27e0a4786295e'
NATIVE_MANIFEST = 'c220ff5ccb3564e50b8ec521324a76c0ecde8fb1c80ae77042e3c90c24a376cb'
OLD_PLUGIN = 'b381a58f8ea0fb7dca38972202103f0213de3ccb8d87ad203dba38b521752524'
OLD_WORKER = 'f5296e240e734a0cdad3439260da0b8cdb4e24497ae4a67909274f999c550edf'
OLD_MUX = '70f76a64c0e9f6e77b6f371fb3055eb0bb893a9b05dfa1a7be69f767eb75ae24'
NEW_PLUGIN = 'e38b56691af20e5a7ca77095640ce1c2a02f65f4be4eaa6e45c7895ca79db7b4'
NEW_MUX = '537b01077fe82e331868995f188079e51ce1692b8fa2754056522d0e89c64128'
OLD_BOOT = 'a2832972-51ed-4611-a5be-5026f82273eb'
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
HANDOFF_SCHEMA = 'pecm30-ims-v22-faulted-after-EIMSCFG-handoff-v1'


def load_core():
    path = SOURCE / 'pecm30-ims-release.py'
    for component in (path, *path.parents):
        metadata = component.lstat()
        if (metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or
                stat.S_ISLNK(metadata.st_mode)):
            raise ValueError('untrusted v23 core dependency before import')
    if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_nlink != 1:
        raise ValueError('unsafe v23 core dependency before import')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != CORE_SHA256:
        raise ValueError('pinned v23 core dependency mismatch before import')
    specification = importlib.util.spec_from_file_location('ims_v23_file_primitives', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(data, str(path), 'exec'), module.__dict__)
    return module


CORE = load_core()
MUX = '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'
WORKER = '/usr/local/lib/pecm30-cellular-mm/pecm30-cellular-mm-worker.py'
TARGETS = (*CORE.TARGETS, MUX, WORKER)
CONTROL_FILES = ('pecm30-ims-release.py', 'pecm30-ims-cold-release.py', 'install-pecm30-ims-cold.py')
PROFILE = {'activation': 'explicit-only', 'transport': 'cold-eight-anchor-native-MM',
           'interface': 'org.freedesktop.ModemManager1.Modem.Pecm30.Ims', 'business_validated': False,
           'readiness': 'DLCI58-EMDVER-before-intent', 'installation': 'new-masked-boot-files-only',
           'inspection': 'authorized-readonly-InspectTransport'}
NATIVE_POLICY = {
    'policy': 'native-explicit-IMS-configuration-controller-default-passive',
    'ims_mux_capability_profile': 'net-admin-sys-admin-no-ptrace-v1',
    'ims_mux_privileges_limited_before_tty': True,
    'ims_base_mux_preserved': False,
    'ims_cold_mux_attach_required': True,
    'ims_worker_accepts_eight_anchors': True,
    'ims_readonly_transport_probe_before_intent': True,
    'ims_readonly_transport_inspection_api': True,
    'ims_configuration_enabled_by_default': False,
    'bearer_handshake_enabled_by_default': False,
    'ims_registration_reports_passive': True,
    'ims_registration_reports_prove_registration': False,
    'ims_registration_report_strings_retained': False,
    'ims_registration_implemented': False,
    'ims_registration_end_to_end_implemented': False,
    'ims_registration_validated': False,
    'ims_cold_anchor_live_validated': False,
    'ims_api_hardware_validated': False,
    'ims_pre_shutdown_hardware_validated': False,
    'ims_provisioning_live_validated': False,
    'ims_orphan_recovery_live_validated': False,
    'ims_orphan_recovery_requires_quiet_v2_pair': True,
    'ims_uncertain_orphan_recovery': False,
    'ims_legacy_orphan_recovery': False,
    'ims_sms_submission_validated': False,
    'voice_audio_implemented': False,
    'hardware_access': False,
    'live_deployment': False,
}
NATIVE_ASSETS = {CORE.PLUGIN: 'libmm-plugin-pecm30.so', MUX: 'pecm30-gsm-mux.py',
                 WORKER: 'pecm30-cellular-mm-worker.py', CORE.RULE: '78-mm-pecm30-native.rules',
                 CORE.HELPER: 'pecm30-ims-shutdown.py', CORE.DROPIN: 'ModemManager-pecm30-ims-stop.conf'}


def same_json(observed, expected):
    if type(observed) is not type(expected):
        return False
    if isinstance(expected, dict):
        return observed.keys() == expected.keys() and all(same_json(observed[name], value) for name, value in expected.items())
    if isinstance(expected, list):
        return len(observed) == len(expected) and all(same_json(first, second) for first, second in zip(observed, expected))
    return observed == expected


def verify_handoff(reference):
    expected = {'schema', 'version', 'serial', 'boot', 'kernel', 'bundle', 'plugin', 'worker', 'mux',
                'MM', 'MUX', 'module_inodes', 'generation', 'intents', 'IMS_configuration',
                'calls', 'bearers', 'ordinary_data'}
    fixed = {'schema': HANDOFF_SCHEMA, 'version': 2, 'serial': CORE.SERIAL, 'boot': OLD_BOOT,
             'kernel': KERNEL, 'bundle': BASELINE, 'plugin': OLD_PLUGIN, 'worker': OLD_WORKER,
             'mux': OLD_MUX, 'IMS_configuration': 'faulted-after-EIMSCFG-accepted',
             'ordinary_data': False, 'calls': [], 'bearers': []}
    if (not isinstance(reference, dict) or set(reference) != expected or
            any(not same_json(reference[name], value) for name, value in fixed.items())):
        raise ValueError('unsupported v22 faulted handoff reference')
    providers = {'pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                 'pecm30_scp_logger', 'pecm30_scp_sensor_event'}
    inodes = reference['module_inodes']
    if (not isinstance(inodes, dict) or set(inodes) != providers or
            any(type(value) is not int or value <= 0 for value in inodes.values()) or
            len(set(inodes.values())) != len(providers) or
            type(reference['generation']) is not int or reference['generation'] <= 0):
        raise ValueError('invalid v22 provider identity')
    for name, pid in (('MM', 4371), ('MUX', 2684)):
        owner = reference[name]
        if (not isinstance(owner, dict) or set(owner) != {'pid', 'starttime'} or
                type(owner['pid']) is not int or owner['pid'] != pid or
                type(owner['starttime']) is not int or owner['starttime'] <= 1):
            raise ValueError('invalid v22 process identity')
    if not isinstance(reference['intents'], dict) or set(reference['intents']) != {'configuration', 'notification'}:
        raise ValueError('both v22 IMS intents must be archived')
    binding = ':'.join((OLD_BOOT, CORE.SERIAL, str(inodes['pecm30_md_resource_owner']),
                        str(inodes['pecm30_md_loader']), str(reference['generation'])))
    transactions = []
    for name, magic in (('configuration', 'PECM30-IMS-CONTROL2'), ('notification', 'PECM30-IMS-NOTIFY2')):
        value = reference['intents'][name]
        if not isinstance(value, str) or len(value) > 2048:
            raise ValueError('invalid archived v22 IMS intent')
        fields = value.split('\n')
        if (len(fields) != 9 or fields[-1] != '' or
                fields[:6] != [magic, binding, str(reference['MM']['pid']), str(reference['MM']['starttime']), '0', '1'] or
                fields[7] != '0'):
            raise ValueError('v22 intent ownership/original/target/busy boundary changed')
        try:
            canonical = str(uuid.UUID(fields[6]))
        except (ValueError, AttributeError) as error:
            raise ValueError('invalid archived v22 IMS transaction UUID') from error
        if canonical != fields[6]:
            raise ValueError('noncanonical archived v22 IMS transaction UUID')
        transactions.append(canonical)
    if transactions[0] != transactions[1]:
        raise ValueError('v22 archived IMS transaction mismatch')
    return reference


def read_handoff(path):
    path = Path(path).absolute()
    CORE.protected(path)
    if not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ValueError('explicit handoff must be a protected mode-0600 regular file')
    return verify_handoff(CORE.read_json(path))


def verify_native(path):
    CORE.protected(path)
    if CORE.digest(path) != NATIVE_MANIFEST:
        raise ValueError('pinned native source manifest changed')
    native = CORE.read_json(path)
    if any(not same_json(native.get(name), value) for name, value in NATIVE_POLICY.items()):
        raise ValueError('native capability/passive/report/unvalidated policy changed')
    return native


def verify_predecessor(source):
    manifest = source / 'cold-package.json'
    CORE.protected(manifest)
    if CORE.digest(manifest) != OLD_PACKAGE:
        raise ValueError('only the pinned accepted v22 cold package may be used')
    package = CORE.read_json(manifest)
    CORE.verify_tree(source, package['files'])
    if (package['kind'] != 'pecm30-ims-cold-files' or package['serial'] != CORE.SERIAL or
            not same_json(package['profile'], PROFILE) or package['candidate'] != BASELINE or
            set(package['installed']) != set(TARGETS) or
            package['installed'][CORE.PLUGIN] != OLD_PLUGIN or package['installed'][WORKER] != OLD_WORKER or
            package['installed'][MUX] != OLD_MUX or CORE.digest(source / 'bundle/bundle.json') != BASELINE):
        raise ValueError('accepted v22 inventory changed')
    bundle = CORE.read_json(source / 'bundle/bundle.json')
    CORE.verify_tree(source / 'bundle', bundle['files'])
    CORE.verify_tree(source / 'install', bundle['installed_files'])
    return package


def verify_package(source, expected):
    manifest = source / 'cold-package.json'
    CORE.protected(manifest)
    if CORE.digest(manifest) != expected:
        raise ValueError('explicit v23 cold package SHA256 mismatch')
    package = CORE.read_json(manifest)
    fields = {'version', 'kind', 'serial', 'baseline', 'predecessor_package', 'native_manifest', 'native_policy',
              'profile', 'candidate', 'installed', 'old_installed', 'files'}
    if (set(package) != fields or type(package['version']) is not int or package['version'] != 1 or
            package['kind'] != 'pecm30-ims-v23-cold-files' or package['serial'] != CORE.SERIAL or
            package['baseline'] != BASELINE or package['predecessor_package'] != OLD_PACKAGE or
            package['native_manifest'] != NATIVE_MANIFEST or not same_json(package['native_policy'], NATIVE_POLICY) or
            not same_json(package['profile'], PROFILE)):
        raise ValueError('unexpected pinned v23 cold release identity')
    if CORE.digest(source / 'accepted-bundle.json') != BASELINE:
        raise ValueError('v22 accepted predecessor bundle changed')
    CORE.protected(source / 'predecessor-cold-package.json')
    if CORE.digest(source / 'predecessor-cold-package.json') != OLD_PACKAGE:
        raise ValueError('v22 predecessor package changed')
    old_package = CORE.read_json(source / 'predecessor-cold-package.json')
    old = CORE.read_json(source / 'accepted-bundle.json')
    wanted_old = {name: old['installed_files'][name] for name in TARGETS}
    wanted_new = dict(wanted_old)
    wanted_new.update({CORE.PLUGIN: NEW_PLUGIN, MUX: NEW_MUX})
    if (not same_json(package['old_installed'], wanted_old) or wanted_old != old_package['installed'] or
            not same_json(package['installed'], wanted_new)):
        raise ValueError('only exact v22-to-v23 plugin/MUX replacement is supported')
    expected_files = {*CONTROL_FILES, 'accepted-bundle.json', 'predecessor-cold-package.json',
                      'handoff.json', 'native-source-manifest.json', 'bundle/bundle.json',
                      *('bundle/' + name for name in old['files']),
                      *('install/' + name.lstrip('/') for name in old['installed_files'])}
    if set(package['files']) != expected_files:
        raise ValueError('unexpected v23 cold package inventory')
    CORE.verify_tree(source, package['files'])
    for path in source.rglob('*'):
        CORE.protected(path)
        if not path.is_dir() and (not path.is_file() or str(path.relative_to(source)) not in expected_files | {'cold-package.json', 'SHA256SUMS'}):
            raise ValueError('unlisted v23 cold package file')
    if (CORE.digest(source / 'pecm30-ims-release.py') != CORE_SHA256 or
            CORE.digest(source / 'install-pecm30-ims-cold.py') != INSTALLER_SHA256):
        raise ValueError('v23 must preserve the installer and core primitives byte-for-byte')
    for name in expected_files - {'pecm30-ims-cold-release.py', 'predecessor-cold-package.json',
                                  'accepted-bundle.json', 'handoff.json', 'native-source-manifest.json',
                                  'bundle/bundle.json', 'install/' + CORE.PLUGIN.lstrip('/'), 'install/' + MUX.lstrip('/')}:
        if package['files'][name] != old_package['files'][name]:
            raise ValueError('v23 changed a preserved v22 file: ' + name)
    read_handoff(source / 'handoff.json')
    native = verify_native(source / 'native-source-manifest.json')
    for name, filename in NATIVE_ASSETS.items():
        if name != CORE.PLUGIN and package['installed'][name] != native['candidate_source'][filename]:
            raise ValueError('v23 installed asset differs from pinned native source')
    candidate = CORE.read_json(source / 'bundle/bundle.json')
    wanted = CORE.read_json(source / 'accepted-bundle.json')
    wanted['installed_files'].update(wanted_new)
    if not same_json(candidate, wanted) or package['candidate'] != CORE.digest(source / 'bundle/bundle.json'):
        raise ValueError('v23 changed unrelated radio files, inventory or policy')
    CORE.verify_tree(source / 'bundle', candidate['files'])
    CORE.verify_tree(source / 'install', candidate['installed_files'])
    return package


class ColdFileTransaction(CORE.FileTransaction):
    targets = TARGETS
    baseline = BASELINE
    package_verifier = staticmethod(verify_package)

    def installed_mode(self, name):
        return 0o644 if name == WORKER else super().installed_mode(name)
