#!/usr/bin/env python3
"""Test real native WP actions/file watches and the complete derived Lua monitor using explicit SPA fixtures."""

import hashlib
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('media_gate_builder', ROOT / 'scripts/build-pecm30-speech-media-gate.py')
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)


class MediaGateTests(unittest.TestCase):
    def test_pinned_complete_lua_monitor_with_explicit_spa_and_reservation_fixtures(self):
        with tempfile.TemporaryDirectory(prefix='speech-policy-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            manifest = BUILD.build(directory / 'candidate')
            for name, digest in manifest['source'].items():
                self.assertEqual(hashlib.sha256((directory / 'candidate' / name).read_bytes()).hexdigest(), digest)
            for key in ('default_enabled', 'deployed', 'hardware_access', 'hardware_validated',
                        'all_raw_alsa_clients_excluded'):
                self.assertFalse(manifest[key])
            self.assertTrue(manifest['live_wireplumber_attestation_implemented'])
            subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc',
                            '--tmpfs', '/tmp', '--unshare-net', '--die-with-parent', '--', 'lua',
                            str(ROOT / 'scripts/tests/pecm30-speech-media-policy-runtime.lua'),
                            str(directory / 'candidate/alsa.lua')], check=True, timeout=20)

    def test_actual_wireplumber_native_plugin_and_real_filesystem_monitor(self):
        self._run_native('pecm30-wireplumber-media-gate-runtime')

    def test_real_native_plugin_and_attestation_on_private_bus_with_systemd_adapter_fixture(self):
        self._run_native('pecm30-speech-media-attestation-runtime')

    def _run_native(self, runtime):
        with tempfile.TemporaryDirectory(prefix='speech-wp-gate-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            gate = directory / 'gate'
            gate.mkdir(mode=0o2750)
            gate.chmod(0o2750)
            (gate / 'owner.lock').touch(mode=0o640)
            (gate / 'owner.lock').chmod(0o640)
            group = directory / 'group'
            group.write_text('root:x:0:\naudio:x:0:\n')
            configuration = directory / 'pipewire'
            configuration.mkdir()
            (configuration / 'client.conf').write_text('context.properties = {}\ncontext.spa-libs = {}\ncontext.modules = []\n')
            binary = directory / 'wp-gate-runtime'
            checker = directory / 'media-check'
            flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'wireplumber-0.5'], text=True))
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests' / (runtime + '.c')),
                            str(ROOT / 'scripts/pecm30-speech-session.c'), str(ROOT / 'scripts/pecm30-speech-bus.c'),
                            str(ROOT / 'scripts/pecm30-speech-media-latch.c'), '-o', str(binary), *flags], check=True)
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/pecm30-speech-media-check.c'),
                            str(ROOT / 'scripts/pecm30-speech-media-latch.c'), '-o', str(checker), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
                            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin',
                            '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64',
                            '--ro-bind', '/etc', '/etc', '--ro-bind', '/home', '/home', '--bind', temporary, temporary,
                            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/run',
                            '--dir', '/var', '--dir', '/var/lib', '--dir', '/var/lib/pecm30-speech-media',
                            '--bind', str(gate), '/var/lib/pecm30-speech-media', '--ro-bind', str(group), '/etc/group',
                            '--unshare-net', '--die-with-parent', '--', 'sh', '-c',
                            'set -eu; "$1"; if "$1" unexpected; then exit 2; else test "$?" = 64; fi; '
                            'touch /var/lib/pecm30-speech-media/blocked; '
                            'if "$1"; then exit 3; else test "$?" = 75; fi; '
                            'rm /var/lib/pecm30-speech-media/blocked; exec "$2"',
                            'media-gate-fixture', str(checker), str(binary)], check=True, timeout=20,
                           env=dict(os.environ, TMPDIR=temporary, XDG_RUNTIME_DIR='/run',
                                    PECM30_WP_ACTION_TEST=str(ROOT / 'scripts/tests/pecm30-speech-media-native-actions.lua'),
                                    PIPEWIRE_CONFIG_DIR=str(configuration), PIPEWIRE_CONFIG_NAME='client.conf'))


if __name__ == '__main__':
    unittest.main()
