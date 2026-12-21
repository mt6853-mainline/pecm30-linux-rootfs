#!/usr/bin/env python3
"""Assemble and verify offline speech qualification payloads; never install, boot or operate hardware."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'out/pecm30-speech-cold-20261212'
SERIAL = 'PECM30TEST000001'
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
APN = ROOT / 'out/pecm30-ims-apn-cold-20261212/staging-v1'
MM = ROOT / 'out/pecm30-ims-dlci5-20261212/mm-v2'
MD = OUTPUT / 'md-module-v1'
GATE = ROOT / 'out/pecm30-speech-media-attestation-20261212/gate-v2'
POOL = ROOT / 'out/pecm30-speech-prepare-20261211/runtime-pool-v2'
HELPER = ROOT / 'out/pecm30-speech-connector-20261211/candidate-v5'
BOOT = OUTPUT / 'boot-v4'
RATE_POLICY = 'handset-nonbt-cold-idle'
RATE_HZ = 48000
RATE_HAL = (ROOT / 'artifacts/pecm30-ims-speech-20261210/vendor/audio.primary.mt6853.so',
            'f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95')
VENDOR_AUDIO = ROOT / 'artifacts/pecm30-ims-speech-params-20261211/vendor-audio'
RATE_OPTIONS = (
    (VENDOR_AUDIO / 'AudioParamOptions.xml', '2b7de36bb4e7812d819e41f3f70fa81e8a35a43ea51735ea5e0537cba8caf15b'),
    (VENDOR_AUDIO / 'AudioParamOptions_vext.xml', 'f6f186fe8ff6eacbe56e8335f3cd953ed3b28a4a611e04b8cbe44c7ae1c51af2'),
)
PINS = {
    'apn': (APN / 'cold-package.json', 'eb24217635e077b61a185ecda201dc702e973e458d618735ce5450e437666a8b'),
    'mm': (MM / 'source-manifest.json', 'd7ba3f81708c9392c5481fc018bdf50220481eb30161c2d2fda75d8c756b86e4'),
    'md': (MD / 'speech-port-manifest.json', 'a2314933298cec537b2a2eeff9c7dfac95a5a70159dd7f537a30a465be306631'),
    'gate': (GATE / 'media-gate-manifest.json', 'e756e9dabc1916a7099ac0e8bd64adac1dc7b1ee15a1c4bab65483e8c694a287'),
    'pool': (POOL / 'runtime-pool.json', '7f8a070c1705400099f2d4c89e0850b6f33b9402c930989726871ca73db341c6'),
    'helper': (HELPER / 'session-manifest.json', 'ace8ee3db35b0a9902e3feb497f5fe6202dc2883fd8142f448f59aba53d2a324'),
    'boot-normal': (BOOT / 'normal.json', 'b9733f7c236240e2f51e4249f9c785ae59eea9ae3a3d33da580f5f5984b619c0'),
    'boot-masked': (BOOT / 'masked.json', 'ccbba5cc9cbc749ca839047ace4b6cbdc72057c314c5ee50b50ea50109281f4d'),
}
CONFIG_PINS = {
    'pecm30-speech-media-order.conf': '1e1c5320eb0840cdd66563c0d3b84582b2cb00ea0a5547c8f8ed27a168045624',
    'ModemManager-pecm30-speech.conf': '39fcf1f3c5ed4003a12554976cd805db6db391709c211ec9428836e638839200',
}
PLUGIN = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
SHUTDOWN = '/usr/local/lib/pecm30-cellular-mm/pecm30-ims-shutdown.py'
CAPS = '/etc/systemd/system/ModemManager.service.d/60-pecm30-speech.conf'
RADIO = 'pecm30-radio-boot.py'
WORKER = '/usr/local/lib/pecm30-cellular-mm/pecm30-cellular-mm-worker.py'
PARAMETERS = '/usr/lib/pecm30-speech/parameters/'
GATE_FILES = {
    '/usr/local/libexec/pecm30-speech-media-check': ('binary', 'pecm30-speech-media-check'),
    '/usr/lib/wireplumber-0.5/libwireplumber-module-pecm30-speech-media-gate.so': ('binary', 'libwireplumber-module-pecm30-speech-media-gate.so'),
    '/usr/share/wireplumber/scripts/monitors/alsa.lua': ('source', 'alsa.lua'),
    '/usr/local/bin/pecm30-audio-jack': ('source', 'pecm30-audio-jack'),
}
DISABLED = b'[speech]\nschema=1\nenabled=false\n'
TMPFILES = (b'd /var/lib/pecm30-speech-media 2750 root audio -\n'
            b'f /var/lib/pecm30-speech-media/owner.lock 0640 root audio -\n'
            b'd /var/lib/pecm30-speech-owner 0700 root root -\n')
DIRECTORIES = {
    '/var/lib/pecm30-speech-owner': {'mode': '0700', 'user': 'root', 'group': 'root', 'unknown_entries': 'reject'},
    '/var/lib/pecm30-speech-media': {'mode': '2750', 'user': 'root', 'group': 'audio', 'unknown_entries': 'reject'},
    PARAMETERS.rstrip('/'): {'mode': '0700', 'user': 'root', 'group': 'root', 'unknown_entries': 'reject'},
    '/run/pecm30-audio': {'mode': '0750', 'user': 'root', 'group': 'audio', 'unknown_entries': 'reject'},
}
RUNTIME_FILES = {
    '/var/lib/pecm30-speech-media/owner.lock': {'mode': '0640', 'user': 'root', 'group': 'audio', 'sha256': hashlib.sha256(b'').hexdigest()},
    '/run/pecm30-audio/route.lock': {'mode': '0640', 'user': 'root', 'group': 'audio', 'sha256': hashlib.sha256(b'').hexdigest()},
}
POLICY = {
    'speech_enabled': False, 'speech_port': 0, 'speech_installer_included': False,
    'deployment_eligible': False, 'new_maintenance_authorization_required': True,
    'runtime_directories_created_on_device': False, 'NV_floor_retained_on_rollback': True,
    'original_NV_writes': False, 'COW_merge': False, 'unknown_markers_removed': False,
    'ordinary_data': False, 'SMS_or_calls': False, 'hardware_validated': False,
    'capability_dropin_staged_only': True, 'normal_shutdown_complete': False,
}
SHARED_SOURCES = {
    'md': ('pecm30-speech-call-uapi.h', 'pecm30-speech-shm-uapi.h',
           'pecm30-speech-control-core.h', 'pecm30-speech-usip-core.h'),
    'gate': ('pecm30-speech-media-latch.c', 'pecm30-speech-media-latch.h', 'pecm30-speech-media-protocol.h'),
    'helper': ('pecm30-speech-bus-helper.c', 'pecm30-speech-bus-protocol.h'),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def canonical(content):
    return (json.dumps(content, indent=2, sort_keys=True) + '\n').encode()


def unique_pairs(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, 'duplicate JSON key')
        result[name] = value
    return result


def read_json(content):
    return json.loads(content, object_pairs_hook=unique_pairs)


def relative(name):
    path = PurePosixPath(name)
    require(isinstance(name, str) and name and not path.is_absolute() and
            path.as_posix() == name and '..' not in path.parts, 'noncanonical payload member')
    return name


def protected(path, missing=False):
    path = Path(os.path.abspath(path))
    for component in (*reversed(path.parents), path):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            require(missing, 'missing protected payload path')
            continue
        require(metadata.st_uid in (0, os.geteuid()) and not metadata.st_mode & 0o022 and
                not stat.S_ISLNK(metadata.st_mode), 'unsafe payload path: ' + str(component))
        require(stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                'payload path is not a directory or uniquely linked regular file')
    return path


def read(path, expected=None):
    path = protected(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_size <= 128 * 1024 * 1024, 'unbounded payload input')
    def identity(metadata):
        return (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_uid, metadata.st_gid,
                metadata.st_nlink, metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)

    with os.fdopen(os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        require(identity(opened) == identity(before), 'payload input changed before read')
        content = stream.read(before.st_size + 1)
        after = os.fstat(stream.fileno())
    require(identity(before) == identity(after) == identity(path.lstat()) and len(content) == before.st_size,
            'payload input changed during read')
    require(expected is None or digest(content) == expected, 'payload SHA256 mismatch: ' + str(path))
    return content


def write(path, content):
    protected(path, missing=True)
    for directory in reversed(path.parents):
        if not directory.exists():
            directory.mkdir(mode=0o700)
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def checked_tree(directory, entries):
    return {relative(name): read(directory / relative(name), expected) for name, expected in entries.items()}


def passive_runtime(content):
    before = b'at_tx_trace=0 at_rx_dump=0 fs_hdr_trace=1 md_src_lock_en=1\n'
    require(content.count(before) == 1 and b'speech_port=' not in content, 'pinned passive runtime derivation site changed')
    return content.replace(before, before[:-1] + b' speech_port=0\n')


def coherent_sources(documents):
    require(all(documents['mm'].get(key) is True for key in ('ims_dlci5_submit_exclusive',
            'ims_dlci5_defer_ack', 'ims_dlci5_uncertain_submit_fence')),
            'MM lacks DLCI5 submission interlocks')
    require(all(documents['mm'].get(key) is True for key in ('native_apn_receipt_port_bound',
            'ims_passive_selection_reports', 'ims_control_original_ports_bound')),
            'MM lacks original IMS/APN port checks or passive selection reports')
    require(all(documents['mm'].get(key) is True for key in ('ims_pdn_md_counted_address_lists',
            'ims_pdn_address_identity_guard', 'ims_registration_requires_bearer_terminals')),
            'MM lacks counted IMS bearer addresses or registration terminal protection')
    require(all(documents['mm'].get(key) is True for key in ('ims_sms_original_port_lifetime',
            'ims_sms_ack_after_cnmi_terminal', 'ims_sms_exclusive_enable',
            'ims_sms_uncertain_ack_blocks_reenable', 'ims_shutdown_inspection_fence')),
            'MM lacks SMS command ownership, acknowledgment or IMS shutdown protection')
    require(documents['mm']['ims_shutdown_contradiction_guard'] is True and
            documents['mm']['ims_eregrt_passive_timer_report'] is True,
            'IMS candidate lacks shutdown contradiction guard or registration timers')
    require(documents['mm']['native_speech_idle_claim_policy'] == RATE_POLICY and
            documents['mm']['native_speech_nonbt_cold_rate_hz'] == RATE_HZ and
            documents['mm']['native_speech_negotiated_profile_implemented'] is False,
            'MM and payload disagree on the handset speech clock policy')
    require(all(documents['mm'][key] is True for key in ('ims_cirepi_cached',
            'ims_voice_pre_activation_vops_withdrawal_guard', 'ims_eirs_eidrs_passive_integer_reports')),
            'IMS candidate lacks original indication handling or pre-activation voice protection')
    require(documents['mm']['ims_registration_requires_command_terminal'] is True and
            documents['mm']['ims_registration_readback_delays_seconds'] == [12, 38],
            'IMS controller must serialize and bound delayed registration observations')
    for component, names in SHARED_SOURCES.items():
        for name in names:
            require(documents['mm']['candidate_source'][name] == documents[component]['source'][name],
                    'MM and ' + component + ' disagree on shared speech protocol source: ' + name)
    require(documents['mm']['candidate_source']['pecm30-cellular-mm-worker.py'] == documents['apn']['installed'][WORKER],
            'MM/worker pair differs from the shared APN core')
    require(documents['pool']['catalog_sha256'] == documents['pool']['files']['catalog.ini'], 'parameter catalog identity mismatch')


def check_handset_rate():
    read(*RATE_HAL)
    for path, identity in RATE_OPTIONS:
        root = ET.fromstring(read(path, identity))
        require(root.tag == 'AudioParamOptions', 'unexpected handset audio options')
        for name in ('MTK_PHONE_CALL_FIXED_48K_SAMPLERATE', 'MTK_AUDIODSP_SUPPORT'):
            matches = root.findall(f".//Param[@name='{name}']")
            require(len(matches) == 1 and matches[0].get('value') == 'yes', 'ambiguous handset feature: ' + name)
        for name in ('MTK_PHONECALL_HWSRC_ENABLE', 'MODEM_PCM_SAMPLE_RATE'):
            require(root.find(f".//Param[@name='{name}']") is None, 'unexpected handset rate override: ' + name)


def qualification_policy(cold_idle):
    require(type(cold_idle) is bool, 'explicit qualification mode must be boolean')
    policy = dict(POLICY, speech_enabled=cold_idle, speech_port=int(cold_idle),
                  capability_dropin_staged_only=not cold_idle, terminal_release_on_prepare_shutdown=True,
                  claim_on_bind=cold_idle)
    if cold_idle:
        policy['speech_clock'] = {'policy': RATE_POLICY, 'modem_pcm_hz': RATE_HZ, 'hwsrc': False,
                                  'negotiated_profile': False, 'handset_sources': {
                                      path.name: identity for path, identity in (RATE_HAL, *RATE_OPTIONS)}}
    return policy


def configuration(pool, cold_idle):
    if not cold_idle:
        return DISABLED
    return (f'[speech]\nschema=1\nenabled=true\npolicy={RATE_POLICY}\ncatalog-sha256=' +
            pool['catalog_sha256'] + f'\nsample-rate={RATE_HZ}\noutput-device=1\nvolume=0\n'
            'operation-timeout-ms=15000\nack-timeout-ms=3000\n').encode()


def runtime_script(original, cold_idle):
    passive = passive_runtime(original)
    return passive.replace(b'speech_port=0', b'speech_port=1') if cold_idle else passive


def radio_script(original, installed):
    require(digest(original) == 'a3180c81a38b6268b6fbb5c891dd5471852f0181a0a9003ff9b5b9d0d992164c',
            'unexpected predecessor startup verifier')
    before, tail = original.split(b'INSTALLED_NAMES = (\n')
    _, after = tail.split(b'\n)\n', 1)
    inventory = ''.join('    ' + repr(name) + ',\n' for name in sorted(installed))
    return before + b'INSTALLED_NAMES = (\n' + inventory.encode() + b')\n' + after


def inputs(cold_idle=False):
    if cold_idle:
        check_handset_rate()
    manifests = {name: read(path, expected) for name, (path, expected) in PINS.items()}
    documents = {name: read_json(content) for name, content in manifests.items()}
    coherent_sources(documents)
    apn = documents['apn']
    require(apn['kind'] == 'pecm30-ims-shared-apn-cold-files' and apn['serial'] == SERIAL, 'wrong APN predecessor')
    apn_files = checked_tree(APN, apn['files'])
    apn_files['cold-package.json'] = manifests['apn']
    mm = documents['mm']
    checked_tree(MM, mm['candidate_source'])
    checked_tree(MD, documents['md']['source'])
    checked_tree(GATE, documents['gate']['source'])
    checked_tree(GATE, documents['gate']['binary'])
    checked_tree(POOL, documents['pool']['files'])
    require(documents['md']['kernel_release'] == KERNEL and not documents['md']['default_enabled'], 'MD qualification policy mismatch')
    assets = {
        PLUGIN: read(MM / 'libmm-plugin-pecm30.so', mm['candidate_plugin_sha256']),
        SHUTDOWN: read(MM / 'pecm30-ims-shutdown.py', mm['candidate_source']['pecm30-ims-shutdown.py']),
        WORKER: read(MM / 'pecm30-cellular-mm-worker.py', mm['candidate_source']['pecm30-cellular-mm-worker.py']),
        '/usr/local/libexec/pecm30-speech-bus-helper': read(HELPER / 'session-bus-helper', documents['helper']['one_shot_bus_helper_sha256']),
        '/etc/pecm30-speech.ini': configuration(documents['pool'], cold_idle),
        '/etc/wireplumber/wireplumber.conf.d/60-pecm30-speech-media.conf': read(ROOT / 'scripts/pecm30-speech-media-order.conf', CONFIG_PINS['pecm30-speech-media-order.conf']),
        '/usr/lib/tmpfiles.d/pecm30-speech-media.conf': TMPFILES,
        '/usr/lib/tmpfiles.d/pecm30-audio.conf': read(MM / 'pecm30-audio.conf', mm['candidate_source']['pecm30-audio.conf']),
    }
    if cold_idle:
        assets[CAPS] = read(ROOT / 'scripts/ModemManager-pecm30-speech.conf', CONFIG_PINS['ModemManager-pecm30-speech.conf'])
    assets.update({target: read(GATE / name, documents['gate'][section][name])
                   for target, (section, name) in GATE_FILES.items()})
    require(TMPFILES.startswith(read(GATE / 'pecm30-speech-media.conf', documents['gate']['source']['pecm30-speech-media.conf'])),
            'public latch directory policy changed')
    require(digest(assets[WORKER]) == apn['installed'][WORKER], 'MM/worker pairing differs from shared APN core')
    for name, content in checked_tree(POOL, documents['pool']['files']).items():
        require(name == 'catalog.ini' or name.endswith('.bin') and len(content) == 49152, 'invalid fixed-profile parameter member')
        assets[PARAMETERS + name] = content
    require(len(documents['pool']['files']) == 29, 'fixed-profile parameter pool is incomplete')
    loader = read(MD / 'pecm30-md-loader.ko', documents['md']['module_sha256'])
    require(assets[PLUGIN][18:20] == b'\xb7\0' and loader[18:20] == b'\xb7\0', 'speech binaries are not ARM64')
    require(b'speech_port' in loader and (KERNEL + ' ').encode() in loader, 'MD speech ABI/release missing')
    boot_files = {}
    for kind in ('normal', 'masked'):
        metadata = documents['boot-' + kind]
        require(metadata['kernel_sha256'] == 'beb69d6e04aa963d67cb9634d8cab6dfa3b04c028efbe0adb7e51d285bb6dfae' and
                not metadata['hardware_validated'] and metadata['rootfs_ramdisk_changed'] is False, 'boot candidate policy changed')
        boot_files[kind + '.img'] = read(BOOT / (kind + '.img'), metadata['output_sha256'])
        boot_files[kind + '.json'] = manifests['boot-' + kind]
    return manifests, apn_files, assets, loader, boot_files


def inventory(directory):
    result = {}
    for path in sorted(directory.rglob('*')):
        metadata = path.lstat()
        require(not stat.S_ISLNK(metadata.st_mode), 'symlink inside payload')
        if path.is_dir():
            protected(path)
            require(stat.S_IMODE(metadata.st_mode) == 0o700, 'payload staging directory is not private')
        else:
            content = read(path)
            result[str(path.relative_to(directory))] = {'sha256': digest(content), 'bytes': len(content), 'mode': '0600'}
            require(stat.S_IMODE(metadata.st_mode) == 0o600, 'unexpected payload staging file mode')
    return result


def target_modes(assets):
    return {name: {'mode': ('0600' if name in (PLUGIN, '/etc/pecm30-speech.ini') or name.startswith(PARAMETERS) else
                           '0755' if name.startswith(('/usr/local/bin/', '/usr/local/libexec/')) else '0644'),
                   'user': 'root', 'group': 'root', 'sha256': digest(content)} for name, content in assets.items()}


def build(destination, cold_idle=False):
    policy = qualification_policy(cold_idle)
    manifests, apn_files, assets, loader, boot_files = inputs(cold_idle)
    destination = Path(os.path.abspath(destination))
    destination.relative_to(OUTPUT)
    require(destination != OUTPUT and not destination.exists() and not destination.is_symlink(), 'use a new qualification output directory')
    protected(destination, missing=True)
    destination.mkdir(mode=0o700, parents=True)
    for name, content in apn_files.items():
        write(destination / 'prerequisite/apn' / name, content)
        if name.startswith(('bundle/', 'install/')):
            if name.startswith('install/') and '/' + name[len('install/'):] in assets:
                continue
            if name in ('bundle/bundle.json', 'bundle/' + RADIO, 'bundle/assets/pins.json', 'bundle/assets/pecm30-md-loader.ko', 'bundle/assets/pecm30-md-runtime-test'):
                continue
            write(destination / 'candidate' / name, content)
    for name, content in assets.items():
        write(destination / 'candidate/install' / name.lstrip('/'), content)
    runtime = runtime_script(apn_files['bundle/assets/pecm30-md-runtime-test'], cold_idle)
    write(destination / 'candidate/bundle/assets/pecm30-md-loader.ko', loader)
    write(destination / 'candidate/bundle/assets/pecm30-md-runtime-test', runtime)
    pins = read_json(apn_files['bundle/assets/pins.json'])
    pins.update({'pecm30-md-loader.ko': digest(loader), 'pecm30-md-runtime-test': digest(runtime)})
    write(destination / 'candidate/bundle/assets/pins.json', canonical(pins))
    bundle = copy.deepcopy(read_json(apn_files['bundle/bundle.json']))
    for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test', 'pins.json'):
        bundle['files']['assets/' + name] = digest(read(destination / 'candidate/bundle/assets' / name))
    bundle['installed_files'].update({name: digest(content) for name, content in assets.items()})
    radio = radio_script(apn_files['bundle/' + RADIO], bundle['installed_files'])
    write(destination / 'candidate/bundle' / RADIO, radio)
    bundle['files'][RADIO] = digest(radio)
    bundle['native_speech_qualification'] = {'policy': policy, 'catalog_sha256': documents_pool_sha(manifests),
                                               'kernel_image_sha256': read_json(manifests['boot-normal'])['kernel_sha256']}
    write(destination / 'candidate/bundle/bundle.json', canonical(bundle))
    for name, content in manifests.items():
        write(destination / 'provenance' / (name + '.json'), content)
    for name, expected in CONFIG_PINS.items():
        write(destination / 'policy' / name, read(ROOT / 'scripts' / name, expected))
    for name, content in boot_files.items():
        write(destination / 'boot' / name, content)
    install_assets = {str('/' + path.relative_to(destination / 'candidate/install').as_posix()): read(path)
                      for path in (destination / 'candidate/install').rglob('*') if path.is_file()}
    manifest = {'schema': 'pecm30-speech-cold-qualification-v3', 'serial': SERIAL, 'kernel_release': KERNEL,
                'policy': policy, 'runtime_directories': DIRECTORIES, 'runtime_files': RUNTIME_FILES,
                'installed_files': target_modes(install_assets),
                'predecessor_package': PINS['apn'][1], 'inputs': {name: expected for name, (_, expected) in PINS.items()},
                'files': inventory(destination)}
    write(destination / 'speech-payload.json', canonical(manifest))
    identity = digest(read(destination / 'speech-payload.json'))
    verify(destination, identity, cold_idle)
    return {'payload': identity, 'directory': str(destination.relative_to(ROOT)), 'policy': policy}


def documents_pool_sha(manifests):
    return read_json(manifests['pool'])['catalog_sha256']


def installed_pins(documents, original, cold_idle=False):
    result = dict(read_json(original['bundle/bundle.json'])['installed_files'])
    if cold_idle:
        result[CAPS] = CONFIG_PINS['ModemManager-pecm30-speech.conf']
    result[SHUTDOWN] = documents['mm']['candidate_source']['pecm30-ims-shutdown.py']
    result.update({PLUGIN: documents['mm']['candidate_plugin_sha256'],
                   WORKER: documents['mm']['candidate_source']['pecm30-cellular-mm-worker.py'],
                   '/usr/local/libexec/pecm30-speech-bus-helper': documents['helper']['one_shot_bus_helper_sha256'],
                   '/etc/pecm30-speech.ini': digest(configuration(documents['pool'], cold_idle)),
                   '/etc/wireplumber/wireplumber.conf.d/60-pecm30-speech-media.conf': CONFIG_PINS['pecm30-speech-media-order.conf'],
                   '/usr/lib/tmpfiles.d/pecm30-speech-media.conf': digest(TMPFILES)})
    result['/usr/lib/tmpfiles.d/pecm30-audio.conf'] = documents['mm']['candidate_source']['pecm30-audio.conf']
    result.update({target: documents['gate'][section][name] for target, (section, name) in GATE_FILES.items()})
    result.update({PARAMETERS + name: identity for name, identity in documents['pool']['files'].items()})
    return result


def verify(directory, expected, cold_idle=False):
    policy = qualification_policy(cold_idle)
    directory = protected(Path(os.path.abspath(directory)))
    content = read(directory / 'speech-payload.json', expected)
    manifest = read_json(content)
    require(set(manifest) == {'schema', 'serial', 'kernel_release', 'policy', 'runtime_directories', 'runtime_files',
                             'installed_files', 'predecessor_package', 'inputs', 'files'} and
            manifest['schema'] == 'pecm30-speech-cold-qualification-v3' and manifest['serial'] == SERIAL and
            manifest['kernel_release'] == KERNEL and canonical(manifest['policy']) == canonical(policy) and
            manifest['runtime_directories'] == DIRECTORIES and manifest['runtime_files'] == RUNTIME_FILES and
            manifest['predecessor_package'] == PINS['apn'][1] and
            manifest['inputs'] == {name: identity for name, (_, identity) in PINS.items()}, 'qualification manifest policy mismatch')
    actual = inventory(directory)
    actual.pop('speech-payload.json')
    require(actual == manifest['files'], 'payload inventory, file mode or hash mismatch')
    expected_directories = {str(parent) for name in manifest['files'] for parent in PurePosixPath(relative(name)).parents if str(parent) != '.'}
    require({str(path.relative_to(directory)) for path in directory.rglob('*') if path.is_dir()} == expected_directories,
            'unexpected or missing payload directory')
    documents = {}
    for name, (_, identity) in PINS.items():
        documents[name] = read_json(read(directory / 'provenance' / (name + '.json'), identity))
    coherent_sources(documents)
    apn = documents['apn']
    original = checked_tree(directory / 'prerequisite/apn', apn['files'])
    read(directory / 'prerequisite/apn/cold-package.json', PINS['apn'][1])
    source_files = {name: read(directory / 'candidate' / name) for name in original if name.startswith(('bundle/', 'install/'))}
    bundle = read_json(read(directory / 'candidate/bundle/bundle.json'))
    require(bundle['installed_files'] == installed_pins(documents, original, cold_idle), 'mixed or unexpected speech installation assets')
    checked_tree(directory / 'candidate/bundle', bundle['files'])
    installed = {name: read(directory / 'candidate/install' / name.lstrip('/'), identity)
                 for name, identity in bundle['installed_files'].items()}
    require(manifest['installed_files'] == target_modes(installed), 'installation inventory/mode mismatch')
    require(installed['/etc/pecm30-speech.ini'] == configuration(documents['pool'], cold_idle), 'unexpected speech policy')
    runtime = runtime_script(original['bundle/assets/pecm30-md-runtime-test'], cold_idle)
    require(read(directory / 'candidate/bundle/assets/pecm30-md-runtime-test') ==
            runtime, 'speech port must match the factory')
    new_pins = read_json(original['bundle/assets/pins.json'])
    new_pins.update({'pecm30-md-loader.ko': documents['md']['module_sha256'],
                     'pecm30-md-runtime-test': digest(runtime)})
    require(read(directory / 'candidate/bundle/assets/pins.json') == canonical(new_pins), 'unexpected resource-owner runtime pins')
    expected_bundle = copy.deepcopy(read_json(original['bundle/bundle.json']))
    expected_bundle['installed_files'] = installed_pins(documents, original, cold_idle)
    expected_bundle['files'][RADIO] = digest(radio_script(original['bundle/' + RADIO], expected_bundle['installed_files']))
    for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test', 'pins.json'):
        identity = digest(canonical(new_pins)) if name == 'pins.json' else new_pins[name]
        expected_bundle['files']['assets/' + name] = identity
    expected_bundle['native_speech_qualification'] = {
        'policy': policy, 'catalog_sha256': documents['pool']['catalog_sha256'],
        'kernel_image_sha256': documents['boot-normal']['kernel_sha256']}
    require(canonical(bundle) == canonical(expected_bundle), 'speech bundle changed outside the declared qualification overlay')
    for name, content in source_files.items():
        if name not in ('bundle/bundle.json', 'bundle/' + RADIO, 'bundle/assets/pins.json', 'bundle/assets/pecm30-md-loader.ko',
                        'bundle/assets/pecm30-md-runtime-test') and not name.startswith('install/'):
            require(content == original[name], 'unrelated predecessor bundle asset changed')
    expected_names = {'prerequisite/apn/' + name for name in apn['files']} | {'prerequisite/apn/cold-package.json'}
    expected_names |= {'candidate/bundle/' + name for name in bundle['files']} | {'candidate/bundle/bundle.json'}
    expected_names |= {'candidate/install' + name for name in installed}
    expected_names |= {'provenance/' + name + '.json' for name in PINS}
    expected_names |= {'policy/' + name for name in CONFIG_PINS}
    expected_names |= {'boot/' + name + suffix for name in ('normal', 'masked') for suffix in ('.img', '.json')}
    require(set(actual) == expected_names, 'undeclared payload member')
    for name, identity in CONFIG_PINS.items():
        read(directory / 'policy' / name, identity)
    for name in ('normal', 'masked'):
        read(directory / 'boot' / (name + '.json'), PINS['boot-' + name][1])
        read(directory / 'boot' / (name + '.img'), documents['boot-' + name]['output_sha256'])
    return {'payload': expected, 'files': len(actual), 'verified': True, 'deployment_eligible': False}


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--output', type=Path)
    action.add_argument('--verify', type=Path)
    parser.add_argument('--expect-sha256')
    parser.add_argument('--cold-idle', action='store_true', help='Explicitly select the distinct offline idle-claim policy')
    arguments = parser.parse_args()
    if arguments.verify:
        require(arguments.expect_sha256 is not None, 'verification requires an external manifest SHA256')
        result = verify(arguments.verify, arguments.expect_sha256, arguments.cold_idle)
    else:
        require(arguments.expect_sha256 is None, 'unexpected verification identity in build mode')
        result = build(arguments.output, arguments.cold_idle)
    print(json.dumps(result, indent=2, sort_keys=True))
