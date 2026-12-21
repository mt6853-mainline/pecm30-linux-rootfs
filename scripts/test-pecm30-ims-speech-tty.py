#!/usr/bin/env python3
"""Cold speech probe tests. All exchanges are on anonymous PTYs."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import runpy
import select
import tempfile
import termios
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent
PROBE = runpy.run_path(str(ROOT / 'pecm30-speech-boot-tty.py'))
COMMANDS = PROBE['COMMANDS']


def response(command):
    extra = b'' if command == COMMANDS[0] else b'Version\r\n'
    return b'\r\n+READY: 1\r\n' + command + b'\r\n' + extra + b'\r\nOK\r\n\r\n+READY: 2\r\n'


class Serial(unittest.TestCase):
    def setUp(self):
        self.master, self.device = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.device)
        os.set_blocking(self.device, False)

    def terminal(self, selected, answer=response):
        for command in selected:
            self.assertTrue(select.select([self.master], [], [], 2)[0])
            self.assertEqual(os.read(self.master, 256), command)
            data = answer(command)
            for chunk in (data[:3], data[3:-4], data[-4:]):
                if chunk:
                    self.assertEqual(os.write(self.master, chunk), len(chunk))

    def test_framing_and_progress(self):
        states = []
        with ThreadPoolExecutor(max_workers=1) as worker:
            replies = worker.submit(self.terminal, COMMANDS)
            sent = PROBE['exchange'](self.device, lambda active, count: states.append((active, count)), timeout=0.18)
            replies.result()
        self.assertEqual(sent, 18)
        self.assertEqual(states, [(True, count) for count in (0, 4, 4, 9, 9, 18)])

    def test_stale_ok_cannot_advance(self):
        with ThreadPoolExecutor(max_workers=1) as worker:
            reply = worker.submit(self.terminal, COMMANDS[:1], lambda command: b'\r\nOK\r\n')
            with self.assertRaisesRegex(ValueError, 'echo'):
                PROBE['exchange'](self.device, lambda *_: None, timeout=0.18)
            reply.result()
        self.assertFalse(select.select([self.master], [], [], 0)[0])

    def test_foreign_discipline_rejected_before_write(self):
        with patch('fcntl.ioctl', return_value=bytes([21, 0, 0, 0])), self.assertRaisesRegex(ValueError, 'discipline'):
            PROBE['exchange'](self.device, lambda *_: None)
        self.assertFalse(select.select([self.master], [], [], 0)[0])

    def test_short_submission_never_repeated(self):
        with patch('os.write', return_value=1) as submit, self.assertRaisesRegex(ValueError, 'short TTY'):
            PROBE['exchange'](self.device, lambda *_: None)
        submit.assert_called_once_with(self.device, COMMANDS[0])

    def test_unconfirmed_publication_stops_next_command(self):
        def publication(opened, sent):
            if sent:
                raise ValueError('publication missing')

        with ThreadPoolExecutor(max_workers=1) as worker:
            reply = worker.submit(self.terminal, COMMANDS[:1])
            with self.assertRaisesRegex(ValueError, 'publication missing'):
                PROBE['exchange'](self.device, publication, timeout=0.18)
            reply.result()
        self.assertFalse(select.select([self.master], [], [], 0)[0])

    def test_ambiguous_or_failed_responses(self):
        for command in COMMANDS:
            good = response(command)
            PROBE['verify_response'](command, good)
            for data in (good[:-1], good * 2, good + b'ERROR\r\n', good + b'+CME ERROR: 5\r\n',
                         good + b'+CMS ERROR: 1\r\n', b'OK\r\n' + command, good + b'ATI\r\n'):
                with self.assertRaises(ValueError):
                    PROBE['verify_response'](command, data)

    def test_owner_and_tx_integrity(self):
        state = dict(speech_port='Y', speech_online='Y', speech_fault='0', speech_released='N', speech_client='N',
                     ccism_hs2_seen='Y', svc_irq_active='Y', md_exceptions='0', md_src_error='0', svc_irq_fault='0',
                     svc_pm_fault='0', fs_write_inplace='0', at_tty_enable='Y', at_char_active='N', at_tty_active='Y',
                     at_tty_tx_pending='0', at_tty_tx_records='0', at_tty_tx_sent_bytes='18', at_tty_tx_fault='0',
                     at_tty_tx_cancelled_bytes='0')
        with tempfile.TemporaryDirectory(dir=ROOT if ROOT == Path('/run') else ROOT.parent / 'out') as directory:
            base = Path(directory)
            for key, value in state.items():
                (base / key).write_text(value + '\n')
            PROBE['loader_state'](True, 18, base)
            for key, value in state.items():
                (base / key).write_text({'Y': 'N', 'N': 'Y'}.get(value, '1'))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    PROBE['loader_state'](True, 18, base)
                (base / key).write_text(value)
            (base / 'at_tty_active').write_text('N')
            PROBE['loader_state'](False, 18, base)


class Startup(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT if ROOT == Path('/run') else ROOT.parent / 'out')
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.log = base / 'at.log'
        self.master, slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, slave)
        self.device = Path(os.ttyname(slave))
        self.loader = base / 'loader/parameters'
        self.owner = base / 'owner/parameters'
        self.mux = base / 'ready.json'
        self.boot = base / 'boot_id'
        self.boot.write_text('60015636-527e-460a-915f-6f0926a1b118\n')
        self.cmdline = base / 'cmdline'
        self.cmdline.write_text('androidboot.serialno=PECM30TEST000001\n')
        self.endpoint = base / 'ttyCCCI0'
        self.endpoint.mkdir()
        parent = base / 'pecm30-modem'
        parent.mkdir()
        (self.endpoint / 'device').symlink_to(parent)
        number = self.device.stat().st_rdev
        (self.endpoint / 'dev').write_text(f'{os.major(number)}:{os.minor(number)}\n')
        for path, values in ((self.owner, dict(generation=2, available='Y', pinned='Y', client_ready='Y',
                                               release_attempted='N', last_error=0, fault_events=0)),
                             (self.loader, dict(resource_generation=2, speech_epoch=1, ims_stop_stage=0,
                                                ims_stop_error=0, ims_stop_enabled='Y', svc_pm_preparing='N',
                                                svc_pm_noirq='N', svc_pm_suspended='N', speech_port='Y',
                                                speech_online='Y', speech_fault=0, speech_released='N', speech_client='N',
                                                ccism_hs2_seen='Y', svc_irq_active='Y', md_exceptions=0, md_src_error=0,
                                                svc_irq_fault=0, svc_pm_fault=0, fs_write_inplace=0, at_tty_enable='Y',
                                                at_char_active='N', at_tty_active='N', at_tty_tx_pending=0,
                                                at_tty_tx_records=0, at_tty_tx_sent_bytes=0, at_tty_tx_fault=0,
                                                at_tty_tx_cancelled_bytes=0))):
            path.mkdir(parents=True)
            for key, value in values.items():
                (path / key).write_text(str(value) + '\n')
        self.active = self.loader / 'at_tty_active'
        self.descriptor = None
        self.changes = dict(PARAMETERS=self.loader, OWNER=self.owner, DEVICE=self.device, ENDPOINT=self.endpoint,
                            PARENT=parent, BOOT=self.boot, CMDLINE=self.cmdline, MUX=self.mux)

    def run_probe(self, leave_active=False):
        actual_open, actual_close, actual_stat = os.open, os.close, Path.lstat

        def activate(path, flags):
            self.assertEqual(path, self.device)
            self.descriptor = actual_open(path, flags)
            self.active.write_text('Y')
            return self.descriptor

        def shutdown(descriptor):
            self.assertEqual(descriptor, self.descriptor)
            actual_close(descriptor)
            if not leave_active:
                self.active.write_text('N')

        def metadata(path):
            info = actual_stat(path)
            if path != self.device or not info.st_uid:
                return info
            fields = list(info)
            fields[4] = 0
            return os.stat_result(fields, {'st_rdev': info.st_rdev})

        with patch.dict(PROBE['startup'].__globals__, self.changes), patch('os.geteuid', return_value=0), \
                patch('os.open', activate), patch('os.close', shutdown), patch.object(Path, 'lstat', metadata):
            PROBE['startup'](self.log)

    def reply(self, commands, change=None):
        sent = 0
        for command in commands:
            self.assertTrue(select.select([self.master], [], [], 4)[0])
            self.assertEqual(os.read(self.master, 256), command)
            sent += len(command)
            (self.loader / 'at_tty_tx_sent_bytes').write_text(str(sent))
            if change:
                change()
            os.write(self.master, response(command))

    def test_complete_then_reopen_exclusive(self):
        with ThreadPoolExecutor(max_workers=1) as worker:
            replies = worker.submit(self.reply, COMMANDS)
            self.run_probe()
            replies.result()
        binding = (f'{self.boot.read_text().strip()}:PECM30TEST000001:'
                   f'{self.owner.parent.stat().st_ino}:{self.loader.parent.stat().st_ino}:2')
        self.assertEqual(json.loads(self.log.read_text()), dict(transport='ttyCCCI0', binding=binding,
                                                              completed=3, tty_tx_sent=18, released=True))
        self.assertEqual(self.active.read_text(), 'N')
        descriptor = os.open(self.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            request = getattr(termios, 'TIOCGEXCL', 0x80045440)
            self.assertEqual(fcntl.ioctl(descriptor, request, bytes(4)), bytes(4))
            fcntl.ioctl(descriptor, termios.TIOCEXCL)
        finally:
            os.close(descriptor)

    def test_wrong_target_and_endpoint_do_not_open(self):
        for path, value in ((self.cmdline, 'oplusboot.serialno=other'), (self.endpoint / 'dev', '0:0'),
                            (self.owner / 'generation', '3'), (self.loader / 'speech_epoch', '2'),
                            (self.loader / 'ims_stop_enabled', 'N'), (self.active, 'Y')):
            original = path.read_text()
            path.write_text(value)
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.run_probe()
            self.assertIsNone(self.descriptor)
            self.assertFalse(self.log.exists())
            path.write_text(original)

    def test_owner_replaced_stops_after_first_command(self):
        def replace():
            (self.owner / 'generation').write_text('3')
            (self.loader / 'resource_generation').write_text('3')

        with ThreadPoolExecutor(max_workers=1) as worker:
            reply = worker.submit(self.reply, COMMANDS[:1], replace)
            with self.assertRaisesRegex(ValueError, 'owner changed'):
                self.run_probe()
            reply.result()
        self.assertFalse(self.log.read_bytes())
        self.assertFalse(select.select([self.master], [], [], 0)[0])

    def test_racing_mux_fails_before_handoff(self):
        self.mux.symlink_to('absent')
        with self.assertRaisesRegex(ValueError, 'unclaimed'):
            self.run_probe()
        self.assertIsNone(self.descriptor)
        self.mux.unlink()
        with ThreadPoolExecutor(max_workers=1) as worker:
            replies = worker.submit(self.reply, COMMANDS)
            with self.assertRaisesRegex(ValueError, 'at_tty_active'):
                self.run_probe(leave_active=True)
            replies.result()
        self.assertFalse(self.log.read_bytes())


@unittest.skipIf(ROOT == Path('/run'), 'host package tests')
class Build(unittest.TestCase):
    def test_runtime_replacement_is_bounded(self):
        builder = runpy.run_path(str(ROOT / 'build-pecm30-ims-speech-tty.py'))
        before = builder['PREVIOUS'].read_bytes()
        after = builder['runtime']()
        self.assertIn(b'speech_port=1 ims_stop_enabled=1', after)
        self.assertNotIn(b'/dev/ccci_at', after)
        self.assertEqual(after.count(b'/dev/ttyCCCI0'), 1)
        self.assertEqual(after.split(builder['STOP'])[1], before.split(builder['STOP'])[1])
        self.assertIn(builder['PROBE'].read_bytes(), after)
        self.assertEqual(before, builder['PREVIOUS'].read_bytes())

    def test_changed_arm64_cold_boot_driver_ownership(self):
        source = (ROOT.parent / 'out/pecm30-ims-park-20261213/src/loader/pecm30-md-loader.c').read_text()
        char_open = source.split('static int at_dev_open(', 1)[1].split('static int at_dev_release(', 1)[0]
        tty_open = source.split('static int at_tty_activate(', 1)[1].split('static void at_tty_shutdown(', 1)[0]
        self.assertIn('speech_port || at_tty_active || at_char_active', char_open)
        self.assertIn('ret = -EBUSY;', char_open)
        self.assertNotIn('speech_port', tty_open)
        self.assertIn('at_tty_tx_set_open(true)', tty_open)


if __name__ == '__main__':
    unittest.main()
