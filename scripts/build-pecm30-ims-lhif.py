#!/usr/bin/env python3
"""Offline, reversible #304 v11 IMS delta. Never invokes a device or an installer."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-lhif-20261213'
EVIDENCE = ROOT / 'artifacts/pecm30-ims-lhif-20261213'
OLD = ROOT / 'out/pecm30-speech-cold-20261212/release-v11/payload'
SOURCE = 'c2eb2baba865d53deb28c7fbe0e810d4eae47575a9fd185581bbc4955fb34c3a'
HEAD = 'e4e8f34be9bf146623ef32d0f2ddbd299dc51a0d4530b272a84fefddc3ab81e7'
PAYLOAD = 'ca8280aa47eb15724dc822557425f29ab5bd5e91db8429932ebc86e7191bbf02'
MM = '307690bbc2dbc21703a7a566236c65422d7c78a13d2862f0f5d01688f6941551'
BASE = '/var/lib/pecm30-radio-startup/'
PLUGIN = '/usr/lib/ModemManager/libmm-plugin-pecm30.so'
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
SERIAL = 'PECM30TEST000001'
BOOT = '7ce477f5-b82d-49aa-812d-a1240796183d'
LOADER = 'assets/pecm30-md-loader.ko'
PINS = 'assets/pins.json'
AGENT = {'pecm30-ims-private.py': '761b42a40fad10ad8e6a2fc883032787dcd365091536addd6610acd4c5f05171',
         'pecm30-ims-netagent.py': '9bd0a8b77f8a691b0a95e6006ab447557cacfd1c5be319f3c5baebaf936241ba',
         'pecm30-netagent-codec.py': '4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147'}
DRIVERS = {
    'loader': ('pecm30-md-loader', '48903e26ea820d2919a515d78482d6028c07493355108496fe6078b8b300dab0',
               'edc7240f8ddf2b4e6593a32b83b8631b9fb8ec5067b5a005a5b4873a49f8fda4', 'pecm30-md-resource-owner'),
    'dpmaif': ('pecm30-dpmaif', '4c52226b3d08458249ff94b8a52bbfcc51e9001afd09fc8aa42d3ffd33e65494',
               '526d6d8f4f4b4e33eebe4d00d9f49d25383af765a26148ee4134cd88490dd6b7', ''),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(content):
    return hashlib.sha256(content).hexdigest()


def canonical(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def checked(path, expected):
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1 and not metadata.st_mode & 0o022,
            'unsafe input: ' + str(path))
    content = path.read_bytes()
    require(sha(content) == expected, 'input changed: ' + str(path))
    return content


def elf(content, kind):
    require(content[:6] == b'\x7fELF\x02\x01' and int.from_bytes(content[16:18], 'little') == kind and
            content[18:20] == b'\xb7\x00', 'not the expected AArch64 ELF kind')


def driver(role):
    name, expected, note, dependency = DRIVERS[role]
    path = WORK / 'src' / role / (name + '.ko')
    content = checked(path, expected)
    elf(content, 1)
    for key, value in (('name', name.replace('-', '_')), ('depends', dependency),
                       ('vermagic', KERNEL + ' SMP preempt mod_unload aarch64')):
        require(subprocess.check_output(['modinfo', '-F', key, path], text=True).strip() == value, 'module ' + key)
    with tempfile.TemporaryDirectory(dir=WORK) as directory:
        target = Path(directory) / 'note'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(target),
                        path, Path(directory) / 'copy'], check=True)
        checked(target, note)
    return content


def inputs():
    manifest = json.loads(checked(OLD / 'speech-payload.json', PAYLOAD))
    actual = checked(EVIDENCE / 'source-manifest.json', HEAD)
    records = json.loads(actual)
    bundle = json.loads(checked(OLD / 'candidate/bundle/bundle.json', SOURCE))
    require(bundle['serial'] == SERIAL and bundle['kernel_release'] == KERNEL and
            len(bundle['installed_files']) == 50 and len(bundle['files']) == 20 and len(records) == 73,
            'wrong starting installation')
    require(manifest['policy']['speech_port'] == 0 and not manifest['policy']['original_NV_writes'] and
            not manifest['policy']['ordinary_data'], 'not a passive source')
    for section, prefix, folder in (('files', BASE, 'bundle'), ('installed_files', '', 'install')):
        for name, expected in bundle[section].items():
            record = records[prefix + name]
            require(record['sha256'] == expected, 'live baseline diverged')
            path = OLD / 'candidate' / folder / name.lstrip('/')
            if path.exists():
                require(len(checked(path, expected)) == record['bytes'], 'source size mismatch')
    require(records[BASE + 'bundle.json']['sha256'] == SOURCE, 'different live bundle')
    plugin_meta = checked(WORK / 'mm-v3/source-manifest.json', MM)
    info = json.loads(plugin_meta)
    for name, expected in info['candidate_source'].items():
        checked(WORK / 'mm-v3' / name, expected)
    plugin = checked(WORK / 'mm-v3/libmm-plugin-pecm30.so', info['candidate_plugin_sha256'])
    elf(plugin, 3)
    require(not info['ims_configuration_enabled_by_default'] and not info['native_speech_transport_automatic_open'],
            'unexpected automatic activation')
    result = {'evidence/live.json': actual, 'evidence/mm.json': plugin_meta}
    for name, expected in AGENT.items():
        result['isolated/' + name] = checked(ROOT / 'scripts' / name, expected)
    result['isolated/pecm30-dpmaif.ko'] = driver('dpmaif')
    result['candidate/loader'] = driver('loader')
    result['candidate/plugin'] = plugin
    pins = json.loads(checked(OLD / 'candidate/bundle' / PINS, bundle['files'][PINS]))
    require(pins['pecm30-md-loader.ko'] == bundle['files'][LOADER], 'loader pin mismatch')
    pins['pecm30-md-loader.ko'] = sha(result['candidate/loader'])
    result['candidate/pins'] = canonical(pins)
    bundle['files'].update({PINS: sha(result['candidate/pins']), LOADER: sha(result['candidate/loader'])})
    bundle['installed_files'][PLUGIN] = sha(plugin)
    result['candidate/bundle'] = canonical(bundle)
    targets = {'loader': BASE + LOADER, 'plugin': PLUGIN, 'pins': BASE + PINS, 'bundle': BASE + 'bundle.json'}
    for key, target in targets.items():
        source = 'bundle/' + target[len(BASE):] if target.startswith(BASE) else 'install' + target
        require(records[target]['mode'] == '0o600', 'unexpected predecessor mode')
        result['rollback/' + key] = checked(OLD / 'candidate' / source, records[target]['sha256'])
        require(result['rollback/' + key] != result['candidate/' + key], 'empty file delta')
    result['delta.json'] = canonical(dict(schema='pecm30-ims-lhif-delta-v1', serial=SERIAL, kernel=KERNEL,
        source_boot=BOOT, source=SOURCE, candidate=sha(result['candidate/bundle']), predecessor=PAYLOAD,
        targets=targets, publish_last='bundle', isolated_autoload=False, cellular_tx=False, speech_port=0,
        original_nv_writes=False, cow_merge=False, installation_authorized=False,
        files={name: sha(content) for name, content in result.items()}))
    return result


def verify(directory, expected):
    require(stat.S_IMODE(directory.lstat().st_mode) == 0o700 and not directory.is_symlink(), 'unsafe package root')
    seen = set()
    for path in directory.rglob('*'):
        name = path.relative_to(directory).as_posix()
        metadata = path.lstat()
        if stat.S_ISDIR(metadata.st_mode):
            require(name in ('evidence', 'candidate', 'rollback', 'isolated') and stat.S_IMODE(metadata.st_mode) == 0o700,
                    'unexpected package directory')
            continue
        require(name in expected and stat.S_IMODE(metadata.st_mode) == 0o600, 'unexpected or unprotected file')
        checked(path, sha(expected[name]))
        seen.add(name)
    require(seen == set(expected), 'incomplete package')


def build(directory):
    os.umask(0o077)
    expected = inputs()
    require(directory.parent.resolve() == WORK.resolve(), 'use a new private output under WORK')
    directory.mkdir(mode=0o700)
    for name, content in expected.items():
        path = directory / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(content)
    verify(directory, expected)
    return expected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    arguments = parser.parse_args()
    if arguments.verify_only:
        expected = inputs()
        verify(arguments.directory, expected)
    else:
        expected = build(arguments.directory)
    print(json.dumps(dict(delta=sha(expected['delta.json']), candidate=sha(expected['candidate/bundle']),
                          files=len(expected), deployed=False), sort_keys=True))
