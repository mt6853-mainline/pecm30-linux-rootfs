#!/usr/bin/env python3
"""Derive a pinned, plugin-only v23-to-v24 cold package without changing old releases."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'out/pecm30-ims-v24-cold-20261211'
CONTROLS = OUTPUT / 'controls-v1'
INPUTS = {
    'build-pecm30-ims-v23-cold-package.py': '63f4b01c5d2d6b1e605ea31e356069a640366127bf365e51b855ed9e396d7bc3',
    'pecm30-ims-v23-cold-release.py': '3015f75bb3ff5184d6375d3384854273a1f68ff052dfe36a3f5a98be5a7d32d9',
    'test-pecm30-ims-v23-cold-package.py': 'f08768bbe3aa472f31ded137ef52171ca990dde9ba9cee7de80e811167e7e510',
    'pecm30-ims-release.py': '756022d544a504f7c3395872bbc37022389fc500a795e817adab4f183f4947fb',
}
POLICY = {
    'ims_configuration_inspection_readonly': True,
    'ims_configuration_inspection_keys': ['report_eimsreginfo_urc'],
    'ims_configuration_inspection_one_attempt_per_owner': True,
    'ims_configuration_inspection_live_validated': False,
    'ims_sms_policy_inspection_readonly': True,
    'ims_sms_policy_inspection_key': 'ipol_ims_no_voice_sup_sms_enable',
    'ims_sms_policy_inspection_async_result_required': True,
    'ims_sms_policy_inspection_live_validated': False,
}


def digest(content):
    return hashlib.sha256(content).hexdigest()


def protected(path, missing=False):
    for component in (*reversed(path.parents), path):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('unprotected derivation path: ' + str(component))


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('pinned derivation site changed: ' + before)
    return source.replace(before, after)


def versions(source):
    if 'NEXT_RELEASE_SENTINEL' in source:
        raise ValueError('reserved derivation marker in source')
    return source.replace('v23', 'NEXT_RELEASE_SENTINEL').replace('v22', 'v23').replace('NEXT_RELEASE_SENTINEL', 'v24')


def derive(inputs):
    if set(inputs) != set(INPUTS) or any(digest(inputs[name]) != expected for name, expected in INPUTS.items()):
        raise ValueError('pinned derivation input changed before any execution')
    adapter = versions(inputs['pecm30-ims-v23-cold-release.py'].decode())
    constants = {
        'BASELINE': ('c6b65b40ef0854ac94e70971459b93ea88f52eb056a1df264e95c19cd5d5521b',
                     '70c0ab7f110c27165cd0f550e03b7819690e36b93212b0dcd2de020aed26f2f3'),
        'OLD_PACKAGE': ('d26dadc674fc61b619e579c49ee9639d1bede6fee9d40c36b8c27e0a4786295e',
                        '84a513079eabf6375f4446b73d173f7a6834d3324c0a277018b1a7ae809335bc'),
        'NATIVE_MANIFEST': ('c220ff5ccb3564e50b8ec521324a76c0ecde8fb1c80ae77042e3c90c24a376cb',
                            '9af3aa1825f16e4f76ab56cf386f85d88e68c1206e6547570a1099247fede3b5'),
        'OLD_PLUGIN': ('b381a58f8ea0fb7dca38972202103f0213de3ccb8d87ad203dba38b521752524',
                       'e38b56691af20e5a7ca77095640ce1c2a02f65f4be4eaa6e45c7895ca79db7b4'),
        'OLD_MUX': ('70f76a64c0e9f6e77b6f371fb3055eb0bb893a9b05dfa1a7be69f767eb75ae24',
                    '537b01077fe82e331868995f188079e51ce1692b8fa2754056522d0e89c64128'),
        'NEW_PLUGIN': ('e38b56691af20e5a7ca77095640ce1c2a02f65f4be4eaa6e45c7895ca79db7b4',
                       '7fe2a63b8b73da8db0c4bfc0092a7ebf752168b072bb59d78d42f2b527ce64a6'),
        'OLD_BOOT': ('a2832972-51ed-4611-a5be-5026f82273eb', '39ad9d3c-25d4-4e71-af72-12ec3bbe0693'),
    }
    for name, (before, after) in constants.items():
        adapter = replace_once(adapter, f"{name} = '{before}'", f"{name} = '{after}'")
    adapter = replace_once(adapter, "('MM', 4371), ('MUX', 2684)", "('MM', 2728), ('MUX', 2691)")
    adapter = replace_once(adapter, "package['kind'] != 'pecm30-ims-cold-files'",
                           "package['kind'] != 'pecm30-ims-v23-cold-files'")
    policies = ''.join(f'    {name!r}: {value!r},\n' for name, value in POLICY.items())
    adapter = replace_once(adapter, "    'hardware_access': False,\n    'live_deployment': False,",
                           policies + "    'hardware_access': False,\n    'live_deployment': False,")
    builder = versions(inputs['build-pecm30-ims-v23-cold-package.py'].decode())
    builder = replace_once(builder, 'Path(__file__).resolve().parents[1]', 'Path(__file__).resolve().parents[3]')
    builder = replace_once(builder, "BASE = ROOT / 'out/pecm30-ims-cold-package-20261211/staging-v2'",
                           "BASE = ROOT / 'out/pecm30-ims-v23-cold-20261211/evidence-staging-v1'")
    builder = replace_once(builder, "NATIVE = ROOT / 'out/pecm30-ims-policy-20261211/mm-candidate-v2'",
                           "NATIVE = ROOT / 'out/pecm30-ims-engine-lifecycle-20261211/mm-candidate-v2'")
    builder = builder.replace("ROOT / 'scripts/pecm30-ims-v24-cold-release.py'",
                              "Path(__file__).with_name('pecm30-ims-cold-release.py')")
    if builder.count("Path(__file__).with_name('pecm30-ims-cold-release.py')") != 2:
        raise ValueError('both generated builder dependency sites must be bound locally')
    tests = versions(inputs['test-pecm30-ims-v23-cold-package.py'].decode())
    tests = replace_once(tests, 'Path(__file__).resolve().parents[1]', 'Path(__file__).resolve().parents[3]')
    tests = replace_once(tests, "BUILD = load(ROOT / 'scripts/build-pecm30-ims-v24-cold-package.py')",
                         "BUILD = load(Path(__file__).with_name('build-pecm30-ims-v24-cold-package.py'))")
    tests = tests.replace('4371', '2728').replace('2684', '2691')
    tests = replace_once(tests, 'self.assertEqual(changed, {CORE.PLUGIN, RELEASE.MUX})',
                         'self.assertEqual(changed, {CORE.PLUGIN})')
    tests = replace_once(tests, "('mux', RELEASE.NEW_MUX)", "('mux', '0' * 64)")
    tests = replace_once(tests, "ROOT / 'scripts/pecm30-ims-v24-cold-release.py'",
                         "Path(__file__).with_name('pecm30-ims-cold-release.py')")
    outputs = {'pecm30-ims-release.py': inputs['pecm30-ims-release.py'],
               'pecm30-ims-cold-release.py': adapter.encode(),
               'build-pecm30-ims-v24-cold-package.py': builder.encode(),
               'test-pecm30-ims-v24-cold-package.py': tests.encode()}
    for name, content in outputs.items():
        compile(content, name, 'exec')
    return outputs


def prepare():
    inputs = {}
    for name, expected in INPUTS.items():
        path = ROOT / 'scripts' / name
        protected(path)
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError('derivation input must be a unique regular file')
        inputs[name] = path.read_bytes()
        if digest(inputs[name]) != expected:
            raise ValueError('pinned derivation input changed: ' + name)
    outputs = derive(inputs)
    manifest = {'version': 1, 'inputs': INPUTS, 'outputs': {name: digest(content) for name, content in outputs.items()},
                'policy': POLICY, 'hardware_access': False, 'deployed': False, 'activation': 'explicit-only'}
    outputs['derivation.json'] = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
    protected(CONTROLS, missing=True)
    OUTPUT.mkdir(mode=0o700, exist_ok=True)
    CONTROLS.mkdir(mode=0o700, exist_ok=True)
    if set(path.name for path in CONTROLS.iterdir()) - set(outputs):
        raise ValueError('unexpected generated control file; no automatic cleanup')
    for name, content in outputs.items():
        path = CONTROLS / name
        protected(path, missing=True)
        if path.exists():
            metadata = path.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or path.read_bytes() != content:
                raise ValueError('generated controller changed; never overwrite it: ' + name)
        else:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
    return manifest


def generated_builder():
    prepare()
    path = CONTROLS / 'build-pecm30-ims-v24-cold-package.py'
    specification = importlib.util.spec_from_file_location('ims_v24_cold_builder', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--handoff', type=Path)
    arguments = parser.parse_args()
    if arguments.prepare_only:
        if arguments.output or arguments.handoff:
            parser.error('--prepare-only cannot build a package')
        print(json.dumps(prepare(), indent=2, sort_keys=True))
    else:
        if not arguments.output or not arguments.handoff:
            parser.error('--output and --handoff are required')
        print(json.dumps(generated_builder().build(arguments.output, arguments.handoff), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
