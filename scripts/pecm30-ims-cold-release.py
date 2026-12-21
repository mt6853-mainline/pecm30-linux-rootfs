#!/usr/bin/env python3
"""Exact cold-transport release validation over the accepted v19 package, without hardware operations."""

import importlib.util
from pathlib import Path
import uuid


SOURCE = Path(__file__).resolve().parent
SPECIFICATION = importlib.util.spec_from_file_location('ims_cold_file_primitives', SOURCE / 'pecm30-ims-release.py')
CORE = importlib.util.module_from_spec(SPECIFICATION)
exec(compile((SOURCE / 'pecm30-ims-release.py').read_bytes(), str(SOURCE / 'pecm30-ims-release.py'), 'exec'), CORE.__dict__)
BASELINE = '81e99f71154b44e1f5b9015fe020e6bb03ec79af984cd4b29d04120e8917cc23'
OLD_PACKAGE = '3627c4d1ab2617162e4f7aaa61fb8e2b4ce7a5fcaff2b700fa6faca7e9535a33'
OLD_PLUGIN = '114f30b78921418f4456f19a62a229240f864c0dfac9cdd21fe0f1ab48c53921'
OLD_WORKER = '3b35809db676c1966b46e7d0c707402bcaaab4e453724b7b09b6e9ff50d23550'
NEW_PLUGIN = 'b381a58f8ea0fb7dca38972202103f0213de3ccb8d87ad203dba38b521752524'
MUX = '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'
WORKER = '/usr/local/lib/pecm30-cellular-mm/pecm30-cellular-mm-worker.py'
TARGETS = (*CORE.TARGETS, MUX, WORKER)
CONTROL_FILES = ('pecm30-ims-release.py', 'pecm30-ims-cold-release.py', 'install-pecm30-ims-cold.py')
PROFILE = {'activation': 'explicit-only', 'transport': 'cold-eight-anchor-native-MM',
           'interface': 'org.freedesktop.ModemManager1.Modem.Pecm30.Ims', 'business_validated': False,
           'readiness': 'DLCI58-EMDVER-before-intent', 'installation': 'new-masked-boot-files-only',
           'inspection': 'authorized-readonly-InspectTransport'}


def radio_source(original):
    marker = 'INSTALLED_NAMES = (\n'
    if original.count(marker) != 1 or repr(WORKER) in original:
        raise ValueError('predecessor radio inventory integration changed')
    return original.replace(marker, marker + '    ' + repr(WORKER) + ',\n')


def verify_handoff(reference):
    expected = {'version', 'serial', 'boot', 'kernel', 'bundle', 'plugin', 'worker', 'MM', 'MUX',
                'module_inodes', 'generation', 'intents', 'IMS_configuration', 'calls', 'bearers', 'ordinary_data'}
    if (set(reference) != expected or type(reference['version']) is not int or reference['version'] != 1 or
            reference['serial'] != CORE.SERIAL or reference['bundle'] != BASELINE or
            reference['plugin'] != OLD_PLUGIN or reference['worker'] != OLD_WORKER or
            reference['IMS_configuration'] != 'faulted-before-configuration' or
            reference['ordinary_data'] is not False or reference['calls'] != [] or reference['bearers'] != []):
        raise ValueError('unsupported old IMS handoff reference')
    if str(uuid.UUID(reference['boot'])) != reference['boot'] or not isinstance(reference['kernel'], str):
        raise ValueError('invalid old boot identity')
    providers = {'pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                 'pecm30_scp_logger', 'pecm30_scp_sensor_event'}
    if (set(reference['module_inodes']) != providers or type(reference['generation']) is not int or
            reference['generation'] <= 0 or any(type(value) is not int or value <= 0 for value in reference['module_inodes'].values())):
        raise ValueError('invalid old provider identity')
    for name in ('MM', 'MUX'):
        owner = reference[name]
        if set(owner) != {'pid', 'starttime'} or any(type(value) is not int or value <= 1 for value in owner.values()):
            raise ValueError('invalid old process identity')
    if set(reference['intents']) != {'configuration', 'notification'}:
        raise ValueError('both old IMS intents must be archived')
    binding = ':'.join((reference['boot'], CORE.SERIAL, str(reference['module_inodes']['pecm30_md_resource_owner']),
                        str(reference['module_inodes']['pecm30_md_loader']), str(reference['generation'])))
    records = {}
    for name, magic in (('configuration', 'PECM30-IMS-CONTROL2'), ('notification', 'PECM30-IMS-NOTIFY2')):
        value = reference['intents'][name]
        if not isinstance(value, str) or len(value) > 2048 or not value.endswith('\n'):
            raise ValueError('invalid archived IMS intent')
        fields = value.splitlines()
        if (len(fields) != 8 or fields[:4] != [magic, binding, str(reference['MM']['pid']), str(reference['MM']['starttime'])] or
                fields[4] not in (('0', '1', '2') if name == 'configuration' else ('0',)) or fields[5] != '1' or
                fields[7] != ('0' if name == 'configuration' else '1') or str(uuid.UUID(fields[6])) != fields[6]):
            raise ValueError('archived intent ownership/busy boundary changed')
        records[name] = fields
    if records['configuration'][6] != records['notification'][6]:
        raise ValueError('archived IMS transaction mismatch')
    return reference


def verify_package(source, expected):
    CORE.protected(source / 'cold-package.json')
    if CORE.digest(source / 'cold-package.json') != expected:
        raise ValueError('explicit cold package SHA256 mismatch')
    package = CORE.read_json(source / 'cold-package.json')
    if (type(package['version']) is not int or package['version'] != 1 or package['kind'] != 'pecm30-ims-cold-files' or
            package['serial'] != CORE.SERIAL or package['baseline'] != BASELINE or package['profile'] != PROFILE or
            set(package['installed']) != set(TARGETS) or set(package['old_installed']) != set(TARGETS)):
        raise ValueError('unexpected cold release identity or target inventory')
    if CORE.digest(source / 'accepted-bundle.json') != BASELINE:
        raise ValueError('v19 accepted predecessor changed')
    old = CORE.read_json(source / 'accepted-bundle.json')
    wanted_old = {name: old['installed_files'][name] for name in TARGETS if name != WORKER}
    wanted_old[WORKER] = OLD_WORKER
    if package['old_installed'] != wanted_old:
        raise ValueError('unsupported cold installed predecessor')
    installed_names = set(old['installed_files']) | {WORKER}
    expected_files = { *CONTROL_FILES, 'accepted-bundle.json', 'predecessor-radio-boot.py',
                       'handoff.json', 'native-source-manifest.json', 'bundle/bundle.json',
                       *('bundle/' + name for name in old['files']),
                       *('install/' + name.lstrip('/') for name in installed_names)}
    if set(package['files']) != expected_files:
        raise ValueError('unexpected cold package file inventory')
    CORE.verify_tree(source, package['files'])
    if CORE.digest(source / 'predecessor-radio-boot.py') != old['files']['pecm30-radio-boot.py']:
        raise ValueError('predecessor boot verifier changed')
    if (source / 'bundle/pecm30-radio-boot.py').read_text() != radio_source((source / 'predecessor-radio-boot.py').read_text()):
        raise ValueError('cold release changed boot policy beyond the worker inventory')
    verify_handoff(CORE.read_json(source / 'handoff.json'))
    native = CORE.read_json(source / 'native-source-manifest.json')
    if (native['ims_base_mux_preserved'] is not False or native['ims_cold_mux_attach_required'] is not True or
            native['ims_worker_accepts_eight_anchors'] is not True or
            native['ims_readonly_transport_probe_before_intent'] is not True or
            native['ims_readonly_transport_inspection_api'] is not True or
            native['ims_configuration_enabled_by_default'] is not False or package['installed'][CORE.PLUGIN] != NEW_PLUGIN):
        raise ValueError('native cold transport/default activation policy changed')
    for name, filename in ((CORE.RULE, '78-mm-pecm30-native.rules'), (CORE.HELPER, 'pecm30-ims-shutdown.py'),
                           (CORE.DROPIN, 'ModemManager-pecm30-ims-stop.conf'), (MUX, 'pecm30-gsm-mux.py'),
                           (WORKER, 'pecm30-cellular-mm-worker.py')):
        if package['installed'][name] != native['candidate_source'][filename]:
            raise ValueError('cold installed asset differs from its native source manifest')
    candidate = CORE.read_json(source / 'bundle/bundle.json')
    wanted = CORE.read_json(source / 'accepted-bundle.json')
    wanted['files']['pecm30-radio-boot.py'] = CORE.digest(source / 'bundle/pecm30-radio-boot.py')
    wanted['installed_files'].update(package['installed'])
    wanted['ims_control'] = PROFILE
    if candidate != wanted or package['candidate'] != CORE.digest(source / 'bundle/bundle.json'):
        raise ValueError('cold bundle changed unrelated firmware, modules or startup policy')
    CORE.verify_tree(source / 'bundle', candidate['files'])
    CORE.verify_tree(source / 'install', candidate['installed_files'])
    return package


class ColdFileTransaction(CORE.FileTransaction):
    targets = TARGETS
    baseline = BASELINE
    package_verifier = staticmethod(verify_package)

    def installed_mode(self, name):
        return 0o644 if name == WORKER else super().installed_mode(name)
