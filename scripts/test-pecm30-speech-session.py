#!/usr/bin/env python3
"""Validate the read-only logind identity resolver on private root-UID buses and real isolated runtime directories."""

import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SpeechSessionTests(unittest.TestCase):
    def test_candidate_does_not_equate_identity_with_an_authenticated_audio_connection(self):
        specification = importlib.util.spec_from_file_location('session_builder_test', ROOT / 'scripts/build-pecm30-speech-session.py')
        builder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(builder)
        with tempfile.TemporaryDirectory(prefix='speech-session-build-', dir=ROOT / 'out') as temporary:
            output = Path(temporary) / 'candidate'
            manifest = builder.build(output)
            for field in ('trusted_session_identity_implemented', 'logind_unique_root_owner_verified',
                          'active_seat0_graphical_user_required', 'runtime_directory_uses_opath', 'identity_is_not_bus_connection',
                          'explicit_bus_handoff_primitive_implemented', 'handoff_uses_dedicated_uid_child',
                          'cross_uid_connector_implemented',
                          'bus_handoff_requires_setuid_setgid', 'bus_handoff_requires_no_new_privileges'):
                self.assertTrue(manifest[field], field)
            for field in ('runtime_directory_contents_read', 'private_socket_identity_verified',
                          'user_bus_authenticated', 'automatic_session_resolution', 'session_capabilities_changed',
                          'bus_handoff_automatic', 'bus_handoff_helper_installed', 'bus_handoff_requires_dac_or_kill',
                          'media_ownership_barrier_implemented', 'hardware_validated', 'deployed'):
                self.assertFalse(manifest[field], field)
            for name, checksum in manifest['source'].items():
                self.assertEqual(builder.digest(output / name), checksum)
            self.assertEqual(manifest, json.loads((output / 'session-manifest.json').read_text()))

    def test_identity_never_claims_session_authentication_or_audio(self):
        source = (ROOT / 'scripts/pecm30-speech-session.c').read_text()
        for forbidden in ('g_getenv', 'g_get_user_runtime_dir', 'g_bus_get', 'setresuid', 'chmod (', 'chown (',
                          'snd_pcm_', 'snd_use_case_', 'RequestName', 'RequestRelease'):
            self.assertNotIn(forbidden, source)
        self.assertIn('O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW', source)
        for field in ('socket-validated', 'transport-authenticated', 'audio-ready'):
            self.assertIn('"' + field + '", g_variant_new_boolean (FALSE)', source)

    def test_real_private_bus_root_credentials_session_selection_and_runtime_fds_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-session-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            binary = directory / 'session-runtime'
            subprocess.run([
                'cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-session-runtime.c'),
                '-o', str(binary), *flags,
            ], check=True)
            subprocess.run([
                'bwrap', '--die-with-parent', '--unshare-user', '--uid', '0', '--gid', '0',
                '--ro-bind', '/', '/', '--bind', str(directory), str(directory),
                '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/run', '--dir', '/run/user', '--tmpfs', '/tmp',
                '--unshare-net', '--setenv', 'TMPDIR', str(directory), '--', str(binary),
            ], check=True, timeout=35)


if __name__ == '__main__':
    unittest.main()
