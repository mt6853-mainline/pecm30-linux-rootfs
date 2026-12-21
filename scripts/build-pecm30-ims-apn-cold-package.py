#!/usr/bin/env python3
"""Build an offline paired IMS APN release with a non-reverting NV-protection floor."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'out/pecm30-ims-v24-cold-20261211/window-v1/cold-package'
NATIVE = ROOT / 'out/pecm30-ims-apn-shared-20261212/candidate-v2'
OUTPUT = ROOT / 'out/pecm30-ims-apn-cold-20261212'
CORE_INPUT = '756022d544a504f7c3395872bbc37022389fc500a795e817adab4f183f4947fb'
INSTALLER_INPUT = 'eb6b4d7aab1401b7e68945d7c8ea8f44bb910e382cfff8e715a07f329697da24'
STAGE_INPUT = 'bdeb1d559ede2fa12acdf00e35d36488bf98e06db89bdc520ffa79efa3b458b4'
STAGE_BASE = '99d139644f615aec205cff04df9d3eaac120c9fe111f0ac78fe28b6aa2fe0261'


def digest(content):
    return hashlib.sha256(content).hexdigest()


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('pinned APN controller derivation site changed: ' + before)
    return source.replace(before, after)


def derive_core(content):
    if digest(content) != CORE_INPUT:
        raise ValueError('pinned filesystem primitives changed before derivation')
    source = replace_once(content.decode(), 'class FileTransaction:\n',
                          "class FileTransaction:\n    bundle_updates = ('pecm30-radio-boot.py', 'bundle.json')\n")
    return replace_once(source, "for name in ('pecm30-radio-boot.py', 'bundle.json'):",
                         'for name in self.bundle_updates:').encode()


def derive_stage(accepted, maintained):
    if digest(accepted) != STAGE_BASE or digest(maintained) != STAGE_INPUT:
        raise ValueError('pinned resource-owner startup or maintained NV guard changed')
    donor = maintained.decode()
    constants = donor[donor.index('NV_PARTITIONS = '):donor.index('\nMODULES = ') + 1]
    function = donor[donor.index('def protect_nv_partitions('):donor.index('def run_runtime(')]
    source = replace_once(accepted.decode(), 'import argparse\n',
                           'import argparse\nimport array\nfrom contextlib import ExitStack\nimport fcntl\n')
    source = replace_once(source, '\nMODULES = ', '\n' + constants + 'MODULES = ')
    source = replace_once(source, 'def run_runtime(', function + 'def run_runtime(')
    source = replace_once(source, '    try:\n        brom = BROM.probe(',
                           '    try:\n        result["original_nv_readonly"] = protect_nv_partitions(boot_id)\n'
                           '        brom = BROM.probe(')
    source = replace_once(source, '"pinned pack", "once-only BROM",',
                           '"pinned pack", "original NV block read-only", "once-only BROM",')
    compile(source, 'pecm30-md-stage-start.py', 'exec')
    return source.encode()


def derive_installer(content):
    if digest(content) != INSTALLER_INPUT:
        raise ValueError('pinned cold installer changed before derivation')
    source = replace_once(content.decode(), 'import stat\n', 'import stat\nimport sys\nsys.dont_write_bytecode = True\n')
    source = replace_once(source, "root=Path('/'), run=command, kernel=None):",
                           "root=Path('/'), run=command, kernel=None, protect_nv=None):")
    source = replace_once(source,
                           "if any((root / 'run' / name).exists() for name in ('pecm30-ims-control', 'pecm30-ims-notification', 'pecm30-ereg', 'pecm30-gsm-mux')):",
                           "if any((root / 'run' / name).exists() or (root / 'run' / name).is_symlink() for name in "
                           "('pecm30-apn', 'pecm30-ims-control', 'pecm30-ims-notification', 'pecm30-ereg', 'pecm30-gsm-mux')):")
    source = replace_once(source, "    return {'boot': boot, 'source_boot': reference['boot'],",
                           "    if protect_nv is None:\n"
                           "        raise ValueError('Original NV protection callback is required before installation')\n"
                           "    nv = protect_nv(boot)\n"
                           "    if (set(nv) != {'nvram', 'nvdata', 'nvcfg', 'protect1', 'protect2'} or\n"
                           "            any(value.get('block_readonly') is not True for value in nv.values())):\n"
                           "        raise ValueError('All five original NV blocks must be protected')\n"
                           "    return {'original_nv_readonly': nv, 'boot': boot, 'source_boot': reference['boot'],")
    source = replace_once(source, 'guard = guard or (lambda: inactive_boot(reference, expected))',
                           'guard = guard or (lambda: inactive_boot(reference, expected, protect_nv=release.protect_original_nv))')
    source = replace_once(source, '            except BaseException:\n                guard()\n                transaction.restore()',
                           '            except BaseException:\n                if not getattr(transaction, "rollback_allowed", True):\n'
                           '                    raise\n                guard()\n                transaction.restore()')
    source = replace_once(source, 'def main(argv=None):', '''def ensure_nv_floor(release, expected, state, boot, root=Path('/'), guard=None):
    core = release.CORE
    floor_state = state.with_name(str(uuid.uuid5(uuid.NAMESPACE_URL, "pecm30-nv-floor:" + expected + ":" + state.name)))
    package = release.verify_package(SOURCE, expected)
    base = root / core.BASE.lstrip('/')
    if not floor_state.exists() and core.digest(base / 'bundle.json') == package['baseline']:
        floor = core.read_json(SOURCE / 'accepted-bundle.json')
        core.verify_tree(base, floor['files'])
        core.verify_tree(root, floor['installed_files'])
        return
    transaction = release.NvFloorTransaction(SOURCE / 'nv-floor', expected, floor_state, root=root)
    operate(release, transaction, boot, guard=guard)


def main(argv=None):''')
    source = replace_once(source, 'runtime = inactive_boot(reference, arguments.expect_boot_id)',
                           'runtime = inactive_boot(reference, arguments.expect_boot_id, protect_nv=release.protect_original_nv)')
    source = replace_once(source, '    transaction = release.ColdFileTransaction(SOURCE, arguments.expect_package_sha256, state)',
                           '    if not arguments.rollback and not state.exists():\n'
                           '        ensure_nv_floor(release, arguments.expect_package_sha256, state, arguments.expect_boot_id)\n'
                           '    transaction = release.ColdFileTransaction(SOURCE, arguments.expect_package_sha256, state)')
    source = replace_once(source, "'requires_ordered_cold_startup': True}",
                           "'requires_ordered_cold_startup': True, 'NV_protection_floor_retained': True}")
    compile(source, 'install-pecm30-ims-cold.py', 'exec')
    return source.encode()


def protected(path, missing=False):
    for component in (*reversed(path.parents), path):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('unprotected APN build path: ' + str(component))
        if stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1:
            raise ValueError('APN build input has multiple links')


def prepare_controls():
    inputs = {}
    for name in ('pecm30-ims-release.py', 'install-pecm30-ims-cold.py', 'pecm30-ims-apn-cold-release.py'):
        path = ROOT / 'scripts' / name
        protected(path)
        inputs[name] = path.read_bytes()
    outputs = {'pecm30-ims-release.py': derive_core(inputs['pecm30-ims-release.py']),
               'install-pecm30-ims-cold.py': derive_installer(inputs['install-pecm30-ims-cold.py']),
               'pecm30-ims-cold-release.py': inputs['pecm30-ims-apn-cold-release.py']}
    identity = digest(b''.join(outputs[name] for name in sorted(outputs)))
    controls = OUTPUT / ('controls-' + identity[:16])
    protected(controls, missing=True)
    controls.mkdir(mode=0o700, parents=True, exist_ok=True)
    if set(path.name for path in controls.iterdir()) - set(outputs):
        raise ValueError('unexpected control output; no automatic cleanup')
    for name, content in outputs.items():
        path = controls / name
        protected(path, missing=True)
        if path.exists():
            if path.read_bytes() != content:
                raise ValueError('generated APN control changed; never overwrite')
        else:
            with path.open('xb') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
    return controls


def release():
    controls = prepare_controls()
    path = controls / 'pecm30-ims-cold-release.py'
    specification = importlib.util.spec_from_file_location('ims_apn_pair_release', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def build(destination, handoff):
    controller = release()
    core = controller.CORE
    if core.digest(BASE / 'cold-package.json') != controller.OLD_PACKAGE:
        raise ValueError('accepted v24 package identity changed')
    predecessor = core.read_json(BASE / 'cold-package.json')
    core.verify_tree(BASE, predecessor['files'])
    if core.digest(BASE / 'bundle/bundle.json') != controller.BASELINE:
        raise ValueError('accepted v24 bundle changed')
    reference = controller.read_handoff(Path(handoff))
    if core.digest(NATIVE / 'source-manifest.json') != controller.NATIVE_MANIFEST:
        raise ValueError('only the pinned shared APN core candidate may be packaged')
    native = core.read_json(NATIVE / 'source-manifest.json')
    core.verify_tree(NATIVE, native['candidate_source'])
    if (core.digest(NATIVE / 'libmm-plugin-pecm30.so') != controller.NEW_PLUGIN or
            core.digest(NATIVE / 'pecm30-cellular-mm-worker.py') != controller.NEW_WORKER or
            core.digest(ROOT / 'scripts/pecm30-md-stage-start.py') != STAGE_INPUT):
        raise ValueError('paired plugin/worker or NV startup guard changed')
    stage_content = derive_stage((BASE / 'bundle/assets/pecm30-md-stage-start.py').read_bytes(),
                                 (ROOT / 'scripts/pecm30-md-stage-start.py').read_bytes())
    if digest(stage_content) != controller.STAGE_SHA256:
        raise ValueError('resource-owner NV integration differs from the approved startup source')
    destination = Path(destination).absolute()
    if '..' in destination.parts:
        raise ValueError('noncanonical paired package destination')
    destination.relative_to(OUTPUT)
    if destination == OUTPUT or destination.exists() or destination.is_symlink():
        raise ValueError('paired package requires a new output directory')
    protected(destination, missing=True)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    shutil.copytree(BASE / 'bundle', destination / 'nv-floor/bundle')
    shutil.copytree(BASE / 'install', destination / 'install')
    old = core.read_json(BASE / 'bundle/bundle.json')
    core.atomic_bytes(destination / 'nv-floor/accepted-bundle.json', (BASE / 'bundle/bundle.json').read_bytes())
    core.atomic_bytes(destination / 'predecessor-pins.json', (BASE / 'bundle/assets/pins.json').read_bytes())
    stage = destination / 'nv-floor/bundle/assets/pecm30-md-stage-start.py'
    core.atomic_bytes(stage, stage_content)
    pins = core.read_json(BASE / 'bundle/assets/pins.json')
    pins['pecm30-md-stage-start.py'] = controller.STAGE_SHA256
    core.save(destination / 'nv-floor/bundle/assets/pins.json', pins)
    floor = controller.floor_manifest(old, core.digest(destination / 'nv-floor/bundle/assets/pins.json'))
    core.save(destination / 'nv-floor/bundle/bundle.json', floor)
    core.atomic_bytes(destination / 'accepted-bundle.json', (destination / 'nv-floor/bundle/bundle.json').read_bytes())
    shutil.copytree(destination / 'nv-floor/bundle', destination / 'bundle')
    replacements = {core.PLUGIN: ('libmm-plugin-pecm30.so', controller.NEW_PLUGIN),
                    controller.WORKER: ('pecm30-cellular-mm-worker.py', controller.NEW_WORKER)}
    for target, (filename, expected) in replacements.items():
        core.atomic_bytes(destination / 'install' / target.lstrip('/'), (NATIVE / filename).read_bytes(),
                          0o644 if target == controller.WORKER else 0o600)
    candidate = json.loads(json.dumps(floor))
    candidate['installed_files'].update({name: value for name, (_, value) in replacements.items()})
    candidate['ims_shared_apn'] = controller.APN
    core.save(destination / 'bundle/bundle.json', candidate)
    for source, name in ((BASE / 'cold-package.json', 'predecessor-cold-package.json'),
                         (NATIVE / 'source-manifest.json', 'native-source-manifest.json'),
                         (Path(handoff), 'handoff.json'), (Path(handoff), 'nv-floor/handoff.json')):
        core.atomic_bytes(destination / name, source.read_bytes())
    if controller.read_handoff(destination / 'handoff.json') != reference:
        raise ValueError('explicit handoff changed while copying')
    for name in controller.CONTROL_FILES:
        core.atomic_bytes(destination / name, (controller.SOURCE / name).read_bytes())
    package = {'version': 1, 'kind': 'pecm30-ims-shared-apn-cold-files', 'serial': core.SERIAL,
               'original_baseline': controller.BASELINE, 'baseline': core.digest(destination / 'accepted-bundle.json'),
               'predecessor_package': controller.OLD_PACKAGE, 'native_manifest': controller.NATIVE_MANIFEST,
               'native_policy': controller.NATIVE_POLICY, 'protection': controller.PROTECTION, 'apn': controller.APN,
               'candidate': core.digest(destination / 'bundle/bundle.json'),
               'old_installed': {core.PLUGIN: controller.OLD_PLUGIN, controller.WORKER: controller.OLD_WORKER},
               'installed': {name: value for name, (_, value) in replacements.items()},
               'files': {str(path.relative_to(destination)): core.digest(path)
                         for path in sorted(destination.rglob('*')) if path.is_file()}}
    core.save(destination / 'cold-package.json', package)
    expected = core.digest(destination / 'cold-package.json')
    controller.verify_package(destination, expected)
    core.atomic_bytes(destination / 'SHA256SUMS', ''.join(f'{core.digest(path)}  {path.relative_to(destination)}\n'
                      for path in sorted(destination.rglob('*')) if path.is_file()).encode())
    return {'package': expected, 'bundle': package['candidate'], 'protected_baseline': package['baseline'],
            'plugin': controller.NEW_PLUGIN, 'worker': controller.NEW_WORKER,
            'hardware_access': False, 'live_deployment': False, 'IMS_registered': False,
            'rollback_retains_NV_protection': True, 'requires_new_maintenance_window': True}


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--handoff', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.handoff), indent=2, sort_keys=True))
