#!/usr/bin/env python3
"""Read the native backend's real MM publication from a separate isolated process."""

import json
import faulthandler
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def build():
    builder = runpy.run_path(str(HERE / 'build-pecm30-ims-speech-handoff.py'))
    work = builder['WORK']
    stage = work / 'stage-v1'
    builder['STACK']['publish'](stage, *builder['inputs'](), True)
    fixture = runpy.run_path(str(HERE / 'test-pecm30-speech-backend.py'))
    runtime = (HERE / 'tests/pecm30-speech-backend-runtime.c').read_text()
    runtime = runtime.replace('.epoch = 3', '.epoch = 1').replace('uint32 3>, \'generation', 'uint32 1>, \'generation')
    runtime = runtime.replace('config.speech, 3, 9,', 'config.speech, 1, 9,')
    runtime = builder['once'](runtime, 'int main (int count, char **arguments)',
                              '#include "pecm30-ims-speech-handoff.inc"\nint main (int count, char **arguments)')
    runtime = builder['once'](runtime, '    return g_test_run ();',
                              '    g_test_add_func ("/handoff", test_sealed_handoff);\n    return g_test_run ();')
    backend = (HERE / 'pecm30-speech-backend.c').read_text()
    backend = builder['once'](backend, '    self->ownership_receipt = descriptor;', '''    self->ownership_receipt = descriptor;
    printf ("PUBLISH %s held-v1 %u %u %llu %llu %u %u %u %u\\n", phase, self->kernel.call.epoch,
        self->kernel.call.generation, (unsigned long long) self->kernel.call.call_id,
        (unsigned long long) self->kernel.call.transaction_id, self->kernel.call.phase, self->kernel.call.flags,
        self->kernel.call.pending_id, self->kernel.call.last_ack_id);
    fflush (stdout);
    g_assert_cmpint (getchar (), ==, 'y');''')
    profiles = ROOT / 'out/pecm30-ims-speech-pack-20261211/profiles-v1'
    flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0', 'alsa'], text=True))
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        directory = Path(scratch)
        (directory / 'pecm30-speech-backend.c').write_text(backend)
        (directory / 'runtime.c').write_text(runtime)
        binary = directory / 'runtime'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', HERE, '-I', HERE / 'tests', directory / 'runtime.c',
                        *(HERE / name for name in fixture['SOURCES']), '-o', binary, *flags], check=True,
                       env=dict(os.environ, TMPDIR=scratch))
        subprocess.run(['unshare', '-Ur', 'bwrap', '--unshare-all', '--die-with-parent', '--new-session',
                        '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64',
                        '--symlink', 'usr/bin', '/bin', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/run',
                        '--tmpfs', '/var/lib', '--tmpfs', '/tmp', '--tmpfs', '/etc', '--clearenv', '--setenv', 'PATH', '/usr/bin',
                        '--setenv', 'LC_ALL', 'C', '--setenv', 'TMPDIR', '/run', '--setenv', 'HOME', '/run',
                        '--setenv', 'PECM30_SPEECH_TEST_PROFILES', '/run/profiles', '--ro-bind', profiles, '/run/profiles',
                        '--ro-bind', binary, '/run/runtime', '--ro-bind', stage / 'delta-v1/isolated', '/run/isolated',
                        '--ro-bind', __file__, '/run/test.py', '--chdir', '/run', '/usr/bin/python3', '-IB', '/run/test.py'],
                       check=True, timeout=65)


class Handoff(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.getuid(), 0)
        for path in ('/sys/module', '/dev/ccci_aud', '/dev/net/tun', '/dev/snd', '/run/dbus'):
            self.assertFalse(os.path.lexists(path))
        self.network = runpy.run_path('/run/isolated/pecm30-ims-private.py')['NET']
        self.proof = self.network.ColdSpeech
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        self.proof.device = Path(os.ttyname(slave))
        self.proof.device.chmod(0o600)
        number = self.proof.device.stat().st_rdev
        self.proof.endpoint = Path('/run/device')
        self.proof.endpoint.write_text(f'{os.major(number)}:{os.minor(number)}')
        self.proof.config = Path('/run/config')
        self.proof.config.write_text(self.proof.policy)
        self.proof.runs = Path('/run/runs')
        self.boot = str(uuid.uuid4())
        self.params = dict(speech_port='Y', speech_client='Y', speech_released='N', speech_online='Y',
                           speech_fault='0', speech_epoch='1', resource_generation='9', ims_stop_enabled='Y',
                           ims_stop_stage='0', ims_stop_error='0', ims_speech_state='claimed-idle')
        self.view = SimpleNamespace(binding='backend-physical-test', parameter=lambda module, name: self.params[name],
                                    modules=self.network.SessionIdentity.modules, read=self.network.SessionIdentity.read)
        log = self.proof.runs / self.boot / 'runtime/at.log'
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps(dict(transport='ttyCCCI0', binding=self.view.binding, completed=3,
                                       tty_tx_sent=18, released=True)))
        failure = self._testMethodName.removeprefix('test_failure_') if self._testMethodName.startswith('test_failure_') else ''
        self.child = subprocess.Popen(['/run/runtime', '-p', '/handoff'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      text=True, env=dict(os.environ, REPLAY_PTY=str(self.proof.device), REPLAY_FAILURE=failure))
        self.addCleanup(self.stop)
        self.arguments = self.view, Path('/proc', str(self.child.pid)), self.boot, '9'
        self.proof.directory = Path(self.next_line('ROOT ').split()[1])
        self.intent = self.proof.directory / 'intent'
        self.assertEqual(self.next_record(), 'channel-idle')
        self.guard = self.network.SpeechHandoff(*self.arguments)

    def stop(self):
        if self.child.poll() is None:
            self.child.kill()
        self.child.stdin.close()
        self.child.stdout.close()
        self.child.wait(timeout=4)
        media = Path('/var/lib/pecm30-speech-media')
        if media.is_dir():
            shutil.rmtree(media)

    def next_line(self, prefix):
        for line in self.child.stdout:
            if line.startswith(prefix):
                return line.strip()
        self.fail('missing journal event ' + prefix)

    def next_record(self):
        label, phase, owner = self.next_line('PUBLISH ').split(' ', 2)
        self.params['ims_speech_owner'] = owner
        self.params['ims_speech_state'] = 'claimed-idle' if phase == 'channel-idle' else 'unconfirmed'
        return phase

    def resume(self):
        self.child.stdin.write('y')
        self.child.stdin.flush()

    def test_complete_handoff(self):
        sparse = self.network.SpeechHandoff(*self.arguments)
        finished = 0
        active = 0
        while finished < 2:
            self.resume()
            phase = self.next_record()
            self.guard.check(*self.arguments)
            self.assertEqual(phase, self.guard.publication[1])
            if phase == 'call-active':
                active += 1
                with self.assertRaises(self.network.InterfaceError):
                    self.network.SpeechHandoff(*self.arguments)
            if phase == 'call-idle':
                sparse.check(*self.arguments)
                finished += 1
        self.assertEqual(active, 2)
        print('real committed journal sequence through two cycles:', self.guard.publication[0], flush=True)
        self.resume()
        self.next_line('REVOKED')
        with self.assertRaises(self.network.InterfaceError):
            self.network.SpeechPublication.sealed(self.arguments[1])
        self.assertFalse(self.intent.exists())
        self.resume()
        self.assertEqual(self.child.wait(timeout=4), 0)

    def reject(self):
        with self.assertRaises(self.network.InterfaceError):
            self.guard.check(*self.arguments)
        with self.assertRaisesRegex(self.network.InterfaceError, 'already lost'):
            self.guard.check(*self.arguments)

    def test_same_bytes_different_inode(self):
        replacement = self.proof.directory / 'replacement'
        replacement.write_bytes(self.intent.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(self.intent)
        self.reject()

    def test_inplace_mutation(self):
        self.intent.write_bytes(self.intent.read_bytes().replace(b'channel-idle', b'channel-busy'))
        self.reject()

    def test_changed_directory(self):
        stray = self.proof.directory / 'stray'
        stray.touch()
        stray.unlink()
        self.reject()

    def failure(self):
        self.resume()
        self.next_line('FAULT')
        self.assertTrue(self.intent.is_file())
        self.reject()

    def test_failure_fault(self):
        self.failure()

    def test_failure_unlock(self):
        self.failure()

    def test_failure_duplicate(self):
        self.failure()

    def test_failure_unsealed(self):
        self.failure()

    def test_publication_during_observation(self):
        original = self.proof.descriptors
        samples = []

        def advance(process, targets):
            if not samples:
                self.resume()
                self.assertEqual(self.next_record(), 'parameter-copy-intent')
            samples.append(self.params['ims_speech_owner'])
            return original(process, targets)

        with patch.object(self.proof, 'descriptors', side_effect=advance):
            self.guard.check(*self.arguments)
        self.assertEqual(len(samples), 2)
        self.assertEqual(self.guard.publication[0:2], (3, 'parameter-copy-intent'))

    def test_changed_generation(self):
        self.params['ims_speech_owner'] = 'held-v1 1 8 0 0 0 1 0 0'
        self.reject()

    def test_kernel_advance_without_commit(self):
        self.params['ims_speech_owner'] = 'held-v1 1 9 1 1 3 1 0 44832'
        self.reject()

    def test_unconfirmed_is_not_ownership(self):
        self.params['ims_speech_owner'] = 'unconfirmed'
        self.reject()


if __name__ == '__main__':
    os.umask(0o077)
    if HERE == Path('/run'):
        faulthandler.dump_traceback_later(15, exit=True)
        assert os.environ.get('PECM30_SPEECH_TEST_PROFILES') == '/run/profiles'
        assert not Path('/etc/passwd').exists() and not Path('/sys/module').exists()
        Path('/etc/passwd').write_text('root:x:0:0:root:/run:/bin/sh\n')
        Path('/etc/group').write_text('root:x:0:\n')
        unittest.main(verbosity=2)
    else:
        build()
