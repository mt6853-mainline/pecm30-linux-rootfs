#!/usr/bin/env python3
"""Test an explicit one-shot UID handoff on isolated real user buses, without touching media or modem hardware."""

import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = '/run/pecm30-bus-helper'
RUNTIME = Path('/run/user/1000')


class NamespaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.geteuid() == 0
        assert len(Path('/proc/self/uid_map').read_text().splitlines()) >= 2
        assert not Path('/dev/snd').exists()
        assert Path('/proc/self/ns/net').readlink() != cls.host_network
        shutil.copyfile(cls.helper_source, HELPER)
        os.chmod(HELPER, 0o700)
        shutil.copyfile(Path(__file__).resolve(), '/run/bus-test-runner.py')
        os.chmod('/run/bus-test-runner.py', 0o644)
        RUNTIME.mkdir(parents=True, mode=0o700)
        RUNTIME.parent.chmod(0o755)
        os.chown(RUNTIME, 1000, 1000)
        cls.child = None

    def tearDown(self):
        if self.child:
            self.child.terminate()
            self.child.communicate(timeout=3)
            self.child = None
        for name in ('bus', 'real-bus'):
            (RUNTIME / name).unlink(missing_ok=True)
        RUNTIME.chmod(0o700)
        os.chmod(HELPER, 0o700)

    def daemon(self, uid=1000):
        configuration = Path('/run/bus-test.conf')
        configuration.write_text('<busconfig><type>session</type>'
                                 '<listen>unix:path=/run/user/1000/bus</listen><auth>EXTERNAL</auth>'
                                 '<policy context="default"><allow user="1000"/>'
                                 '<allow own="*"/><allow send_destination="*"/>'
                                 '<allow receive_sender="*"/></policy></busconfig>')
        configuration.chmod(0o644)
        self.child = subprocess.Popen(['setpriv', f'--reuid={uid}', f'--regid={uid}', '--clear-groups',
                                       'dbus-daemon', '--nofork', '--config-file=' + str(configuration)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        for _ in range(200):
            if (RUNTIME / 'bus').exists():
                break
            if self.child.poll() is not None:
                self.fail(self.child.communicate()[1])
            time.sleep(0.01)
        self.assertTrue((RUNTIME / 'bus').exists())

    def probe(self, *, helper=HELPER, timeout=1200, cancel='none', capabilities='setuid,+setgid'):
        return subprocess.run(['setpriv', '--bounding-set=-all,+' + capabilities, '--inh-caps=-all',
                               '--ambient-caps=-all', '--no-new-privs', str(self.probe_source), str(RUNTIME), '1000',
                               helper, str(timeout), cancel], capture_output=True, text=True, timeout=5)

    def test_real_cross_uid_authentication_and_parent_handoff(self):
        self.daemon()
        denied = subprocess.run(['busctl', '--address=unix:path=' + str(RUNTIME / 'bus'),
                                 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                                 'org.freedesktop.DBus', 'GetId'], capture_output=True, timeout=3)
        self.assertNotEqual(denied.returncode, 0)
        result = self.probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('parent-uid=0 bus-uid=1000', result.stdout)
        self.assertIn('fd-passing=0', result.stdout)

    def test_missing_uid_switch_capabilities_fail_closed(self):
        self.daemon()
        result = self.probe(capabilities='net_admin')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('refused authentication', result.stderr)

    def test_returned_connection_closed_signal_retains_callers_context(self):
        self.daemon()
        result = self.probe(cancel='closed-context')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_runtime_socket_and_helper_policy(self):
        self.daemon()
        RUNTIME.chmod(0o755)
        self.assertNotEqual(self.probe().returncode, 0)
        RUNTIME.chmod(0o700)
        (RUNTIME / 'bus').rename(RUNTIME / 'real-bus')
        (RUNTIME / 'bus').symlink_to('real-bus')
        self.assertNotEqual(self.probe().returncode, 0)
        (RUNTIME / 'bus').unlink()
        (RUNTIME / 'real-bus').rename(RUNTIME / 'bus')
        os.chmod(HELPER, 0o722)
        self.assertNotEqual(self.probe().returncode, 0)
        os.chmod(HELPER, 0o700)
        link = Path('/run/helper-link')
        link.symlink_to(HELPER)
        self.assertNotEqual(self.probe(helper=str(link)).returncode, 0)
        link.unlink()
        os.link(HELPER, link)
        self.assertNotEqual(self.probe().returncode, 0)
        link.unlink()
        self.assertEqual(self.probe().returncode, 0)

    def test_pre_cancel_does_not_authenticate(self):
        result = self.probe(cancel='pre-cancel')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cancel', result.stderr.lower())

    def test_child_drops_all_ids_groups_capabilities_and_dies_with_parent(self):
        self.fake_server('silent')
        process = subprocess.Popen(['setpriv', '--bounding-set=-all,+setuid,+setgid', '--inh-caps=-all',
                                    '--ambient-caps=-all', '--no-new-privs', str(self.probe_source), str(RUNTIME),
                                    '1000', HELPER, '2500', 'none'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        child = None
        try:
            for _ in range(200):
                children = Path(f'/proc/{process.pid}/task/{process.pid}/children').read_text().split()
                if children:
                    child = int(children[0])
                    status = dict(line.split(':', 1) for line in Path(f'/proc/{child}/status').read_text().splitlines() if ':' in line)
                    if status['Uid'].split() == ['1000'] * 4:
                        break
                time.sleep(0.005)
            self.assertIsNotNone(child)
            self.assertEqual(status['Uid'].split(), ['1000'] * 4)
            self.assertEqual(status['Gid'].split(), ['1000'] * 4)
            self.assertEqual(status['Groups'].strip(), '')
            for field in ('CapEff', 'CapPrm', 'CapInh', 'CapAmb'):
                self.assertEqual(int(status[field], 16), 0, field)
            self.assertEqual(status['NoNewPrivs'].strip(), '1')
        finally:
            process.terminate()
            process.communicate(timeout=3)
        for _ in range(200):
            try:
                state = Path(f'/proc/{child}/stat').read_text().rsplit(')', 1)[1].split()[0]
            except FileNotFoundError:
                break
            if state == 'Z':
                break
            time.sleep(0.005)
        else:
            self.fail('credential-dropped helper survived its parent')

    def fake_server(self, behavior):
        process = subprocess.Popen(['setpriv', '--reuid=1000', '--regid=1000', '--clear-groups',
                                    sys.executable, '/run/bus-test-runner.py', '--fake-server', behavior],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.child = process
        for _ in range(200):
            if (RUNTIME / 'bus').exists():
                return
            if process.poll() is not None:
                self.fail(process.communicate()[1])
            time.sleep(0.01)
        self.fail('fake server did not start')

    def test_authentication_timeout_and_cancellation(self):
        self.fake_server('silent')
        started = time.monotonic()
        result = self.probe(timeout=250)
        self.assertNotEqual(result.returncode, 0)
        self.assertLess(time.monotonic() - started, 2)
        self.child.terminate()
        self.child.communicate(timeout=3)
        self.child = None
        (RUNTIME / 'bus').unlink()
        self.fake_server('silent')
        started = time.monotonic()
        result = self.probe(timeout=2000, cancel='cancel')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cancel', result.stderr.lower())
        self.assertLess(time.monotonic() - started, 2)

    def test_hello_timeout_closes_socket_instead_of_waiting_25_seconds(self):
        self.fake_server('hello-stall')
        started = time.monotonic()
        result = self.probe(timeout=350)
        self.assertNotEqual(result.returncode, 0)
        self.assertLess(time.monotonic() - started, 2)
        self.assertIn('deadline', result.stderr.lower())

    def test_malformed_auth_and_socket_replacement(self):
        for behavior in ('malformed', 'replace'):
            with self.subTest(behavior=behavior):
                self.fake_server(behavior)
                result = self.probe()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('refused authentication', result.stderr)
                self.child.communicate(timeout=3)
                self.child = None
                (RUNTIME / 'bus').unlink(missing_ok=True)

    def test_wrong_socket_peer_uid(self):
        self.daemon(uid=0)
        os.chown(RUNTIME / 'bus', 1000, 1000)
        self.assertNotEqual(self.probe().returncode, 0)

    def test_invalid_receipts_close_all_received_descriptors(self):
        result = subprocess.run([str(self.probe_source), '--packet-tests'], capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)

    def integrated_probe(self, scenario='normal'):
        result = subprocess.run(['setpriv', '--bounding-set=-all,+setuid,+setgid', '--inh-caps=-all', '--ambient-caps=-all',
                                 '--no-new-privs', str(self.integrated_source), HELPER, scenario],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        print(result.stdout, flush=True)

    def test_trusted_session_worker_to_real_user_bus_reservation(self):
        self.daemon()
        self.integrated_probe()

    def test_async_reservation_hello_deadline_closes_transport(self):
        self.fake_server('hello-stall')
        self.integrated_probe('hello-stall')

    def test_async_reservation_authentication_deadline_drains_worker(self):
        self.fake_server('silent')
        self.integrated_probe('auth-stall')


class SpeechBusTests(unittest.TestCase):
    def test_explicit_helper_and_real_cross_uid_handoff(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        compiler = 'cc'
        helper_flags = ['-fsanitize=undefined', '-fno-sanitize-recover=all']
        probe_flags = ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie']
        mounts = ['--symlink', 'usr/lib', '/lib']
        if os.environ.get('PECM30_SPEECH_BUS_ARM64') == '1':
            compiler = 'aarch64-linux-gnu-gcc'
            target = ROOT / 'out/pecm30-rootfs/staging'
            glib = ROOT / 'out/pecm30-modemmanager/sysroot'
            common = ['--sysroot=' + str(target), '-L' + str(target / 'usr/lib'),
                      '-Wl,--disable-new-dtags,-rpath,' + str(target / 'usr/lib')]
            helper_flags = common
            probe_flags = common
            flags = ['-I' + str(glib / 'usr/include/glib-2.0'), '-I' + str(glib / 'usr/lib/glib-2.0/include'),
                     '-Wl,-rpath-link,' + str(target / 'usr/lib'), '-lgio-2.0', '-lgobject-2.0', '-lglib-2.0']
            mounts = ['--dir', '/lib', '--ro-bind', str(target / 'usr/lib/ld-linux-aarch64.so.1'),
                      '/lib/ld-linux-aarch64.so.1']
        with tempfile.TemporaryDirectory(prefix='speech-bus-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            helper = directory / 'helper'
            probe = directory / 'probe'
            integrated = directory / 'integrated'
            subprocess.run([compiler, '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', *helper_flags, '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/pecm30-speech-bus-helper.c'), '-o', str(helper)], check=True)
            subprocess.run([compiler, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', *probe_flags,
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-bus-runtime.c'),
                            '-o', str(probe), *flags], check=True)
            subprocess.run([compiler, '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', *probe_flags,
                            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-session-reservation-runtime.c'),
                            str(ROOT / 'scripts/pecm30-speech-reservation.c'), str(ROOT / 'scripts/pecm30-speech-bus.c'),
                            '-o', str(integrated), *flags], check=True)
            subprocess.run(['unshare', '--user', '--map-auto', '--map-root-user', '--mount', '--net',
                            'bwrap', '--die-with-parent', '--tmpfs', '/', '--ro-bind', '/usr', '/usr',
                            '--ro-bind', '/etc', '/etc', '--ro-bind', '/home', '/home',
                            *mounts, '--symlink', 'usr/lib', '/lib64',
                            '--symlink', 'usr/bin', '/bin', '--dev', '/dev', '--proc', '/proc',
                            '--tmpfs', '/run', '--tmpfs', '/tmp', '--', sys.executable, str(Path(__file__).resolve()),
                            '--namespace', str(helper), str(probe), str(Path('/proc/self/ns/net').readlink()), str(integrated)],
                           check=True, timeout=65)


def fake_server(behavior):
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(RUNTIME / 'bus'))
    listener.listen(1)
    connection, _ = listener.accept()
    connection.settimeout(3)
    with connection:
        if behavior == 'silent':
            time.sleep(3)
            return
        request = b''
        while not request.endswith(b'\r\n'):
            request += connection.recv(1)
        if behavior == 'malformed':
            connection.sendall(b'OK not-a-guid\r\n')
        else:
            if behavior == 'replace':
                (RUNTIME / 'bus').unlink()
                alternate = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                alternate.bind(str(RUNTIME / 'bus'))
            connection.sendall(b'OK 0123456789abcdef0123456789abcdef\r\n')
            if behavior == 'hello-stall':
                time.sleep(3)
    listener.close()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--namespace':
        NamespaceTests.helper_source = Path(sys.argv[2])
        NamespaceTests.probe_source = Path(sys.argv[3])
        NamespaceTests.host_network = Path(sys.argv[4])
        NamespaceTests.integrated_source = Path(sys.argv[5])
        unittest.main(argv=[sys.argv[0]], defaultTest='NamespaceTests', verbosity=2)
    elif len(sys.argv) > 1 and sys.argv[1] == '--fake-server':
        fake_server(sys.argv[2])
    else:
        unittest.main(defaultTest='SpeechBusTests')
