#!/usr/bin/env python3
"""Prepare the passive incoming-call revision for the isolated #305 installer."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-incoming-20261213'
BOUNDARY = ROOT / 'out/pecm30-ims-boundary-20261213'
OVERLAP = ROOT / 'out/pecm30-ims-overlap-20261213'
IID = ROOT / 'out/pecm30-ims-iid-20261213'
ACCESS = ROOT / 'out/pecm30-ims-access-20261213'
RENEW = ROOT / 'out/pecm30-ims-renew-20261213'
OFFER = ROOT / 'out/pecm30-ims-offer-20261213'
REBIND = ROOT / 'out/pecm30-ims-rebind-20261213'
SERVICE_SET = ROOT / 'out/pecm30-ims-services-20261213'
NDOPT = ROOT / 'out/pecm30-ims-ndopt-20261213'
SMSGATE = ROOT / 'out/pecm30-ims-smsgate-20261213'
VOICEARM = ROOT / 'out/pecm30-ims-voicearm-20261213'
PREFIXGATE = ROOT / 'out/pecm30-ims-prefixgate-20261213'
JACK = ROOT / 'out/pecm30-ims-jack-20261213'
DETACH = ROOT / 'out/pecm30-ims-detach-20261213'
INFINITE = ROOT / 'out/pecm30-ims-infinite-20261213'
EARLYBIND = ROOT / 'out/pecm30-ims-earlybind-20261213'
WITHDRAW = ROOT / 'out/pecm30-ims-withdraw-20261213'
BUILDER = ROOT / 'scripts/build-pecm30-ims-route.py'
if hashlib.sha256(BUILDER.read_bytes()).hexdigest() != '58658a3eb789428ff309d3bec98f48656916c37513d141128615e4f9a8706cc1':
    raise ValueError('unexpected route predecessor')
ROUTE = runpy.run_path(str(BUILDER))
checked, require, sha, canonical, once = (ROUTE[key] for key in ('checked', 'require', 'sha', 'canonical', 'once'))
PREVIOUS = '4eb0c76d2dfd04df0450f4e4a1eabfaa22f697c406f8ae10042cfe4b368f8ddd'
INCOMING = 'bbbb6ba8d16c9af25977eff373628564d73e2773f6930337f9aa0e9510d62bdf'
PROPERTY = 'c4cb5cd9c653bda75f5207bed960687bc51ac61f9b8e6c1b4729dfabb9c2a494'
SERVICES = '528f5acb000a1d4615754a40a441bf49fb39f45c6cb6814c9965925fe7caff9a'
INTERLEAVED = '18b99df3e995b9f82ed228f72a1e5e73275591d18943812e95d44b4b76fe4426'
INHERITED = '5f53e9f843c3e4e04db6df8160fc5630b5234ef06e0bbc7fa27b8851dd76d3b5'
REPORTED = '16aa5cd699a4f02facc007246dd0f45b57a701ea38339bd26c2e82b2c29dc7e0'
RENEWED = '612efb48a66dc994f7769f7d4ab164b062f6fdc4e9e646a5367baf0a6945d34e'
OFFERED = '96bf1459eb59f786274c4106af8e756f285eb0c570c572ca1e42f88a68533c51'
REBOUND = '48cdbc7f140fbcf56aff9f0c942d50dbddf220c881f273c2e381a54b601eabbe'
SERVICE_REVISION = '1b36c294650c2adc58d0937bdbc635c63246e8bec15e9e75b17f4f4de0b14d50'
NDOPT_REVISION = 'c9a7681c13d2d41db7cbb0e705f32d76463726f2a9793e0e787c77b47d87b1fe'
SMSGATE_REVISION = '38c0abcd852717d3f030108139e50b3830f1156880a2cdd94a08a0e6322b099a'
VOICEARM_REVISION = '194e69ac0ad061fb938bfa8a41e8632c2aa1b844c3ae79bf8de1319b7eb15988'
PREFIXGATE_REVISION = '457b0088ffc75c00fd4cef9c676e0b2cf3832af6726aff099bb67234a29f0dd0'
JACK_REVISION = '1f018a3b8183dbd5324ff2f405a26eff12d37d3d9003ee6b069eaf036ce63990'
DETACH_REVISION = 'ee9575a3da8867bffd139acd2aa4a7e936f3197b66d427be27f869f735e7110c'
INFINITE_REVISION = 'd839d21d57719c9c88cfa08e8b4e01d7f84298db249914b1f62afb32ef0e4759'
INFINITE_MODULE = ('488dd26613971ff1836e383993dc07467bb271bcfe4f4613f43271e35b158015',
                   'ab4e7cfb91591b8fffe73be0eb45a4e2ec3ef41a375be94523c3d02a4815989b')
RENEW_MODULE = ('bf258ddd9b2472a6572965ef62e611121cc1705c92285484a64ae605f8acbe11',
                'f1813624bfdcc6b0ed60ab6651f4485fe477facd4e4ccb17b5546aa5e8e410dc')
NDOPT_MODULE = ('a5da6c71ec80571661db47ff82fd8e094c468c25c405d3eb36dd80c7e4ad3584',
                '0aa60d8b32ff8c2f0522fc06dbe4b1a4ad448f618358de4e4c25a84dcba2a090')
IID_PRIVATE = '49860c61faf7afbe6ae7d790db6c201c236d87328772a4536fe6b20b1d654953'
RENEW_PRIVATE = '592718c7f8126fb25857c8f9b63e18e8e23355be3df5d3bb8faf48c966b370e8'


def iid_helpers(files):
    name = 'pecm30-ims-private.py'
    watch = ROUTE['WATCH']
    original = checked(watch['WORK'] / 'frozen' / name, watch['HELPER'])
    current = checked(IID / 'frozen' / name, IID_PRIVATE)
    pinned = files['isolated/' + name]
    boundary = b'def receive(peer):'
    require(original[:original.index(boundary)] == current[:current.index(boundary)], 'changed DMA guard')
    helper = pinned[:pinned.index(boundary)] + current[current.index(boundary):]
    require(sha(files['isolated/pecm30-dpmaif.ko']).encode() in helper and b'ims_stop_enabled' in helper,
            'missing DMA or loader pins')
    compile(helper, name, 'exec')
    files['isolated/' + name] = helper
    name = 'pecm30-ims-netagent.py'
    agent = checked(IID / 'frozen' / name, 'f0d939b5d85891f0ad3a20de0021ff2f2bcaa226ac303ba1c0c5aeabd103089b')
    compile(agent, name, 'exec')
    files['isolated/' + name] = agent


def checked_dpmaif(directory, digest, note):
    tools = ROUTE['WATCH']['PARK']['TOOLS']
    module = directory / 'src/dpmaif/pecm30-dpmaif.ko'
    content = checked(module, digest)
    tools['elf'](content, 1)
    for field, value in (('name', 'pecm30_dpmaif'), ('depends', ''),
                         ('vermagic', tools['KERNEL'] + ' SMP preempt mod_unload aarch64')):
        require(subprocess.check_output(['modinfo', '-F', field, module], text=True).strip() == value, field)
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        target = Path(scratch) / 'note'
        subprocess.run(['aarch64-linux-gnu-objcopy', '--dump-section', '.note.gnu.build-id=' + str(target),
                        module, Path(scratch) / 'copy'], check=True)
        checked(target, note)
    return content


def replace_dpmaif(files, directory, old_pins, new_pins, helper):
    park = ROUTE['WATCH']['PARK']
    files['isolated/pecm30-dpmaif.ko'] = checked_dpmaif(directory, *new_pins)
    for old, new in zip(old_pins, new_pins, strict=True):
        helper = once(helper, old.encode(), new.encode())
    require(park['MODULES']['loader'][1].encode() in helper and b'ims_stop_enabled' in helper, 'missing loader guard')
    compile(helper, 'pecm30-ims-private.py', 'exec')
    files['isolated/pecm30-ims-private.py'] = helper


def renewal_inputs():
    files, staged = inputs(6)
    require(package(True, 6, files, staged)['delta'] == REPORTED, 'unexpected access predecessor')
    name = 'pecm30-ims-private.py'
    original = checked(IID / 'frozen' / name, IID_PRIVATE)
    current = checked(PREFIXGATE / 'frozen' / name, RENEW_PRIVATE)
    pinned = files['isolated/' + name]
    boundary = b'def wait_request('
    require(original[:original.index(boundary)] == current[:current.index(boundary)], 'DMA guard changed')
    helper = pinned[:pinned.index(boundary)] + current[current.index(boundary):]
    replace_dpmaif(files, RENEW, ROUTE['WATCH']['PARK']['MODULES']['dpmaif'], RENEW_MODULE, helper)
    name = 'pecm30-ims-netagent.py'
    agent = checked(INFINITE / 'frozen' / name, '24b0efe51cb99e00ccc028dc85f23639e34f6107b28c4a63cea45a0f6d236fce')
    compile(agent, name, 'exec')
    files['isolated/' + name] = agent
    info = json.loads(files.pop('delta.json'))
    info.update(schema='pecm30-ims-renew-delta-v1', access_revision=REPORTED)
    return publish(files, staged, info, REPORTED)


def prefix_helper(files):
    name = 'pecm30-ims-private.py'
    original = checked(PREFIXGATE / 'frozen' / name, RENEW_PRIVATE)
    current = checked(ROOT / 'scripts' / name, '7c5ae574595baf2a8683ce55281eab5a6d350e7228c2267cca187110e80e7f9e')
    boundary = b'def serve(peer, dma):'
    require(original[:original.index(boundary)] == current[:current.index(boundary)], 'DMA guard changed')
    helper = once(files['isolated/' + name], original[original.index(boundary):], current[current.index(boundary):])
    pins = (*NDOPT_MODULE, ROUTE['WATCH']['PARK']['MODULES']['loader'][1],
            'ims_stop_enabled', 'ims_stop_stage', 'ims_stop_error')
    require(all(value.encode() in helper for value in pins), 'lost DMA or loader guards')
    compile(helper, name, 'exec')
    files['isolated/' + name] = helper


def inputs(version=2):
    if version == 17:
        files, staged = inputs(16)
        require(package(True, 16, files, staged)['delta'] == DETACH_REVISION, 'unexpected detach predecessor')
        replace_dpmaif(files, INFINITE, NDOPT_MODULE, INFINITE_MODULE, files['isolated/pecm30-ims-private.py'])
        name = 'pecm30-ims-netagent.py'
        agent = checked(ROOT / 'scripts' / name, '205863e5c609442019c16f8c728c330852765957ab366355d6daa80dda073f0b')
        compile(agent, name, 'exec')
        files['isolated/' + name] = agent
        info = json.loads(files.pop('delta.json'))
        info.update(schema='pecm30-ims-infinite-delta-v1', detach_revision=DETACH_REVISION)
        return publish(files, staged, info, DETACH_REVISION)
    if version == 11:
        files, staged = inputs(10)
        require(package(True, 10, files, staged)['delta'] == SERVICE_REVISION, 'unexpected services predecessor')
        replace_dpmaif(files, NDOPT, RENEW_MODULE, NDOPT_MODULE, files['isolated/pecm30-ims-private.py'])
        info = json.loads(files.pop('delta.json'))
        info.update(schema='pecm30-ims-ndopt-delta-v1', services_revision=SERVICE_REVISION)
        return publish(files, staged, info, SERVICE_REVISION)
    if version == 7:
        return renewal_inputs()
    if version == 1:
        require(ROUTE['build'](True)['delta'] == PREVIOUS, 'route package changed')
        files, staged = ROUTE['inputs']()
        directory = WORK / 'mm-v2'
        metadata = checked(directory / 'source-manifest.json', '5c367646b85ec46f47991418e95638e877776f39389183ab431c493f5d90a521')
        changed = {'pecm30-ims-voice.h', 'mm-ims-voice-pecm30.inc'}
        previous = PREVIOUS
    elif version == 2:
        files, staged = inputs(1)
        directory = WORK / 'mm-v3'
        metadata = checked(directory / 'source-manifest.json', '40fcee8dd3312aee2a86680b1e33687a7d93f47fec7c0ea5957d4bb3c9f616b5')
        changed = {'mm-ims-dbus-pecm30.c', 'mm-ims-dbus-pecm30.h', 'mm-plugin-pecm30.c'}
        previous = INCOMING
    elif version == 3:
        files, staged = inputs(2)
        directory = BOUNDARY / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '1048d90b879844aaf9d6a7c9677fca6ab3ccd845e5141c6c03dd944d62bfda02')
        changed = {'mm-ims-control-pecm30.c', 'mm-ims-control-pecm30.h', 'mm-ims-pecm30.c'}
        previous = PROPERTY
    elif version == 4:
        files, staged = inputs(3)
        directory = OVERLAP / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '9f2a8952be11b48903e05c09bc30d17203d6130d6d55a5323f7eaa2521acbfda')
        changed = {'mm-ims-control-pecm30.c'}
        previous = SERVICES
    elif version == 5:
        files, staged = inputs(4)
        directory = IID / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '6b6e30d61bf5b2930a9b7ac32789c7a2568bf0796ff614a5137c1167050aaf64')
        changed = {'mm-ims-control-pecm30.c'}
        previous = INTERLEAVED
    elif version == 6:
        files, staged = inputs(5)
        directory = ACCESS / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', 'ba604e34fb1785dd13106bf31c12f8a126a2809caa31f00106e2611e8c1440a7')
        changed = {'mm-ims-pecm30.c'}
        previous = INHERITED
    elif version == 8:
        files, staged = inputs(7)
        directory = OFFER / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', 'cf769d6ca9f4005827e883e1832a9178893341e933fc4d7848de85e4ed2b762a')
        changed = {'mm-plugin-pecm30.c', 'mm-ims-voice-pecm30.inc', 'pecm30-ims-voice.h'}
        previous = RENEWED
    elif version == 9:
        files, staged = inputs(8)
        directory = REBIND / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '8fc4148d805f079329f8675ed85f2d6560fd1c20343a870974050b027e025a3c')
        changed = {'mm-ims-control-pecm30.c'}
        previous = OFFERED
    elif version == 10:
        files, staged = inputs(9)
        directory = SERVICE_SET / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', 'd971686cb1e24a148352f0e09edb6b05ecd4adc58abfb5f4e796965b34e0db47')
        changed = {'mm-ims-control-pecm30.c', 'mm-ims-control-pecm30.h', 'mm-ims-pecm30.c'}
        previous = REBOUND
    elif version == 12:
        files, staged = inputs(11)
        directory = SMSGATE / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '2e001a21e7e69700aef0dac1c5bbb6e0e6787dba24c3b852cc5ae5c96a5a3da4')
        changed = {'mm-sms-receive-pecm30.c'}
        previous = NDOPT_REVISION
    elif version == 13:
        files, staged = inputs(12)
        directory = VOICEARM / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', 'c4718d6279de1581483b8c73876437734b29d558df021da165cdac0185d6b858')
        changed = {'mm-ims-voice-pecm30.inc', 'mm-plugin-pecm30.c'}
        previous = SMSGATE_REVISION
    elif version == 14:
        files, staged = inputs(13)
        directory = PREFIXGATE / 'mm-v2'
        metadata = checked(directory / 'source-manifest.json', '9ccb8e3e15dd82dbf629dc1d51cae802aeb8b55c61e1dcf0b641af0ff781116d')
        changed = {'mm-ims-control-pecm30.c'}
        previous = VOICEARM_REVISION
    elif version == 15:
        files, staged = inputs(14)
        directory = JACK / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '4d6e6484e308e9f23e0eaf8a887cb20af6f89dc21123a9539e0f604c482c74b9')
        changed = {'pecm30-speech-pcm.c', 'pecm30-speech-pcm.h', 'pecm30-speech-platform.c',
                   'pecm30-speech-backend.c', 'pecm30-speech-backend.h'}
        previous = PREFIXGATE_REVISION
    elif version == 16:
        files, staged = inputs(15)
        directory = DETACH / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '02abf8973378f2de28ef571569b6be6db3c99678bbf73ce19c1474eaf0ee6d2b')
        changed = {'mm-ims-pecm30.c', 'mm-ims-control-pecm30.c'}
        previous = JACK_REVISION
    elif version == 18:
        files, staged = inputs(17)
        directory = EARLYBIND / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '37f06fda52e491dcfa56d5d3c870ac905a24e482f847c7426b861ebef283a8a2')
        changed = {'mm-ims-voice-pecm30.inc'}
        previous = INFINITE_REVISION
    else:
        require(version == 19, 'unknown revision')
        files, staged = inputs(18)
        directory = WITHDRAW / 'mm-v1'
        metadata = checked(directory / 'source-manifest.json', '9bbddfb0e00f55a6cdc43e161a94b56902085917eef705ccf7a18dda8f99cb51')
        changed = {'mm-ims-control-pecm30.c'}
        previous = '02f1869cb788ab4bbe13ee87a4cffb306ea592a96bbb834beb4ed58b45905761'
    if version > 1:
        require(package(True, version - 1, files, staged)['delta'] == previous, 'unexpected predecessor')
    info = json.loads(files.pop('delta.json'))
    manifest = json.loads(metadata)
    old = json.loads(files['evidence/mm.json'])['candidate_source']
    new = manifest['candidate_source']
    require(len(new) == 98 and new.keys() == old.keys() and {name for name in new if new[name] != old[name]} == changed,
            'unexpected changes outside the approved revision')
    require(not manifest['ims_configuration_enabled_by_default'] and not manifest['native_speech_transport_automatic_open']
            and manifest['ims_voice_mode20_list_merge'] and not manifest['ims_voice_progress_validated_on_hardware'],
            'passive voice candidate required')
    for name, digest in new.items():
        checked(directory / name, digest)
    plugin = checked(directory / 'libmm-plugin-pecm30.so', manifest['candidate_plugin_sha256'])
    ROUTE['WATCH']['PARK']['TOOLS']['elf'](plugin, 3)
    bundle = json.loads(files['candidate/bundle'])
    bundle['installed_files'][info['targets']['plugin']] = sha(plugin)
    files.update({'candidate/plugin': plugin, 'candidate/bundle': canonical(bundle), 'evidence/mm.json': metadata})
    if version == 2:
        info['incoming_revision'] = previous
    if version == 3:
        info['property_revision'] = previous
    if version == 4:
        info['boundary_revision'] = previous
    if version == 5:
        info['overlap_revision'] = previous
        iid_helpers(files)
    if version == 6:
        info['iid_revision'] = previous
    if version == 8:
        info['renew_revision'] = previous
    if version == 9:
        info['offer_revision'] = previous
    if version == 10:
        info['rebind_revision'] = previous
    if version == 12:
        info['ndopt_revision'] = previous
    if version == 13:
        info['smsgate_revision'] = previous
    if version == 14:
        require(manifest['ims_private_prefix_required'] is True, 'private prefix must not be optional')
        info['voicearm_revision'] = previous
        prefix_helper(files)
    if version in (15, 16, 18, 19):
        require(manifest['ims_private_prefix_required'] and not manifest['native_speech_enabled_by_default'] and
                not manifest['native_speech_pcm_automatic_open'], 'unexpected prefix or audio policy')
        info[{15: 'prefixgate_revision', 16: 'jack_revision', 18: 'infinite_revision', 19: 'earlybind_revision'}[version]] = previous
    schema = {3: 'pecm30-ims-boundary-delta-v1', 4: 'pecm30-ims-overlap-delta-v1',
              5: 'pecm30-ims-iid-delta-v1', 6: 'pecm30-ims-access-delta-v1',
              8: 'pecm30-ims-offer-delta-v1', 9: 'pecm30-ims-rebind-delta-v1',
              10: 'pecm30-ims-services-delta-v1', 12: 'pecm30-ims-smsgate-delta-v1',
              13: 'pecm30-ims-voicearm-delta-v1', 14: 'pecm30-ims-prefixgate-delta-v1',
              15: 'pecm30-ims-jack-delta-v1', 16: 'pecm30-ims-detach-delta-v1',
              18: 'pecm30-ims-earlybind-delta-v1', 19: 'pecm30-ims-withdraw-delta-v1'}.get(
                  version, f'pecm30-ims-incoming-delta-v{version}')
    info.update(schema=schema, route_revision=PREVIOUS, candidate=sha(files['candidate/bundle']))
    return publish(files, staged, info, previous)


def publish(files, staged, info, previous):
    info['files'] = {name: sha(content) for name, content in files.items()}
    files['delta.json'] = canonical(info)
    staged.update({'delta-v1/' + name: content for name, content in files.items()})
    transaction = 'pecm30-ims-rsra-files.py'
    controller = 'pecm30-ims-park-isolated.py'
    original = staged[transaction]
    revised = once(original, previous.encode(), sha(files['delta.json']).encode())
    revised = once(revised, b'PARK_DELTA, EARLY_DELTA, ', b"PARK_DELTA, EARLY_DELTA, '" + previous.encode() + b"', ")
    staged[transaction] = revised
    staged[controller] = once(staged[controller], sha(original).encode(), sha(revised).encode())
    for name in (controller, transaction):
        compile(staged[name], name, 'exec')
    return files, staged


def build(verify, version=2):
    os.umask(0o077)
    return package(verify, version, *inputs(version))


def package(verify, version, files, staged):
    destination, revision = {3: (BOUNDARY, 1), 4: (OVERLAP, 1), 5: (IID, 1), 6: (ACCESS, 1),
                             7: (RENEW, 1), 8: (OFFER, 1), 9: (REBIND, 1), 10: (SERVICE_SET, 1),
                             11: (NDOPT, 1), 12: (SMSGATE, 1), 13: (VOICEARM, 1),
                             14: (PREFIXGATE, 1), 15: (JACK, 1), 16: (DETACH, 1),
                             17: (INFINITE, 1), 18: (EARLYBIND, 1), 19: (WITHDRAW, 1)}.get(version, (WORK, version))
    for name, expected in [(f'delta-v{revision}', files), (f'stage-v{revision}', staged)]:
        directory = destination / name
        if not verify:
            directory.mkdir(mode=0o700)
            for relative, content in expected.items():
                target = directory / relative
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open('xb') as stream:
                    stream.write(content)
        directories = {directory, *((directory / path).parent for path in expected)}
        require({directory, *directory.rglob('*')} == directories | {directory / path for path in expected}, 'mixed stage')
        for path in directories:
            require(path.lstat().st_mode == stat.S_IFDIR | 0o700, 'unsafe directory')
        for relative, content in expected.items():
            path = directory / relative
            details = path.lstat()
            require(details.st_mode == stat.S_IFREG | 0o600 and details.st_nlink == 1, 'unsafe file')
            checked(path, sha(content))
    return dict(delta=sha(files['delta.json']), bundle=sha(files['candidate/bundle']), files=len(staged),
                inventory=sha(canonical({path: sha(content) for path, content in staged.items()})), deployed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    revisions = parser.add_mutually_exclusive_group()
    revisions.add_argument('--boundary', dest='version', action='store_const', const=3, default=2)
    revisions.add_argument('--overlap', dest='version', action='store_const', const=4)
    revisions.add_argument('--iid', dest='version', action='store_const', const=5)
    revisions.add_argument('--access', dest='version', action='store_const', const=6)
    revisions.add_argument('--renew', dest='version', action='store_const', const=7)
    revisions.add_argument('--offer', dest='version', action='store_const', const=8)
    revisions.add_argument('--rebind', dest='version', action='store_const', const=9)
    revisions.add_argument('--services', dest='version', action='store_const', const=10)
    revisions.add_argument('--ndopt', dest='version', action='store_const', const=11)
    revisions.add_argument('--smsgate', dest='version', action='store_const', const=12)
    revisions.add_argument('--voicearm', dest='version', action='store_const', const=13)
    revisions.add_argument('--prefixgate', dest='version', action='store_const', const=14)
    revisions.add_argument('--jack', dest='version', action='store_const', const=15)
    revisions.add_argument('--detach', dest='version', action='store_const', const=16)
    revisions.add_argument('--infinite', dest='version', action='store_const', const=17)
    revisions.add_argument('--earlybind', dest='version', action='store_const', const=18)
    revisions.add_argument('--withdraw', dest='version', action='store_const', const=19)
    options = parser.parse_args()
    print(json.dumps(build(options.verify_only, options.version), sort_keys=True))
