#!/usr/bin/env python3
"""Verify the offline payload, real WP fragment merge and isolated root exec capabilities; no device access."""

import contextlib
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_cold_payload', ROOT / 'scripts/build-pecm30-speech-cold-payload.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class ColdPayloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='payload-test-', dir=BUILD.OUTPUT)
        cls.directory = Path(cls.temporary.name)
        cls.payload = cls.directory / 'payload'
        cls.result = BUILD.build(cls.payload)
        cls.identity = cls.result['payload']

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @contextlib.contextmanager
    def changed(self, name, content):
        path = self.payload / name
        original = path.read_bytes()
        path.write_bytes(content)
        try:
            yield path
        finally:
            path.write_bytes(original)

    def test_complete_pair_and_readonly_floor_and_passive_port(self):
        result = BUILD.verify(self.payload, self.identity)
        self.assertTrue(result['verified'])
        self.assertFalse(result['deployment_eligible'])
        manifest = json.loads((self.payload / 'speech-payload.json').read_text())
        self.assertEqual(manifest['policy'], BUILD.qualification_policy(False))
        self.assertEqual(manifest['runtime_directories'], BUILD.DIRECTORIES)
        self.assertEqual(result['files'], 150)
        self.assertEqual(manifest['runtime_files'], BUILD.RUNTIME_FILES)
        base = self.payload / 'candidate/install'
        self.assertEqual((base / 'etc/pecm30-speech.ini').read_bytes(), BUILD.DISABLED)
        runtime = (self.payload / 'candidate/bundle/assets/pecm30-md-runtime-test').read_bytes()
        self.assertEqual(runtime.count(b'speech_port=0'), 1)
        self.assertNotIn(b'speech_port=1', runtime)
        self.assertFalse((base / 'etc/systemd/system/ModemManager.service.d/60-pecm30-speech.conf').exists())
        self.assertFalse((base / 'var/lib').exists())
        self.assertFalse((self.payload / 'install-pecm30-speech.py').exists())
        self.assertEqual((base / 'usr/lib/tmpfiles.d/pecm30-audio.conf').read_bytes(),
                         (BUILD.MM / 'pecm30-audio.conf').read_bytes())
        self.assertEqual(manifest['installed_files'][BUILD.PLUGIN]['mode'], '0600')

    def test_idle_requires_explicit_mode_and_complete_boot_pair(self):
        active = self.directory / 'idle'
        identity = BUILD.build(active, cold_idle=True)['payload']
        self.assertEqual(BUILD.verify(active, identity, cold_idle=True)['files'], 151)
        with self.assertRaises(ValueError):
            BUILD.verify(active, identity)
        with self.assertRaises(ValueError):
            BUILD.verify(self.payload, self.identity, cold_idle=True)
        runtime = active / 'candidate/bundle/assets/pecm30-md-runtime-test'
        self.assertEqual(runtime.read_bytes().count(b'speech_port=1'), 1)
        config = (active / 'candidate/install/etc/pecm30-speech.ini').read_text()
        self.assertIn('policy=handset-nonbt-cold-idle\n', config)
        self.assertIn('sample-rate=48000\noutput-device=1\n', config)
        self.assertIn('volume=0\n', config)
        manifest = json.loads((active / 'speech-payload.json').read_text())
        rate = manifest['policy']['speech_clock']
        self.assertEqual(rate['modem_pcm_hz'], 48000)
        self.assertFalse(rate['hwsrc'] or rate['negotiated_profile'])
        self.assertEqual(len(rate['handset_sources']), 3)
        self.assertNotIn('speech_clock', BUILD.qualification_policy(False))
        self.assertEqual((active / 'candidate/install' / BUILD.CAPS[1:]).read_bytes(),
                         (active / 'policy/ModemManager-pecm30-speech.conf').read_bytes())
        for directory in (active, self.payload):
            self.assertEqual((directory / 'candidate/install' / BUILD.SHUTDOWN[1:]).read_bytes(),
                             (BUILD.MM / 'pecm30-ims-shutdown.py').read_bytes())

    def test_idle_clock_pins_sources_and_refuses_ambiguous_feature_overrides(self):
        for index, (path, identity) in enumerate((BUILD.RATE_HAL, *BUILD.RATE_OPTIONS)):
            with self.subTest(source=path.name):
                with patch.object(BUILD, 'RATE_HAL' if not index else 'RATE_OPTIONS',
                                  (path, '0' * 64) if not index else ((path, '0' * 64),)):
                    with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
                        BUILD.build(self.directory / 'untrusted', cold_idle=True)
                    self.assertFalse((self.directory / 'untrusted').exists())
        for index, feature in enumerate(('MTK_AUDIODSP_SUPPORT', 'MTK_PHONE_CALL_FIXED_48K_SAMPLERATE',
                                         'MTK_PHONECALL_HWSRC_ENABLE', 'MODEM_PCM_SAMPLE_RATE')):
            with self.subTest(feature=feature):
                content = BUILD.read(*BUILD.RATE_OPTIONS[1]).replace(b'</AudioParamOptions>',
                    f'<Param name="{feature}" value="yes" /></AudioParamOptions>'.encode())
                override = self.directory / ('override-%d.xml' % index)
                BUILD.write(override, content)
                with patch.object(BUILD, 'RATE_OPTIONS', (BUILD.RATE_OPTIONS[0], (override, BUILD.digest(content)))):
                    with self.assertRaisesRegex(ValueError, 'handset (feature|rate override)'):
                        BUILD.check_handset_rate()

    def test_idle_verification_is_self_contained_but_rate_is_not_rehashable(self):
        active = self.directory / 'verified-idle'
        identity = BUILD.build(active, cold_idle=True)['payload']
        original_read = BUILD.read

        def confined_read(path, expected=None):
            Path(os.path.abspath(path)).relative_to(active)
            return original_read(path, expected)

        with patch.object(BUILD, 'read', confined_read):
            self.assertTrue(BUILD.verify(active, identity, cold_idle=True)['verified'])
        path = active / 'speech-payload.json'
        manifest = json.loads(path.read_text())
        manifest['policy']['speech_clock']['modem_pcm_hz'] = 16000
        content = BUILD.canonical(manifest)
        path.write_bytes(content)
        with self.assertRaisesRegex(ValueError, 'policy mismatch'):
            BUILD.verify(active, BUILD.digest(content), cold_idle=True)

    def test_original_startup_verifier_reproduces_old_inventory_failure_and_accepts_new_bundles(self):
        idle = self.directory / 'bootable-idle'
        BUILD.build(idle, cold_idle=True)
        old = BUILD.OUTPUT / 'payload-v3'
        self.assertEqual(BUILD.digest(BUILD.read(old / 'speech-payload.json')),
                         'ba81267e72319d5022ffcad2b01bc8f054a08438fe24915644369d2be2286f24')
        script = '''import os, runpy, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
for name, count in [('old', 12), ('passive', 50), ('idle', 51)]:
    root = Path('/') / name / 'candidate'
    radio = runpy.run_path(str(root / 'bundle/pecm30-radio-boot.py'))
    assert len(radio['INSTALLED_NAMES']) == count
    with patch.object(os, 'uname', return_value=SimpleNamespace(release=sys.argv[1])):
        try:
            manifest = radio['verify_bundle'](root / 'bundle', root / 'install')
        except ValueError as error:
            if name != 'old' or str(error) != 'radio bundle identity or inventory changed':
                raise
            print('old runtime rejected 12 vs 50 installed paths')
        else:
            assert name != 'old' and len(manifest['installed_files']) == count
            print(name, 'runtime verified', count, 'paths and module vermagic/dependencies')
'''
        subprocess.run(['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/', '--ro-bind', '/usr', '/usr',
                        '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin',
                        '--ro-bind', str(old), '/old', '--ro-bind', str(self.payload), '/passive', '--ro-bind', str(idle), '/idle',
                        '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--die-with-parent', '--', '/usr/bin/python3',
                        '-IB', '-c', script, BUILD.KERNEL], timeout=30, check=True)

    def test_verify_is_self_contained_and_does_not_reopen_original_build_inputs(self):
        original_read = BUILD.read

        def confined_read(path, expected=None):
            Path(os.path.abspath(path)).relative_to(self.payload)
            return original_read(path, expected)

        with patch.object(BUILD, 'read', confined_read):
            self.assertTrue(BUILD.verify(self.payload, self.identity)['verified'])

    def test_v1_without_route_guard_and_changed_runtime_lock_definitions_are_rejected(self):
        old = BUILD.OUTPUT / 'payload-v2'
        with self.assertRaises(ValueError):
            BUILD.verify(old, 'fc2eb924698abc7f028c880cc80b8c20b8c0187f8c9132e611907f9f1f349a10')
        manifest = json.loads((self.payload / 'speech-payload.json').read_text())
        manifest['runtime_files'].pop('/run/pecm30-audio/route.lock')
        content = BUILD.canonical(manifest)
        with self.changed('speech-payload.json', content), self.assertRaises(ValueError):
            BUILD.verify(self.payload, BUILD.digest(content))

    def test_reject_plugin_worker_module_monitor_pool_and_floor_corruption(self):
        for name in ('candidate/install' + BUILD.PLUGIN, 'candidate/install' + BUILD.WORKER,
                     'candidate/bundle/assets/pecm30-md-loader.ko',
                     'candidate/install/usr/share/wireplumber/scripts/monitors/alsa.lua',
                     'candidate/install/usr/lib/pecm30-speech/parameters/normal-volume0.bin',
                     'prerequisite/apn/nv-floor/bundle/assets/pecm30-md-stage-start.py', 'boot/normal.img'):
            with self.subTest(name=name):
                content = bytearray((self.payload / name).read_bytes())
                content[len(content) // 2] ^= 1
                with self.changed(name, content), self.assertRaises(ValueError):
                    BUILD.verify(self.payload, self.identity)

    def test_reject_policy_manifest_rehash_does_not_weaken_fixed_contract(self):
        name = 'speech-payload.json'
        for key, value in (('policy', dict(BUILD.POLICY, speech_enabled=True)),
                           ('serial', 'another-device'), ('inputs', {}), ('runtime_directories', {})):
            with self.subTest(key=key):
                manifest = json.loads((self.payload / name).read_text())
                manifest[key] = value
                content = BUILD.canonical(manifest)
                with self.changed(name, content), self.assertRaises(ValueError):
                    BUILD.verify(self.payload, BUILD.digest(content))

    def test_reject_stale_external_identity_and_duplicate_json_keys(self):
        with self.assertRaises(ValueError):
            BUILD.verify(self.payload, '0' * 64)
        content = (self.payload / 'speech-payload.json').read_bytes().replace(b'{', b'{"serial":"wrong",', 1)
        with self.changed('speech-payload.json', content), self.assertRaisesRegex(ValueError, 'duplicate JSON'):
            BUILD.verify(self.payload, BUILD.digest(content))

    def test_reject_symlink_hardlink_permissions_and_unknown_entries(self):
        target = self.payload / 'candidate/install/etc/pecm30-speech.ini'
        parked = self.directory / 'parked.ini'
        target.rename(parked)
        try:
            target.symlink_to(parked)
            with self.assertRaises(ValueError):
                BUILD.verify(self.payload, self.identity)
            target.unlink()
            os.link(parked, target)
            with self.assertRaises(ValueError):
                BUILD.verify(self.payload, self.identity)
            target.unlink()
        finally:
            parked.rename(target)
        for mode in (0o644, 0o660, 0o4600):
            target.chmod(mode)
            try:
                with self.assertRaises(ValueError):
                    BUILD.verify(self.payload, self.identity)
            finally:
                target.chmod(0o600)
        path = self.payload / 'unexpected'
        for directory in (False, True):
            path.mkdir(mode=0o700) if directory else path.touch(mode=0o600)
            try:
                with self.assertRaises(ValueError):
                    BUILD.verify(self.payload, self.identity)
            finally:
                path.rmdir() if directory else path.unlink()

    def test_reject_active_port_and_configuration_even_after_rehash(self):
        name = 'candidate/install/etc/pecm30-speech.ini'
        content = BUILD.DISABLED.replace(b'false', b'true')
        original_manifest = (self.payload / 'speech-payload.json').read_bytes()
        original_bundle = (self.payload / 'candidate/bundle/bundle.json').read_bytes()
        with self.changed(name, content):
            bundle = json.loads(original_bundle)
            bundle['installed_files']['/etc/pecm30-speech.ini'] = BUILD.digest(content)
            with self.changed('candidate/bundle/bundle.json', BUILD.canonical(bundle)):
                manifest = json.loads(original_manifest)
                manifest['files'] = BUILD.inventory(self.payload)
                manifest['files'].pop('speech-payload.json')
                manifest['installed_files']['/etc/pecm30-speech.ini']['sha256'] = BUILD.digest(content)
                content = BUILD.canonical(manifest)
                with self.changed('speech-payload.json', content), self.assertRaises(ValueError):
                    BUILD.verify(self.payload, BUILD.digest(content))

    def test_reject_undeclared_assets_even_after_rehash(self):
        path = self.payload / 'extra.py'
        path.touch(mode=0o600)
        try:
            manifest = json.loads((self.payload / 'speech-payload.json').read_text())
            manifest['files'] = BUILD.inventory(self.payload)
            manifest['files'].pop('speech-payload.json')
            content = BUILD.canonical(manifest)
            with self.changed('speech-payload.json', content), self.assertRaises(ValueError):
                BUILD.verify(self.payload, BUILD.digest(content))
        finally:
            path.unlink()

    def test_reject_installed_path_traversal_before_any_outside_read(self):
        bundle = json.loads((self.payload / 'candidate/bundle/bundle.json').read_text())
        bundle['installed_files']['/../../../../../../etc/passwd'] = '0' * 64
        original_read = BUILD.read

        def confined_read(path, expected=None):
            try:
                Path(os.path.abspath(path)).relative_to(self.payload)
            except ValueError as error:
                raise AssertionError('verifier attempted a read outside the payload') from error
            return original_read(path, expected)

        with self.changed('candidate/bundle/bundle.json', BUILD.canonical(bundle)):
            manifest = json.loads((self.payload / 'speech-payload.json').read_text())
            manifest['files'] = BUILD.inventory(self.payload)
            manifest['files'].pop('speech-payload.json')
            content = BUILD.canonical(manifest)
            with self.changed('speech-payload.json', content), patch.object(BUILD, 'read', confined_read):
                with self.assertRaisesRegex(ValueError, 'unexpected speech installation assets'):
                    BUILD.verify(self.payload, BUILD.digest(content))

    def test_canonical_paths_and_existing_or_external_destination(self):
        for name in ('../escaped', '/absolute', 'double//slash', './relative', 'trailing/'):
            with self.assertRaises(ValueError):
                BUILD.relative(name)
        with patch.object(BUILD, 'inputs', return_value=(None,) * 5):
            for path in (self.payload, ROOT / 'outside-cold-output'):
                with self.assertRaises(ValueError):
                    BUILD.build(path)
        self.assertTrue(BUILD.verify(self.payload, self.identity)['verified'])

    def test_pinned_inputs_and_config_changed_before_output_rejected(self):
        pins = copy.deepcopy(BUILD.PINS)
        pins['mm'] = (pins['mm'][0], '0' * 64)
        output = self.directory / 'rejected'
        with patch.object(BUILD, 'PINS', pins), self.assertRaises(ValueError):
            BUILD.build(output)
        self.assertFalse(output.exists())
        with patch.dict(BUILD.CONFIG_PINS, {'pecm30-speech-media-order.conf': '0' * 64}), self.assertRaises(ValueError):
            BUILD.build(output)
        self.assertFalse(output.exists())

    def test_shared_sources_worker_and_catalog_are_cross_checked(self):
        documents = {name: json.loads((self.payload / 'provenance' / (name + '.json')).read_text()) for name in BUILD.PINS}
        BUILD.coherent_sources(documents)
        for key in ('ims_dlci5_submit_exclusive', 'ims_dlci5_defer_ack', 'ims_dlci5_uncertain_submit_fence'):
            changed = copy.deepcopy(documents)
            del changed['mm'][key]
            with self.assertRaisesRegex(ValueError, 'DLCI5 submission interlocks'):
                BUILD.coherent_sources(changed)
        for key in ('native_apn_receipt_port_bound', 'ims_passive_selection_reports', 'ims_control_original_ports_bound'):
            changed = copy.deepcopy(documents)
            del changed['mm'][key]
            with self.assertRaisesRegex(ValueError, 'original IMS/APN port checks'):
                BUILD.coherent_sources(changed)
        for key in ('ims_pdn_md_counted_address_lists', 'ims_pdn_address_identity_guard',
                    'ims_registration_requires_bearer_terminals'):
            changed = copy.deepcopy(documents)
            del changed['mm'][key]
            with self.assertRaisesRegex(ValueError, 'counted IMS bearer addresses'):
                BUILD.coherent_sources(changed)
        for key in ('ims_sms_original_port_lifetime', 'ims_sms_ack_after_cnmi_terminal',
                    'ims_sms_exclusive_enable', 'ims_sms_uncertain_ack_blocks_reenable',
                    'ims_shutdown_inspection_fence'):
            changed = copy.deepcopy(documents)
            del changed['mm'][key]
            with self.assertRaisesRegex(ValueError, 'SMS command ownership'):
                BUILD.coherent_sources(changed)
        for component, names in BUILD.SHARED_SOURCES.items():
            for name in names:
                changed = copy.deepcopy(documents)
                changed[component]['source'][name] = '0' * 64
                with self.assertRaises(ValueError):
                    BUILD.coherent_sources(changed)
        for component, section, name in (('apn', 'installed', BUILD.WORKER), ('pool', 'files', 'catalog.ini')):
            changed = copy.deepcopy(documents)
            changed[component][section][name] = '0' * 64
            with self.assertRaises(ValueError):
                BUILD.coherent_sources(changed)

    def test_actual_wp_configuration_and_official_0519_rule_merge(self):
        official = BUILD.read(BUILD.OUTPUT / 'official-wp/internal-comp-loader.c',
                              'c1ee2048ceb7ee6cc192ed5e3bfac84f12cd7d9d61791bc101223d22b1adab79')
        start = official.index(b'static gboolean\ncomponent_rule_match_cb ')
        callback = official[start:official.index(b'\nstatic ComponentData *', start)]
        self.assertEqual(BUILD.digest(callback), 'ce62261f9d7f7731b0b53611e72772c71f2969b1a69336eff11c764d114ce412')
        (self.directory / 'component-rule-actual.inc').write_bytes(callback)
        binary = self.directory / 'config-runtime'
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'wireplumber-0.5'], text=True))
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(self.directory), str(ROOT / 'scripts/tests/pecm30-speech-cold-config.c'),
                        '-o', str(binary), *flags], check=True)
        original = BUILD.read(ROOT / 'out/pecm30-rootfs/staging/usr/share/wireplumber/wireplumber.conf',
                              '9a886bc8b4e7f2bced130cfd57312658ff983596b1c81c2124f46652894b3a53')
        results = []
        for enabled in (False, True):
            configuration = self.directory / ('with-gate.conf' if enabled else 'original.conf')
            configuration.write_bytes(original)
            if enabled:
                fragments = Path(str(configuration) + '.d')
                fragments.mkdir()
                shutil.copyfile(ROOT / 'scripts/pecm30-speech-media-order.conf', fragments / '60-media.conf')
            result = subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc',
                                     '--tmpfs', '/tmp', '--unshare-net', '--die-with-parent', '--', str(binary), str(configuration)],
                                    check=True, capture_output=True, text=True, timeout=20)
            results.append([line.split('\t') for line in result.stdout.splitlines()])
        before, after = results
        self.assertEqual(len(after), len(before) + 1)
        for previous, current in zip(before, after):
            if previous[0] != 'monitor.alsa':
                self.assertEqual(previous, current)
                continue
            self.assertEqual(previous[:3], current[:3])
            self.assertEqual(previous[4:], current[4:])
            self.assertEqual(re.findall(r'[\w.-]+', current[3]),
                             re.findall(r'[\w.-]+', previous[3]) + ['support.pecm30-speech-media-gate'])
            self.assertIn('support.client-context', current[3])
            self.assertIn('support.lua-scripting', current[3])
        gate = after[-1]
        self.assertEqual(gate[:3], ['support.pecm30-speech-media-gate',
                                   'libwireplumber-module-pecm30-speech-media-gate', 'module'])
        self.assertEqual(re.findall(r'[\w.-]+', gate[3]), ['support.reserve-device'])

    def test_capability_dropin_resets_merged_sets_and_is_not_installed(self):
        content = (self.payload / 'policy/ModemManager-pecm30-speech.conf').read_text()
        bounding = []
        ambient = []
        for line in content.splitlines():
            if line.startswith('CapabilityBoundingSet='):
                value = line.partition('=')[2].split()
                bounding = bounding + value if value else []
            if line.startswith('AmbientCapabilities='):
                value = line.partition('=')[2].split()
                ambient = ambient + value if value else []
        self.assertEqual(set(bounding), {'CAP_NET_ADMIN', 'CAP_SYS_ADMIN', 'CAP_SYS_RAWIO', 'CAP_SETUID', 'CAP_SETGID'})
        self.assertEqual(ambient, [])
        self.assertIn('NoNewPrivileges=yes', content)
        self.assertFalse((self.payload / 'candidate/install/etc/systemd/system/ModemManager.service.d/60-pecm30-speech.conf').exists())

    def test_real_kernel_root_exec_in_private_capability_namespace(self):
        binary = self.directory / 'capability-runtime'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        str(ROOT / 'scripts/tests/pecm30-speech-cold-capabilities.c'), '-o', str(binary)], check=True)
        result = subprocess.run(['unshare', '-Ur', 'bwrap', '--cap-add', 'ALL', '--ro-bind', '/', '/',
                                 '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--unshare-net',
                                 '--die-with-parent', '--', str(binary), '--prepare'],
                                check=True, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.stdout.strip(), 'root exec: E/P/B=0x2210c0 I/A=0 NNP=1')

    def test_systemd_verifier_accepts_reset_dropin_without_starting_a_unit(self):
        unit = self.directory / 'speech-qualification.service'
        unit.write_text('[Service]\nExecStart=/usr/bin/true\nUser=root\n'
                        'CapabilityBoundingSet=CAP_NET_ADMIN CAP_SYS_ADMIN\nNoNewPrivileges=true\n')
        dropins = self.directory / 'speech-qualification.service.d'
        dropins.mkdir()
        dropin = dropins / '60-speech.conf'
        shutil.copyfile(self.payload / 'policy/ModemManager-pecm30-speech.conf', dropin)
        environment = dict(os.environ, SYSTEMD_UNIT_PATH=str(self.directory) + ':/usr/lib/systemd/system',
                           SYSTEMD_LOG_TARGET='console', SYSTEMD_LOG_LEVEL='warning')
        result = subprocess.run(['systemd-analyze', 'verify', '--man=no', str(unit)],
                                check=True, capture_output=True, text=True, timeout=20, env=environment)
        self.assertNotIn('Failed to parse', result.stderr)
        self.assertNotIn('Unknown', result.stderr)
        content = dropin.read_text()
        dropin.write_text(content + 'CapabilityBoundingSet=PECM30_INVALID_CAPABILITY\n')
        try:
            result = subprocess.run(['systemd-analyze', 'verify', '--man=no', str(unit)],
                                    capture_output=True, text=True, timeout=20,
                                    env=dict(environment, SYSTEMD_LOG_LEVEL='debug'))
            self.assertIn('PECM30_INVALID_CAPABILITY', result.stderr)
        finally:
            dropin.write_text(content)


if __name__ == '__main__':
    unittest.main()
