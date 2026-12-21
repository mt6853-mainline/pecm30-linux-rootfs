#!/usr/bin/env python3
"""Offline PECM30 LHIF-v1 to private RSRA candidate. No reboot or installation."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-ra-20261213'
EIF_WORK = ROOT / 'out/pecm30-ims-eif-20261213'
PREFIX_WORK = ROOT / 'out/pecm30-ims-prefix-20261213'
EVIDENCE = ROOT / 'artifacts/pecm30-ims-ra-20261213'
PARENT = ROOT / 'out/pecm30-ims-lhif-20261213/delta-v1'
PREVIOUS = 'b460fa21aedd7a7b8d557164f415890f089d2f7aa435ee3c09a2181d25155f4d'
BOOT = '65074539-a982-47d8-8dd3-911ba68700f0'
INVENTORY = 'd05dd05a68ecaa1e8627fc332bba6bd214a7c72be5a45ea10828fe9542411eb7'
METADATA = '1c5a3aa1b682189235224e43b5db8eeb4327e22bc365a0b43641408030939b75'
EIF_METADATA = 'd1a1db652bc15c17546b18ddc2d4e5b1a97b5dd583a64c2310b079dc183f1c11'
PREFIX_METADATA = '77de4de615a39279e36e6b3d21c59fc8ca1795abde56033e6db49ef6f0656d85'
PREFIX_DRIVER = 'b4d65cea977921bf8909ead6437942563acea6909cf4fc5210f77027210e8b32'
PREFIX_NOTE = '6b0315ee3bbbbb345b4ec82bb030b87cc5b5066db83d1597970fa2bc9cbbd20b'
DRIVER = 'e04cb186d7b8f57ec46b22c52592a86fe351a1ea477692eebffee45f691e30fc'
NOTE = 'caf65f046bf9f1e5621f43143b0068e92da88a96ea91dce86048c467bc1b2a21'
AGENTS = {'pecm30-ims-private.py': '6237e0e7926caa315125c67ef75c37e5c5afb65dc7619595cf4c59eb70d9b6c3',
          'pecm30-ims-netagent.py': '42256423b7b2f51a0c25c4070bccf7161310d5f605e532c002c64079a0b84702',
          'pecm30-netagent-codec.py': '4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147'}
EIF_AGENTS = {**AGENTS,
              'pecm30-ims-private.py': '3980c7417245559c30f573ff145f5410802e8bc1cdd78dd9e4b70fc0eae16eef',
              'pecm30-ims-netagent.py': 'f2ea3698ef92f2f8eaa1b8d31611e9cc239cd557974da95953758f7270526bba'}
PREFIX_AGENTS = {**AGENTS,
                 'pecm30-ims-private.py': '67ea8abcd8767649bb7fead5c32fc19a369bd538e0a03b9efd428fcbe197ab9b',
                 'pecm30-ims-netagent.py': '49a75a6dfc0960ce2c857d256f178c0995266cc308430f026e9f2e3a65fe931f'}
SUPPORT = ROOT / 'scripts/build-pecm30-ims-lhif.py'
if hashlib.sha256(SUPPORT.read_bytes()).hexdigest() != '696f8c16f3db1be6b8a94b480ac3780cf64d577721161f52da50f98460fb2372':
    raise ValueError('packaging helpers changed')
TOOLS = runpy.run_path(str(SUPPORT))
checked, require, sha, canonical = (TOOLS[key] for key in ('checked', 'require', 'sha', 'canonical'))


def inputs(*, eif=False, prefix=False):
    require(not (eif and prefix), 'choose one pinned revision')
    candidate, info_sha, agents = ((PREFIX_WORK, PREFIX_METADATA, PREFIX_AGENTS) if prefix else
                                   (EIF_WORK, EIF_METADATA, EIF_AGENTS) if eif else (WORK, METADATA, AGENTS))
    parent = json.loads(checked(PARENT / 'delta.json', PREVIOUS))
    inventory = checked(EVIDENCE / 'inventory.json', INVENTORY)
    observed = json.loads(inventory)
    records = json.loads(checked(PARENT / 'evidence/live.json', parent['files']['evidence/live.json']))
    for key, name in parent['targets'].items():
        digest = parent['files']['candidate/' + key]
        content = checked(PARENT / 'candidate' / key, digest)
        records[name].update(sha256=digest, bytes=len(content))
    head = canonical(dict(boot='7c5afb9c-8c2a-4feb-ae42-a8a6f1fbb1b2', bundle=parent['candidate'], delta=PREVIOUS))
    records['/var/lib/pecm30-ims-cold-upgrades/lhif-active.json'] = dict(sha256=sha(head), bytes=len(head), mode='0o600')
    require(records == observed and len(records) == 74, 'not the deployed LHIF v1 installation')
    metadata = checked(candidate / 'mm-v1/source-manifest.json', info_sha)
    info = json.loads(metadata)
    require(not info['ims_configuration_enabled_by_default'] and not info['native_speech_transport_automatic_open'],
            'activation must remain manual')
    for name, digest in info['candidate_source'].items():
        checked(candidate / 'mm-v1' / name, digest)
    plugin = checked(candidate / 'mm-v1/libmm-plugin-pecm30.so', info['candidate_plugin_sha256'])
    TOOLS['elf'](plugin, 3)
    module = (PREFIX_WORK if prefix else WORK) / 'src/dpmaif/pecm30-dpmaif.ko'
    driver = checked(module, PREFIX_DRIVER if prefix else DRIVER)
    TOOLS['elf'](driver, 1)
    for key, value in (('name', 'pecm30_dpmaif'), ('depends', ''),
                       ('vermagic', parent['kernel'] + ' SMP preempt mod_unload aarch64')):
        require(subprocess.check_output(['modinfo', '-F', key, module], text=True).strip() == value, 'wrong module ' + key)
    with tempfile.TemporaryDirectory(dir=WORK) as directory:
        note = Path(directory) / 'build-id'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(note),
                        module, Path(directory) / 'copy'], check=True)
        checked(note, PREFIX_NOTE if prefix else NOTE)
    result = {'evidence/live.json': inventory, 'evidence/mm.json': metadata,
              'isolated/pecm30-dpmaif.ko': driver, 'candidate/plugin': plugin}
    for name, digest in agents.items():
        result['isolated/' + name] = checked(candidate / 'frozen' / name, digest)
    targets = {key: parent['targets'][key] for key in ('plugin', 'bundle')}
    for key, name in targets.items():
        result['rollback/' + key] = checked(PARENT / 'candidate' / key, records[name]['sha256'])
    bundle = json.loads(result['rollback/bundle'])
    require(parent['candidate'] == sha(result['rollback/bundle']) and
            bundle['installed_files'][targets['plugin']] == sha(result['rollback/plugin']) != sha(plugin), 'rollback mismatch')
    bundle['installed_files'][targets['plugin']] = sha(plugin)
    result['candidate/bundle'] = canonical(bundle)
    result['delta.json'] = canonical(dict(schema='pecm30-ims-rsra-delta-v1', serial=parent['serial'], kernel=parent['kernel'],
        source_boot=BOOT, source=parent['candidate'], candidate=sha(result['candidate/bundle']), predecessor=PREVIOUS,
        targets=targets, publish_last='bundle', isolated_autoload=False, cellular_tx=False, speech_port=0,
        original_nv_writes=False, cow_merge=False, installation_authorized=False,
        files={name: sha(content) for name, content in result.items()}))
    return result


def build(directory, verify_only, *, eif=False, prefix=False):
    os.umask(0o077)
    expected = inputs(eif=eif, prefix=prefix)
    if not verify_only:
        require(directory.parent.resolve() == (PREFIX_WORK if prefix else EIF_WORK if eif else WORK).resolve(),
                'use dedicated output directory')
        directory.mkdir(mode=0o700)
        for name, content in expected.items():
            path = directory / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(content)
    TOOLS['verify'](directory, expected)
    return dict(delta=sha(expected['delta.json']), candidate=sha(expected['candidate/bundle']), files=len(expected), deployed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    revision = parser.add_mutually_exclusive_group()
    revision.add_argument('--eif', action='store_true', help='use the pinned extended interface revision')
    revision.add_argument('--prefix', action='store_true', help='use the pinned opt-in RA prefix revision')
    options = parser.parse_args()
    print(json.dumps(build(options.directory, options.verify_only, eif=options.eif, prefix=options.prefix), sort_keys=True))
