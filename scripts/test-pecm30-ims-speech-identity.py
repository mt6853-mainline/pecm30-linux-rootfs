#!/usr/bin/env python3
"""Run the speech-only helper's owner checks against real, isolated PTY and flock fds."""

import fcntl
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid


ROOT = Path(__file__).resolve().parents[1]
BOOT = '92b1b468-29dd-4784-809f-c2c05affb68f'
HERE = Path(__file__).resolve().parent


def prove():
    if HERE != Path('/run'):
        overlay = Path(sys.argv[1]).resolve(strict=True)
        subprocess.run([sys.executable, '-IB', HERE / 'build-pecm30-ims-speech-overlay.py', '--verify-only', overlay],
                       check=True)
        log = ROOT / 'artifacts/pecm30-ims-tty-20261213/backend-record.log'
        isolated = ['unshare', '-Ur', 'bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
                    '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--proc', '/proc', '--dev', '/dev',
                    '--unshare-all', '--uid', '0',
                    '--gid', '0', '--new-session', '--die-with-parent', '--tmpfs', '/run', '--tmpfs', '/etc',
                    '--clearenv', '--setenv', 'PATH', '/usr/bin', '--setenv', 'LC_ALL', 'C', '--setenv', 'HOME', '/run',
                    '--ro-bind', overlay / 'isolated', '/run/isolated', '--ro-bind', log, '/run/backend-record.log',
                    '--ro-bind', __file__, '/run/test.py', '--chdir', '/run', '/usr/bin/python3', '-IB', '/run/test.py']
        return subprocess.run(isolated, timeout=30).returncode
    if os.geteuid() or any(Path(path).exists() for path in ('/sys/module', '/dev/ccci_aud', '/dev/snd', '/run/dbus',
                                                             '/dev/ttyCCCI0', '/dev/net/tun', '/dev/ccci_at')):
        raise ValueError('requires a private root and /dev')
    unittest.main(verbosity=2)


class Identity(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir='/run')
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.helper = runpy.run_path('/run/isolated/pecm30-ims-private.py')
        net = self.helper['NET']
        self.error = net.InterfaceError
        speech = self.speech = net.ColdSpeech
        self.manager = os.getpid()
        start = int(Path('/proc/self/stat').read_text().rpartition(')')[2].split()[19])
        modules = base / 'sys/module'
        for name in net.LhifAuthority.modules:
            (modules / name / 'parameters').mkdir(parents=True)
        self.loader = modules / 'pecm30_md_loader/parameters'
        self.dma = modules / 'pecm30_dpmaif/parameters'
        for field, value in dict(ims_only='Y', netif=0, run='Y', faulted='N', probe='N', tx_bytes=0, tx_packets=0).items():
            (self.dma / field).write_text(str(value) + '\n')
        self.generation = modules / 'pecm30_md_resource_owner/parameters/generation'
        self.generation.write_text('1\n')
        for field, value in dict(md_exceptions=0, md_src_error=0, svc_irq_fault=0, svc_pm_fault=0, at_tty_tx_fault=0,
                                 fs_write_inplace=0, ccism_hs2_seen='Y', speech_port='Y', speech_client='Y',
                                 speech_epoch=1, speech_released='N', speech_online='Y', speech_fault=0,
                                 resource_generation=1, ims_stop_enabled='Y', ims_stop_error=0, ims_stop_stage=0,
                                 ims_speech_state='claimed-idle', rpc_lhif_requests=0).items():
            (self.loader / field).write_text(str(value) + '\n')
        self.speech.directory = base / 'journal'
        self.speech.directory.mkdir(mode=0o700)
        self.speech.config = base / 'config'
        self.speech.config.write_text(speech.policy + '\n')
        self.intent = speech.directory / 'intent'
        self.lock = os.open(speech.directory / 'owner.lock', os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | os.O_EXCL, 0o600)
        self.addCleanup(os.close, self.lock)
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        master, self.slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, self.slave)
        os.set_blocking(self.slave, False)
        speech.device = Path(os.ttyname(self.slave))
        speech.device.chmod(0o600)
        number = speech.device.stat().st_rdev
        speech.endpoint = base / 'dev'
        speech.endpoint.write_text(f'{os.major(number)}:{os.minor(number)}\n')
        current = Path('/proc', str(self.manager))
        for name, data in (('cmdline', 'androidboot.serialno=' + net.SessionIdentity.serial), ('boot', BOOT)):
            (base / name).write_text(data + '\n')
        fake = {Path('/proc/cmdline'): base / 'cmdline', Path('/proc/sys/kernel/random/boot_id'): base / 'boot'}

        def sandbox(*parts):
            path = Path(*parts)
            if path == current:
                return base / current.name
            if path.is_relative_to('/sys/module') or (parts[0] == '/run' and len(parts) > 1):
                return base / path.relative_to('/')
            return fake.get(path, path)

        process = base / current.name
        process.mkdir()
        for name in ('ns', 'fd', 'fdinfo'):
            (process / name).symlink_to(current / name)
        (process / 'stat').write_text((current / 'stat').read_text())
        (process / 'comm').write_text('ModemManager\n')
        (process / 'exe').symlink_to('/usr/bin/ModemManager')
        self.enterContext(patch.object(net, 'Path', sandbox))
        self.binding = ':'.join([BOOT, net.SessionIdentity.serial, *map(str, net.SessionIdentity.provider_identity()), '1'])
        self.transaction = str(uuid.uuid4())
        self.arguments = (self.binding, self.transaction, self.manager, start)
        self.session = net.SessionIdentity(*self.arguments)
        self.nonce = str(uuid.uuid4())
        self.intent.write_text(speech.record(self.binding, 1, 1, self.nonce))
        self.intent.chmod(0o600)
        speech.runs = base / 'runs'
        self.at = speech.runs / BOOT / 'runtime/at.log'
        self.at.parent.mkdir(parents=True)
        self.at.write_text(json.dumps(dict(transport='ttyCCCI0', binding=self.binding, completed=3, tty_tx_sent=18,
                                           released=True)) + '\n')
        for role, suffix in (('CONTROL', 'control'), ('NOTIFY', 'notification')):
            lease = base / 'run' / ('pecm30-ims-' + suffix) / 'lease'
            lease.parent.mkdir(parents=True, mode=0o700)
            lease.write_text(f'PECM30-IMS-{role}2\n{self.binding}\n{self.manager}\n{start}\n0\n1\n{self.transaction}\n0\n')
            lease.chmod(0o600)
        self.control = base / 'run/pecm30-ims-control/lease'
        self.session.check_owner()

    def test_real_backend_record(self):
        line, = [line[2:] for line in Path('/run/backend-record.log').read_text().splitlines() if 'channel-idle' in line]
        nonce = line.partition("'owner': <'")[2].partition("'>")[0]
        self.assertEqual(line, self.speech.record('backend-physical-test', 3, 9, nonce))

    def test_owner_continuity(self):
        self.session.check_owner()
        self.assertEqual(self.session.speech_identity[0], self.nonce)
        self.intent.write_text(self.speech.record(self.binding, 1, 1, str(uuid.uuid4())))
        with self.assertRaisesRegex(self.error, 'replaced'):
            self.session.check_owner()

    def test_lhif_owner_and_unchanged_tx_gate(self):
        authority = self.helper['NET'].LhifAuthority
        with patch.object(authority, 'read_mapping', return_value=(200, 2, 0, 0, 0, 0)):
            current = authority(*self.arguments)
            self.assertEqual(self.session.speech_identity, current.speech_identity)
            current.idle()
            (self.dma / 'tx_bytes').write_text('1')
            with self.assertRaisesRegex(self.error, 'TX gate'):
                current.idle()

    def test_no_writable_or_changing_journal(self):
        self.intent.chmod(0o620)
        with self.assertRaisesRegex(self.error, 'unsafe speech ownership'):
            self.session.check_owner()
        self.intent.chmod(0o600)
        (self.speech.directory / 'intent.next').symlink_to('absent')
        with self.assertRaisesRegex(self.error, 'intent changing'):
            self.session.check_owner()

    def test_no_missing_speech_descriptor(self):
        replacement, slave = os.openpty()
        self.addCleanup(os.close, replacement)
        self.addCleanup(os.close, slave)
        os.dup2(slave, self.slave, inheritable=False)
        with self.assertRaisesRegex(self.error, 'no longer owns'):
            self.session.check_owner()

    def test_no_unlocked_journal(self):
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        with self.assertRaisesRegex(self.error, 'journal lock'):
            self.session.check_owner()

    def test_no_extra_descriptor(self):
        extra = os.dup(self.slave)
        self.addCleanup(os.close, extra)
        with self.assertRaisesRegex(self.error, 'ambiguous'):
            self.session.check_owner()

    def test_no_replaced_endpoint(self):
        self.speech.endpoint.write_text('10:255\n')
        with self.assertRaisesRegex(self.error, 'endpoint'):
            self.session.check_owner()

    def test_no_weakening_on_state_change(self):
        for key, value in dict(ims_speech_state='retired', speech_port='N', speech_client='N', speech_released='Y',
                               speech_online='N', speech_fault='1', speech_epoch='2', resource_generation='2',
                               fs_write_inplace='1', ims_stop_stage='1').items():
            path = self.loader / key
            before = path.read_text()
            path.write_text(value)
            with self.subTest(key=key), self.assertRaises(self.error):
                self.session.check_owner()
            path.write_text(before)

    def test_no_rewritten_claim(self):
        text = self.intent.read_text()
        for old, new in (('channel-idle', 'call-idle'), ('uint64 2', 'uint64 3'), ('uint64 0', 'uint64 1'),
                         ('kernel-flags\': <uint32 1', 'kernel-flags\': <uint32 0'), (BOOT, str(uuid.uuid4()))):
            self.intent.write_text(text.replace(old, new))
            with self.subTest(field=old), self.assertRaisesRegex(self.error, 'initial idle'):
                self.session.check_owner()

    def test_no_early_or_stale_session(self):
        self.at.write_text(self.at.read_text().replace('18', '17'))
        with self.assertRaisesRegex(self.error, 'pre-MUX'):
            self.session.check_owner()
        self.control.write_text(self.control.read_text().replace(self.transaction, str(uuid.uuid4())))
        with self.assertRaisesRegex(self.error, 'unpaired'):
            self.session.check_owner()

    def test_no_old_helper_entry(self):
        with patch.object(sys, 'argv', ['helper', '--serve-prefix-once', BOOT, '2', '1', '0' * 64]):
            with self.assertRaisesRegex(self.error, 'explicit isolated'):
                self.helper['main']()


if __name__ == '__main__':
    os.umask(0o077)
    sys.exit(prove())
