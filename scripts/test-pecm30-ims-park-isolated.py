#!/usr/bin/env python3
"""Hold provider and power proofs around actual isolated file transactions."""

import fcntl
import importlib.util
import grp
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-early-20261213'
if __name__ == '__main__' and '--inside' not in sys.argv:
    speech = any(option in sys.argv for option in ('--speech-stage', '--speech-stack', '--speech-handoff', '--readback', '--admission', '--smsqueue'))
    mapping = ['--map-auto'] if speech else []
    audio = ['--ro-bind', '/etc/group', '/etc/group', '--cap-add', 'CAP_CHOWN', '--cap-add', 'CAP_FOWNER',
             '--cap-add', 'CAP_FSETID'] if speech else []
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        mapped = Path('/workspace') / Path(scratch).relative_to(ROOT)
        raise SystemExit(subprocess.run(['unshare', '-Ur', *mapping, 'bwrap', '--perms', '0755', '--tmpfs', '/', *audio,
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--ro-bind', ROOT, '/workspace', '--bind', scratch, mapped,
            '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--die-with-parent', '--chdir', '/workspace',
            '--clearenv', '--setenv', 'PATH', '/usr/bin', '--', sys.executable, '-IB',
            '/workspace/scripts/test-pecm30-ims-park-isolated.py', '--inside', mapped, *sys.argv[1:]], timeout=90).returncode)


REVISIONS = {
    'voice': '602efada0d08db57b920e538759e5172de6b0e27b58a6a55997c862bdf6cefbe',
    'watch': '96a2753b575e992db5a76fbb415c430a68248142e1f729967c189c9214966b26',
    'route': '4eb0c76d2dfd04df0450f4e4a1eabfaa22f697c406f8ae10042cfe4b368f8ddd',
    'incoming': 'bbbb6ba8d16c9af25977eff373628564d73e2773f6930337f9aa0e9510d62bdf',
    'property': 'c4cb5cd9c653bda75f5207bed960687bc51ac61f9b8e6c1b4729dfabb9c2a494',
    'boundary': '528f5acb000a1d4615754a40a441bf49fb39f45c6cb6814c9965925fe7caff9a',
    'overlap': '18b99df3e995b9f82ed228f72a1e5e73275591d18943812e95d44b4b76fe4426',
    'iid': '5f53e9f843c3e4e04db6df8160fc5630b5234ef06e0bbc7fa27b8851dd76d3b5',
    'access': '16aa5cd699a4f02facc007246dd0f45b57a701ea38339bd26c2e82b2c29dc7e0',
    'renew': '612efb48a66dc994f7769f7d4ab164b062f6fdc4e9e646a5367baf0a6945d34e',
    'offer': '96bf1459eb59f786274c4106af8e756f285eb0c570c572ca1e42f88a68533c51',
    'rebind': '48cdbc7f140fbcf56aff9f0c942d50dbddf220c881f273c2e381a54b601eabbe',
    'services': '1b36c294650c2adc58d0937bdbc635c63246e8bec15e9e75b17f4f4de0b14d50',
    'ndopt': 'c9a7681c13d2d41db7cbb0e705f32d76463726f2a9793e0e787c77b47d87b1fe',
    'smsgate': '38c0abcd852717d3f030108139e50b3830f1156880a2cdd94a08a0e6322b099a',
    'voicearm': '194e69ac0ad061fb938bfa8a41e8632c2aa1b844c3ae79bf8de1319b7eb15988',
    'prefixgate': '457b0088ffc75c00fd4cef9c676e0b2cf3832af6726aff099bb67234a29f0dd0',
    'jack': '1f018a3b8183dbd5324ff2f405a26eff12d37d3d9003ee6b069eaf036ce63990',
    'detach': 'ee9575a3da8867bffd139acd2aa4a7e936f3197b66d427be27f869f735e7110c',
    'infinite': 'd839d21d57719c9c88cfa08e8b4e01d7f84298db249914b1f62afb32ef0e4759',
    'earlybind': '02f1869cb788ab4bbe13ee87a4cffb306ea592a96bbb834beb4ed58b45905761',
    'withdraw': 'a3b32c6cc0f88a5f5ac3e424c1e2264bcb72cab5ac4bba201a8799f8db0216d9',
    'speech-stage': '85f3c9887310d21eca19af6d15046490197fc18ee789ab4581009581a48c680c',
    'speech-stack': 'a7657624e9895c6087a9fd318ec645b1f83aafe7b5332b203cf84efdebdcc06f',
    'speech-handoff': '832a57bd09db03af98cf54587387d6e1a0d9389c62a8a507f405d64adbbecd68',
    'readback': 'c0000e3c6a31437cf545e82466eeab0ba38121aa71edc88c49ba2b0817562e49',
    'admission': 'f122041823138b36f8cfa5d701d9509ca4b25c28b98468888412842e7395faf1',
    'smsqueue': '1288451da32575ee07ceac9b945187fe869bef168ab8a97cebbad466a37a6184',
}
selected = [name for name in REVISIONS if '--' + name in sys.argv]
if len(selected) > 1:
    raise ValueError('select a single installation candidate')
REVISION = selected[0] if selected else None
if REVISION:
    sys.argv.remove('--' + REVISION)
STAGE = ROOT / f'out/pecm30-ims-{REVISION}-20261213/stage-v1' if REVISION else ROOT / 'scripts'
if REVISION == 'property':
    STAGE = ROOT / 'out/pecm30-ims-incoming-20261213/stage-v2'
if REVISION == 'speech-stage':
    STAGE = WORK.parent / 'pecm30-ims-speech-stage-20261213/stage-v3'
SPEECH = REVISION in ('speech-stage', 'speech-stack', 'speech-handoff', 'readback', 'admission', 'smsqueue')


def load(name, parent=ROOT / 'scripts'):
    spec = importlib.util.spec_from_file_location(name, parent / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OP = load('pecm30-ims-park-isolated', STAGE)
FIXTURE = load('test-pecm30-ims-rsra-files')
BOOT = FIXTURE.BOOT
DELTA = OP.FILES.EARLY_DELTA
OFF = {'0x1000616c': 0, '0x10006300': 0, '0x10006398': 3, '0x10001228': 0x80, '0x10001b90': 0x101004,
       '0x10006430': 0, '0x10730000': 0, '0x10730004': 0, '0x10740000': 0, '0x10740004': 0}


def audio_directories(root):
    group = grp.getgrnam('audio').gr_gid
    for name in ('usr/bin/ModemManager', 'usr/bin/setpriv', 'usr/lib/systemd/system/ModemManager.service'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'out/pecm30-rootfs/staging' / name, path)
        path.chmod(0o644 if name.endswith('.service') else 0o755)
    for relative, mode, lock in [('var/lib/pecm30-speech-owner', 0o700, None),
                                 ('var/lib/pecm30-speech-media', 0o2750, 'owner.lock'),
                                 ('run/pecm30-audio', 0o750, 'route.lock')]:
        path = root / relative
        path.mkdir(parents=True)
        if lock:
            os.chown(path, 0, group)
            (path / lock).touch()
            os.chown(path / lock, 0, group)
            (path / lock).chmod(0o640)
        path.chmod(mode)


class Tests(unittest.TestCase):
    def setUp(self):
        self.live = FIXTURE.EarlyTests('test_round_trip')
        self.addCleanup(self.live.doCleanups)
        self.live.setUp()
        self.root = self.live.root
        if SPEECH:
            audio_directories(self.root)
        self.stage = self.root / 'stage'
        self.stage.mkdir(mode=0o700)
        if REVISION:
            shutil.copytree(STAGE / 'delta-v1', self.stage / 'delta-v1')
            self.live.manifest = json.loads((self.stage / 'delta-v1/delta.json').read_bytes())
            self.assertEqual(OP.FILES.EARLY_DELTA, REVISIONS[REVISION])
        else:
            self.live.package.rename(self.stage / 'delta-v1')
        shutil.copyfile(ROOT / 'artifacts/pecm30-ims-park-20261213/source-private.json', self.stage / 'source-private.json')
        shutil.copyfile(ROOT / 'backups/pecm30-nv-current-20261211T123730Z/manifest.json', self.stage / 'nv-manifest.json')
        self.cmdline = ('root=PARTLABEL=linux init=/sbin/init systemd.unit=graphical.target pecm30.radio=1 '
                        'androidboot.serialno=' + OP.INACTIVE.SERIAL + ' ' + ' '.join('systemd.mask=' + name
                        for name in (*OP.INACTIVE.UNITS, 'user@.service')))
        for name, content in [('proc/device-tree/compatible', b'oppo,pecm30\0mediatek,mt6853\0'),
                              ('sys/kernel/notes', (ROOT / 'artifacts/pecm30-ims-early-20261213/notes-305').read_bytes()),
                              ('proc/sys/kernel/random/boot_id', BOOT.encode()), ('proc/cmdline', self.cmdline.encode())]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.kernel = SimpleNamespace(release=OP.KERNEL, version=OP.VERSION)
        self.devices = {name: dict(rdev=index, size=size, block_readonly=True)
                        for index, (name, size) in enumerate(OP.INACTIVE.NV.items(), start=1)}
        self.proof = dict(boot=BOOT, serial=OP.INACTIVE.SERIAL, original_nv_readonly=True, media_quiescent=True,
                          user_managers_masked=True, original_nv=self.devices)
        original = OP.identity
        transaction = OP.FILES.RsraFiles
        self.enterContext(patch.object(OP, 'BASE', self.stage))
        self.enterContext(patch.object(OP, 'identity', lambda boot, **kw: original(boot, self.root, lambda: self.kernel, **kw)))
        self.enterContext(patch.object(OP.FILES, 'RsraFiles', lambda *args, **kw: transaction(*args, root=self.root, **kw)))
        media = self.enterContext(patch.object(OP.INACTIVE, 'InactiveSpeechGuard'))
        media.return_value.__enter__.return_value.return_value = self.proof
        self.reads = self.enterContext(patch.object(OP.MAINT, 'readonly_nv', return_value=self.devices))
        self.registers = self.enterContext(patch.object(OP, 'registers', return_value=OFF))
        self.execute = self.enterContext(patch.object(OP, 'execute', side_effect=AssertionError('real command forbidden')))

    def lk(self):
        self.on = json.loads((ROOT / 'artifacts/pecm30-ims-early-20261213/isolated-lk-before.json').read_text())
        self.registers.return_value = self.on
        self.release = self.enterContext(patch.object(OP, 'stage_release', return_value='a' * 64))
        self.execute.side_effect = self.transition
        self.commands = []
        self.after = lambda phase: None
        self.sys = self.root / 'sys/module'
        self.evidence = self.root / OP.FILES.FILES.STATE_PARENT[1:] / 'park-lk-v1' / BOOT
        with tarfile.open(ROOT / 'artifacts/pecm30-ims-lhif-live-20261213/maintenance.tar') as past:
            entry, = (entry for entry in past if entry.name.endswith('/unused-owner-after-off.json'))
            self.owner = json.load(past.extractfile(entry))
        scoped = SimpleNamespace(PROVIDERS=OP.INACTIVE.PROVIDERS, InactiveSpeechGuard=OP.INACTIVE.InactiveSpeechGuard)
        self.enterContext(patch.object(OP, 'load', return_value=scoped))

    def transition(self, args):
        from elftools.elf.elffile import ELFFile
        self.assertEqual(args, OP.STEPS[len(self.commands)][1])
        self.commands.append(args)
        phase = len(self.commands)
        parent = self.sys / OP.OWNER
        if phase <= 2:
            path = self.sys / OP.MODULES[phase][-1]
            (path / 'parameters').mkdir(parents=True)
            (path / 'holders').mkdir()
            (path / 'notes').mkdir()
            (path / 'initstate').write_text('live')
            (path / 'refcnt').write_text('0')
            with (self.root / args[1][1:]).open('rb') as stream:
                (path / 'notes/.note.gnu.build-id').write_bytes(ELFFile(stream).get_section_by_name('.note.gnu.build-id').data())
            if phase == 1:
                params = {name: value for name, value in self.owner.items() if name != 'refcnt'}
            else:
                (parent / 'refcnt').write_text('1')
                (parent / 'holders' / OP.LOADER).symlink_to(path)
                params = dict(inspect='Y', power_off_only='Y', flight_ret='0', resource_generation='0', load_done='N',
                              service='N', release='N', service_irq='N', at_tty_active='N')
                self.registers.return_value = OFF
            for key, value in params.items():
                (path / 'parameters' / key).write_text(value)
        else:
            if phase == 3:
                (parent / 'holders' / OP.LOADER).unlink()
                (parent / 'refcnt').write_text('0')
            shutil.rmtree(self.sys / args[1])
        self.after(phase)

    def test_stage_pinned_source_ignores_asset_bytecode(self):
        import py_compile
        files = OP.FILES.RsraFiles(self.stage / 'delta-v1', BOOT, lambda: None, early=True)
        files.verify_tree()
        path = files.target(str(OP.ASSETS / 'pecm30-modem-lk-stage-status.py'))
        content = path.read_bytes()
        path.write_text('raise AssertionError("stale asset cache")\n')
        py_compile.compile(str(path), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        path.write_bytes(content)
        tools = OP.stage_tools(files)
        self.assertEqual(tools.STAGE.STATUS_MAGIC, 0x4D445354)
        self.assertIsNone(sys.pycache_prefix)
        self.assertFalse((files.package / 'no-cache').exists())
        self.registers.assert_not_called()

    def test_historical_lk_on_to_off_then_swap(self):
        self.lk()
        with self.assertRaises(ValueError):
            OP.operate('install', BOOT, DELTA)
        result = OP.operate('prepare-lk', BOOT, DELTA)
        self.assertTrue(result['lk_off'])
        self.assertFalse(result['installed'] or result['reset_sent'] or result['radio_started'])
        self.assertEqual(len(self.commands), 4)
        self.assertTrue((self.evidence / 'complete.json').exists())
        self.live.verify_original()
        self.assertEqual(OP.operate('install', BOOT, DELTA)['bundle'], self.live.manifest['candidate'])
        self.assertEqual(OP.operate('rollback', BOOT, DELTA)['bundle'], self.live.manifest['source'])
        self.registers.return_value = self.on
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertEqual(len(self.commands), 4)

    def test_lk_no_legacy_no_wrong_power_no_incomplete_release(self):
        self.lk()
        for boot, delta in [(OP.SOURCE_BOOT, DELTA), (BOOT, None), (BOOT, OP.FILES.PARK_INITIAL)]:
            with self.assertRaises(ValueError):
                OP.operate('prepare-lk', boot, delta)
        self.registers.assert_not_called()
        for address, bit in zip(OFF, [1, 4, 1, 0x80, 0x1000, 1, 1, 1, 1, 1]):
            self.registers.return_value = {**self.on, address: self.on[address] ^ bit}
            with self.assertRaises(ValueError):
                OP.operate('prepare-lk', BOOT, DELTA)
        self.release.assert_not_called()
        self.registers.return_value = self.on
        self.release.side_effect = ValueError('stage mismatch')
        with self.assertRaisesRegex(ValueError, 'stage mismatch'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertFalse(self.evidence.exists())
        self.execute.assert_not_called()

    def test_lk_modified_source_or_tty(self):
        self.lk()
        tty = self.root / 'dev/gsmtty5'
        tty.parent.mkdir(exist_ok=True)
        tty.touch()
        with self.assertRaisesRegex(ValueError, 'radio tty'):
            OP.operate('prepare-lk', BOOT, DELTA)
        tty.unlink()
        (self.root / self.live.manifest['targets']['loader'][1:]).write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError, 'intact LHIF'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.execute.assert_not_called()
        self.registers.assert_not_called()

    def test_lk_concurrent_and_partial_attempt(self):
        self.lk()
        with OP.MAINT.window_lock(self.evidence.parent), self.assertRaises(BlockingIOError):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.execute.assert_not_called()
        self.execute.side_effect = TimeoutError('unconfirmed')
        with self.assertRaises(TimeoutError):
            OP.operate('prepare-lk', BOOT, DELTA)
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.registers.return_value = OFF
        with self.assertRaises((ValueError, FileNotFoundError)):
            OP.operate('install', BOOT, DELTA)
        self.assertEqual(self.execute.call_count, 1)
        self.live.verify_original()

    def test_lk_no_unload_after_bad_flight_result(self):
        self.lk()
        self.after = lambda phase: phase == 2 and (self.sys / OP.LOADER / 'parameters/flight_ret').write_text('1')
        with self.assertRaisesRegex(ValueError, 'power-off-only'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertEqual(len(self.commands), 2)
        self.assertFalse((self.evidence / 'complete.json').exists())
        self.live.verify_original()

    def test_lk_no_power_action_after_owner_drift(self):
        self.lk()
        self.after = lambda phase: (self.sys / OP.OWNER / 'parameters/generation').write_text('1')
        with self.assertRaisesRegex(ValueError, 'owner not idle'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertEqual(len(self.commands), 1)

    def test_lk_recheck_after_power_off(self):
        self.lk()
        self.after = lambda phase: phase == 2 and setattr(self.registers, 'return_value', self.on)
        with self.assertRaisesRegex(ValueError, 'MD off'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertEqual(len(self.commands), 2)

    def test_lk_recheck_build_before_power_off(self):
        self.lk()
        self.after = lambda phase: (self.sys / OP.OWNER / 'notes/.note.gnu.build-id').write_bytes(b'obsolete')
        with self.assertRaisesRegex(ValueError, 'module build'):
            OP.operate('prepare-lk', BOOT, DELTA)
        self.assertEqual(len(self.commands), 1)

    @unittest.skipUnless(SPEECH, 'speech stage only')
    def test_each_speech_interruption(self):
        for source in STAGE.glob('*.py'):
            shutil.copyfile(source, self.stage / source.name)
        reader = load('pecm30-ims-speech-check', self.stage)

        def operation(checkpoint=None):
            proof = dict(self.live.proof, rsra_delta=DELTA)
            return OP.FILES.RsraFiles(self.stage / 'delta-v1', BOOT, lambda: proof, early=True, checkpoint=checkpoint)

        order = ('loader', 'runtime', 'plugin', 'pins', 'speech', 'service', 'bundle')
        self.assertEqual(operation().order, order)
        for rollback in (False, True):
            for point in (*order, 'head'):
                with self.subTest(point=point, rollback=rollback):
                    if rollback:
                        operation().run()
                    child = os.fork()
                    if child == 0:
                        operation(lambda key: os._exit(42) if key == point else None).run(rollback=rollback)
                        os._exit(1)
                    self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 42)
                    if rollback or point != 'head':
                        with self.assertRaises((ValueError, FileNotFoundError)):
                            reader.published(self.stage, BOOT, self.root)
                    if not rollback:
                        operation().run()
                        _, _, manifest = reader.published(self.stage, BOOT, self.root)
                        self.assertEqual(manifest['speech_port'], 1)
                        for key, mode in [('speech', 0o600), ('service', 0o644)]:
                            path = self.root / manifest['targets'][key][1:]
                            self.assertEqual(path.stat().st_mode & 0o7777, mode)
                            self.assertEqual(path.read_bytes(), (self.stage / 'delta-v1/candidate' / key).read_bytes())
                    operation().run(rollback=True)
                    self.live.verify_original()

    @unittest.skipUnless(SPEECH, 'speech stage only')
    def test_busy_media_or_changed_service(self):
        for relative in ('var/lib/pecm30-speech-owner/intent', 'var/lib/pecm30-speech-owner/intent.next',
                         'var/lib/pecm30-speech-media/blocked', 'run/pecm30-audio/other',
                         'etc/systemd/system/ModemManager.service.d/60-pecm30-speech.conf'):
            marker = self.root / relative
            marker.touch()
            with self.subTest(marker=relative), self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
            self.assertTrue(marker.exists())
            marker.unlink()
        for relative in ('var/lib/pecm30-speech-media/owner.lock', 'run/pecm30-audio/route.lock'):
            with (self.root / relative).open('rb') as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    OP.operate('install', BOOT, DELTA)
        self.live.verify_original()
        self.execute.assert_not_called()

    @unittest.skipUnless(SPEECH, 'speech stage only')
    def test_original_limits_and_inheritance_reduction(self):
        service = (self.stage / 'delta-v1/candidate/service').read_text()
        self.assertTrue(service.startswith((self.stage / 'delta-v1/rollback/service').read_text()))
        self.assertEqual([line for line in service.splitlines() if line.startswith('ExecStart=')],
                         ['ExecStart=', 'ExecStart=/usr/bin/setpriv --inh-caps=-all -- /usr/bin/ModemManager'])
        self.assertIn('AmbientCapabilities=\nNoNewPrivileges=yes\n', service)
        self.assertNotIn('RestrictAddressFamilies=', service)
        for name in self.live.manifest['service_inputs']:
            target = self.root / name[1:]
            content = target.read_bytes()
            target.write_bytes(content + b'!')
            with self.subTest(target=name), self.assertRaisesRegex(ValueError, 'changed MM service dependency'):
                OP.operate('install', BOOT, DELTA)
            target.write_bytes(content)
        self.live.verify_original()

    @unittest.skipUnless(SPEECH, 'speech stage only')
    def test_normal_reader_requires_fresh_idle(self):
        reader = load('pecm30-ims-speech-check', STAGE)
        record = json.loads((ROOT / 'artifacts/pecm30-ims-preflight-20261213/status.json').read_text())['data'][0]
        with self.assertRaises(ValueError):
            reader.passive(record)
        speech = record['speech-audio']['data']
        platform = speech['cold-platform']['data']
        speech['backend-attached']['data'] = speech['normal-channel-release-supported']['data'] = True
        speech['phase']['data'] = 'idle'
        platform['state']['data'] = 'claimed-idle'
        platform['epoch'] = dict(type='u', data=1)
        platform['generation'] = dict(type='u', data=1)
        profile = {'policy': dict(type='s', data='handset-wired-cold-idle'), 'volume': dict(type='u', data=0),
                   'modem-pcm-hz': dict(type='u', data=48000), 'output-device': dict(type='u', data=1)}
        platform['configured-profile'] = dict(type='a{sv}', data=profile)
        self.assertEqual(reader.passive(record), (1, 1, 1))
        for group, key, invalid in ((platform, 'state', 'claiming-idle'), (platform, 'generation', 2),
                                    (profile, 'volume', 1), (profile, 'modem-pcm-hz', 32000),
                                    (speech, 'attempted', True), (speech, 'channel-retired', True),
                                    (speech, 'operation-generation', 1), (speech, 'audio-ready', True),
                                    (record, 'registered', True), (record['configuration-control']['data'], 'mode', 'faulted')):
            with self.subTest(field=key), patch.dict(group[key], data=invalid), self.assertRaises(ValueError):
                reader.passive(record)

    @unittest.skipUnless(SPEECH, 'speech stage only')
    def test_exact_capabilities_only_for_manager(self):
        reader = load('pecm30-ims-speech-check', STAGE)
        for name, mask, wrong in [('ModemManager', '2210c0', '201000'), ('pecm30-gsm-mux', '201000', '2210c0')]:
            status = dict(CapEff=mask, CapBnd=mask, CapPrm=mask, Uid='0 0 0 0', NoNewPrivs='1', CapAmb='0', CapInh='0')
            reader.check_service(name, status)
            for key in status:
                with self.subTest(service=name, field=key), patch.dict(status, {key: wrong}), self.assertRaises(ValueError):
                    reader.check_service(name, status)

    def test_check_install_verify_rollback(self):
        revisions = [FIXTURE.TX.EARLY_DELTA, *REVISIONS.values()]
        for previous in revisions[:revisions.index(DELTA)]:
            with self.assertRaises(ValueError):
                OP.operate('install', BOOT, previous)
            previous_state = self.root / OP.FILES.FILES.STATE_PARENT[1:] / ('rsra-' + previous)
            previous_state.mkdir()
            with self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
            previous_state.rmdir()
            self.live.verify_original()
            self.reads.reset_mock()
        self.assertEqual(OP.operate('check', BOOT)['position'], (0, False))
        self.assertEqual(OP.operate('install', BOOT, DELTA)['bundle'], self.live.manifest['candidate'])
        self.assertEqual(OP.operate('check', BOOT)['position'], (len(self.live.manifest['targets']), True))
        self.assertEqual(OP.operate('rollback', BOOT, DELTA)['bundle'], self.live.manifest['source'])
        self.assertEqual(sum(call.kwargs.get('hashes', False) for call in self.reads.call_args_list), 8)
        self.live.verify_original()

    def test_actual_boot_and_module_checks_before_after_and_rollback(self):
        files = OP.FILES.RsraFiles(self.stage / 'delta-v1', BOOT, lambda: None, early=True)
        files.verify_tree()
        radio = files.target(str(OP.WINDOW.RADIO))
        loader = radio / 'pecm30-radio-boot.py'
        runtime = OP.WINDOW.load('early_verifier', loader, files.records[str(OP.WINDOW.RADIO / loader.name)]['sha256'])
        tools = OP.stage_tools(files)
        with patch.object(os, 'uname', return_value=self.kernel):
            for action, state in [(None, 'source'), ('install', 'candidate'), ('rollback', 'source')]:
                if action:
                    self.assertEqual(OP.operate(action, BOOT, DELTA)['bundle'], self.live.manifest[state])
                manifest = runtime.verify_bundle(radio, self.root)
                pins = tools.verify_pack(radio / 'assets')
                self.assertEqual(pins['pecm30-md-loader.ko'], manifest['files']['assets/pecm30-md-loader.ko'])
        self.live.verify_original()

    def test_old_live_and_ambiguous_scope_fail_before_mmio(self):
        for action, boot, delta in [('check', OP.SOURCE_BOOT, None), ('check', BOOT, DELTA),
                                    ('install', BOOT, None), ('rollback', BOOT, OP.FILES.PARK_INITIAL)]:
            with self.assertRaises(ValueError):
                OP.operate(action, boot, delta)
        for malformed in (' oplusboot.serialno=' + OP.INACTIVE.SERIAL, ' init=/bin/sh',
                          ' systemd.unmask=ModemManager.service', ' rdinit=/init'):
            (self.root / 'proc/cmdline').write_text(self.cmdline + malformed)
            with self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
        (self.root / 'proc/cmdline').write_text(self.cmdline)
        for provider in ('sys/module/pecm30_dpmaif', 'sys/module/pecm30_md_loader', 'run/netns/pecm30-ims-private',
                         'sys/class/net/ccmni9'):
            path = self.root / provider
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to('stale')
            with self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
            path.unlink()
        (self.root / 'sys/kernel/notes').write_bytes((ROOT / 'artifacts/pecm30-ims-early-20261213/notes-304').read_bytes())
        with self.assertRaises(ValueError):
            OP.operate('install', BOOT, DELTA)
        self.registers.assert_not_called()
        self.reads.assert_not_called()
        self.live.verify_original()

    def test_no_substitute_evidence_or_incomplete_protection(self):
        for name in ('source-private.json', 'nv-manifest.json'):
            path = self.stage / name
            before = path.read_bytes()
            path.write_bytes(before + b' ')
            with self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
            path.write_bytes(before)
        for field in ('media_quiescent', 'original_nv_readonly', 'user_managers_masked'):
            with patch.dict(self.proof, {field: False}), self.assertRaises(ValueError):
                OP.operate('install', BOOT, DELTA)
        self.devices['nvram']['block_readonly'] = False
        with self.assertRaises(ValueError):
            OP.operate('install', BOOT, DELTA)
        self.registers.assert_not_called()
        self.live.verify_original()

    def test_every_physical_condition_on_second_read(self):
        for address in OFF:
            with self.subTest(address=address):
                invalid = dict(OFF)
                invalid[address] = 0 if OFF[address] else 1
                self.registers.side_effect = [OFF, invalid]
                with self.assertRaises(ValueError):
                    OP.operate('install', BOOT, DELTA)
        self.live.verify_original()

    def test_mid_operation_failure_is_latched(self):
        proof = OP.Boundary(BOOT, lambda: self.proof)
        self.assertTrue(proof()['physical_off_verified'])
        self.registers.return_value = {**OFF, '0x10006430': 1}
        with self.assertRaises(ValueError):
            proof()
        self.registers.reset_mock()
        self.registers.return_value = OFF
        with self.assertRaises(ValueError):
            proof()
        self.registers.assert_not_called()


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(argv=[sys.argv[0], *sys.argv[3:]])
