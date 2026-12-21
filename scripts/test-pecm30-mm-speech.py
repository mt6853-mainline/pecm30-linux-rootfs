#!/usr/bin/env python3
"""Validate native MM speech hooks, IMS cleanup ordering and private IPC locally, without a live audio backend."""

import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('mm_speech_build', ROOT / 'scripts/build-pecm30-mm-speech.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class NativeSpeechTests(unittest.TestCase):
    def test_generated_shutdown_requires_an_exact_passive_or_retired_speech_owner(self):
        specification = importlib.util.spec_from_file_location('shutdown_fixture', ROOT / 'scripts/test-pecm30-ims-shutdown.py')
        fixture = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(fixture)
        with tempfile.TemporaryDirectory(prefix='speech-exit-', dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            BUILD.build(candidate)
            specification = importlib.util.spec_from_file_location('speech_exit', candidate / 'pecm30-ims-shutdown.py')
            helper = importlib.util.module_from_spec(specification)
            specification.loader.exec_module(helper)
            status = fixture.clean_status()
            with self.assertRaises(ValueError):
                helper.status_generation(status, clean=True)
            for attached in (True, False):
                speech = {name: fixture.value('b', enabled) for name, enabled in {
                    'backend-attached': attached, 'start-inhibited': True, 'shutdown-requested': True,
                    'operation-pending': False, 'attempted': attached, 'call-quiet-known': attached,
                    'normal-channel-release-supported': attached, 'channel-retired': attached, 'audio-ready': False}.items()}
                speech['phase'] = fixture.value('s', 'idle' if attached else 'unconfigured')
                speech['cold-platform'] = fixture.value('a{sv}', {'state': fixture.value('s', 'claimed-idle' if attached else 'passive')})
                status['data'][0]['speech-audio'] = fixture.value('a{sv}', speech)
                self.assertEqual(helper.status_generation(status, clean=True), 7)
                for key in ('backend-attached', 'start-inhibited', 'shutdown-requested', 'operation-pending',
                            'normal-channel-release-supported', 'channel-retired', 'audio-ready'):
                    with self.subTest(key=key, attached=attached):
                        speech[key]['data'] = not speech[key]['data']
                        with self.assertRaises(ValueError):
                            helper.status_generation(status, clean=True)
                        speech[key]['data'] = not speech[key]['data']
                speech['cold-platform']['data']['state']['data'] = 'failed'
                with self.assertRaises(ValueError):
                    helper.status_generation(status, clean=True)

    def test_actual_hooks_physical_owner_proxy_and_disable_barrier_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='mm-speech-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source = (ROOT / 'scripts/mm-speech-pecm30.c').read_text()
            (directory / 'mm-speech-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            binary = directory / 'mm-speech-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), '-I', str(directory),
                            str(ROOT / 'scripts/tests/pecm30-mm-speech-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)

    def test_generated_controllers_and_private_bus_with_actual_speech_bridge(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='mm-speech-ims-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            for name, implementation in (
                ('ims-actual.inc', 'mm-ims-pecm30.c'),
                ('ims-bearer-actual.inc', 'mm-ims-bearer-pecm30.c'),
                ('ims-control-actual.inc', 'mm-ims-control-pecm30.c'),
                ('ims-dbus-actual.inc', 'mm-ims-dbus-pecm30.c'),
            ):
                source = (candidate / implementation).read_text()
                source = source.replace('#include "mm-speech-ims-pecm30.inc"', (candidate / 'mm-speech-ims-pecm30.inc').read_text())
                source = re.sub(r'^#include[^\n]*\n', '', source, flags=re.M)
                if name == 'ims-actual.inc':
                    bridge = re.sub(r'^#include[^\n]*\n', '', (candidate / 'mm-speech-pecm30.c').read_text(), flags=re.M)
                    source = ('#include "pecm30-speech-lifecycle.c"\n'
                              'typedef GObject MMIfaceModemVoice;\ntypedef GObject MMCallAudioFormat;\n'
                              '#define MM_IFACE_MODEM_VOICE(owner) G_OBJECT (owner)\n' + bridge + source)
                (directory / name).write_text(source)
            (directory / 'ims-shutdown-actual.inc').write_text((candidate / 'mm-ims-shutdown-pecm30.inc').read_text())
            api_fixture = (ROOT / 'scripts/tests/pecm30-ims-dbus-runtime.c').read_text()
            self.assertEqual(api_fixture.count('\nmain (int argc, char **argv)'), 1)
            (directory / 'ims-dbus-fixture.inc').write_text(api_fixture.replace('\nmain (int argc, char **argv)',
                                                                                 '\ninherited_ims_api_main (int argc, char **argv)'))
            for runtime in ('pecm30-ims-runtime.c', 'pecm30-ims-dbus-runtime.c', 'pecm30-ims-speech-shutdown-runtime.c',
                            'pecm30-ims-speech-dbus-runtime.c'):
                with self.subTest(runtime=runtime):
                    binary = directory / runtime.removesuffix('.c')
                    sources = [str(ROOT / 'scripts/tests' / runtime)]
                    if 'dbus' in runtime:
                        sources.append(str(candidate / 'pecm30-ims-dbus-generated.c'))
                    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                                    '-I', str(directory), '-I', str(candidate), '-I', str(ROOT / 'scripts'),
                                    '-I', str(ROOT / 'scripts/tests'),
                                    *sources, '-o', str(binary), *flags], check=True)
                    subprocess.run([str(binary)], env=dict(os.environ, TMPDIR=str(directory)), check=True, timeout=60)

    def test_generated_candidate_preserves_ims_base_and_reports_no_hardware_backend(self):
        with tempfile.TemporaryDirectory(prefix='mm-speech-build-', dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            manifest = BUILD.build(candidate)
            base_specification = importlib.util.spec_from_file_location('speech_base_test', ROOT / 'scripts/build-pecm30-ims-core.py')
            base = importlib.util.module_from_spec(base_specification)
            base_specification.loader.exec_module(base)
            baseline = Path(directory) / 'baseline'
            base.build(baseline)
            changed = {'mm-plugin-pecm30.c', 'mm-ims-pecm30.c', 'mm-ims-control-pecm30.c',
                       'mm-ims-dbus-pecm30.c', 'pecm30-ims-shutdown.py',
                       'build-pecm30-modemmanager-plugin.sh', 'source-manifest.json'}
            addition = (ROOT / 'scripts/pecm30-speech-shutdown.py.inc').read_text().rstrip() + '\n'
            helper = (candidate / 'pecm30-ims-shutdown.py').read_text()
            self.assertEqual(helper.count(addition), 1)
            self.assertEqual(helper.replace(addition, ''), (baseline / 'pecm30-ims-shutdown.py').read_text())
            self.assertEqual((candidate / 'mm-ims-dbus-pecm30.c').read_text().count('pecm30_mm_speech_retire ('), 1)
            for path in baseline.iterdir():
                if path.name not in changed:
                    self.assertEqual(path.read_bytes(), (candidate / path.name).read_bytes(), path.name)
            for name, digest in manifest['candidate_source'].items():
                self.assertEqual(hashlib.sha256((candidate / name).read_bytes()).hexdigest(), digest, name)
            for key in ('hardware_access', 'live_deployment', 'voice_audio_implemented', 'native_speech_backend_installed',
                        'native_speech_enabled_by_default', 'native_speech_hardware_validated',
                        'native_speech_shutdown_coverage_complete',
                        'native_speech_transport_automatic_open', 'native_speech_prepare_automatic_run',
                        'native_speech_route_automatic_open',
                        'native_speech_maintenance_retire_wired',
                        'native_speech_media_gate_bundle_integrated',
                        'native_speech_pcm_automatic_open', 'native_speech_ucm_route_backend_implemented',
                        'native_speech_reservation_automatic_acquire',
                        'native_speech_media_guard_automatic_acquire', 'native_speech_media_rootfs_files_installed',
                        'native_speech_session_automatic_resolve',
                        'native_speech_session_capabilities_changed'):
                self.assertFalse(manifest[key], key)
            self.assertTrue(manifest['native_speech_setup_cleanup_hooks'])
            self.assertTrue(manifest['native_speech_before_ims_disable'])
            self.assertTrue(manifest['native_speech_disable_start_guard'])
            self.assertTrue(manifest['native_speech_control_stop_barrier'])
            self.assertTrue(manifest['native_speech_recovery_barrier'])
            self.assertTrue(manifest['native_speech_transport_implemented'])
            self.assertTrue(manifest['native_speech_terminal_release_primitive_implemented'])
            self.assertTrue(manifest['native_speech_parameter_pool_implemented'])
            self.assertTrue(manifest['native_speech_prepare_implemented'])
            self.assertTrue(manifest['native_speech_hostless_pcm_implemented'])
            self.assertTrue(manifest['native_speech_alsa_route_implemented'])
            self.assertTrue(manifest['native_speech_concrete_backend_ops_implemented'])
            self.assertTrue(manifest['native_speech_durable_route_checkpoint_implemented'])
            self.assertTrue(manifest['native_speech_durable_media_latch_implemented'])
            self.assertTrue(manifest['native_speech_wireplumber_gate_attestation_implemented'])
            self.assertTrue(manifest['native_speech_backend_automatic_bind'])
            self.assertTrue(manifest['native_speech_backend_requires_cold_opt_in'])
            self.assertTrue(manifest['native_speech_platform_factory_implemented'])
            self.assertTrue(manifest['native_speech_media_gate_bundle_required'])
            self.assertTrue(manifest['native_speech_backend_async_fault_bridge_implemented'])
            self.assertTrue(manifest['native_speech_media_ownership_barrier_implemented'])
            self.assertTrue(manifest['native_speech_explicit_backend_retire_implemented'])
            self.assertTrue(manifest['native_speech_normal_channel_release_supported'])
            self.assertTrue(manifest['native_speech_prepare_shutdown_terminal'])
            self.assertTrue(manifest['native_speech_reservation_implemented'])
            self.assertTrue(manifest['native_speech_media_guard_implemented'])
            self.assertTrue(manifest['native_speech_media_pcm_availability_implemented'])
            self.assertTrue(manifest['native_speech_jack_helper_cooperation_implemented'])
            self.assertTrue(manifest['native_speech_session_identity_implemented'])
            self.assertTrue(manifest['native_speech_session_connector_implemented'])
            for name, entry in manifest['native_speech_media_rootfs_sources'].items():
                self.assertEqual(hashlib.sha256((candidate / name).read_bytes()).hexdigest(), entry['sha256'])
            compiler = (candidate / 'build-pecm30-modemmanager-plugin.sh').read_text()
            self.assertIn('--sysroot="$alsa_sysroot"', compiler)
            self.assertIn('"$output/pecm30-speech-pcm.c"', compiler)
            self.assertIn('"$output/pecm30-speech-reservation.c"', compiler)
            self.assertIn('"$output/pecm30-speech-media-guard.c"', compiler)
            self.assertIn('"$output/pecm30-speech-session.c"', compiler)
            self.assertIn('"$output/pecm30-speech-bus.c"', compiler)
            self.assertIn('-lasound', compiler)
            plugin = (candidate / 'mm-plugin-pecm30.c').read_text()
            for hook in ('setup_in_call_audio_channel', 'cleanup_in_call_audio_channel'):
                self.assertIn('iface->' + hook + ' = pecm30_mm_speech_', plugin)
                self.assertIn('iface->' + hook + '_finish = pecm30_mm_speech_', plugin)
            self.assertLess(plugin.index('pecm30_mm_speech_dispose ('), plugin.index('pecm30_ims_dispose ('))
            self.assertIn('base_modem_class->disable = disable_with_speech;', plugin)
            self.assertIn('base_modem_class->disable_finish = disable_with_speech_finish;', plugin)
            observer = (candidate / 'mm-ims-pecm30.c').read_text()
            self.assertIn('"speech-audio", speech', observer)
            self.assertNotIn('pecm30_mm_speech_bind (', plugin)
            self.assertNotIn('pecm30_speech_transport_new (', plugin)
            self.assertNotIn('pecm30_speech_prepare_new (', plugin)
            self.assertNotIn('pecm30_speech_pcm_new (', plugin)
            self.assertNotIn('pecm30_speech_reservation_new (', plugin)
            self.assertNotIn('pecm30_speech_reservation_new_for_session (', plugin)
            self.assertNotIn('pecm30_speech_media_guard_new (', plugin)
            self.assertNotIn('pecm30_speech_session_new (', plugin)
            for forbidden in ('EIMSCFG=', 'CMGS=', 'ATD', 'CGACT=', 'EAPNACT=', '/dev/', 'system ('):
                self.assertNotIn(forbidden, observer)
                self.assertNotIn(forbidden, (candidate / 'pecm30-speech-lifecycle.c').read_text())
            self.assertNotIn('g_timeout_add', (candidate / 'pecm30-speech-lifecycle.c').read_text())

    def test_builder_rejects_overwrite_and_outputs_outside_workspace_out(self):
        with tempfile.TemporaryDirectory(prefix='mm-speech-path-', dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            BUILD.build(candidate)
            initial = {path.name: path.read_bytes() for path in candidate.iterdir()}
            with self.assertRaises(FileExistsError):
                BUILD.build(candidate)
            self.assertEqual(initial, {path.name: path.read_bytes() for path in candidate.iterdir()})
            with self.assertRaises(ValueError):
                BUILD.build(ROOT / 'not-an-output-directory')
            self.assertFalse((ROOT / 'not-an-output-directory').exists())

    def test_official_voice_layer_does_not_turn_hook_errors_into_audio_success_proof(self):
        source = (ROOT / 'reference/ModemManager-1.24.2/src/mm-iface-modem-voice.c').read_text()
        for name in ('setup_in_call_audio_channel_ready', 'cleanup_in_call_audio_channel_ready'):
            section = source[source.index('\n' + name + ' ('):]
            section = section[:section.index('\nstatic ')]
            self.assertIn('g_clear_error (&error)', section)
            self.assertRegex(section, r'in_call_(?:setup|cleanup)_context_step \(task\)')
        source = (ROOT / 'scripts/mm-speech-pecm30.c').read_text()
        self.assertIn('*audio_port = NULL;', source)
        self.assertIn('*audio_format = NULL;', source)


if __name__ == '__main__':
    unittest.main()
