#!/usr/bin/env python3
"""Host tests for the dead-boot speech intent reconciliation helper."""

import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest


SPEC = Path(__file__).with_name('pecm30-speech-intent-reconcile.py')
MODULE = importlib.util.module_from_spec(importlib.util.spec_from_file_location('reconcile', SPEC))
exec(compile(SPEC.read_bytes(), str(SPEC), 'exec'), MODULE.__dict__)
MODULE.OWNER = os.geteuid()
BOOT = '2d1e5f54-7d4c-419b-a9c6-deb5f169307e'
DEAD = 'ec17b3da-190d-4d70-b298-7e429d4def15'
def record(boot='@@BOOT@@', phase='channel-idle', call=0, transaction=0, route=False):
    binding = boot + ':PECM30TEST000001:43733:44464:1'
    tail = ", 'route-before-write': <{'binding': <'" + binding + "'>, 'epoch': <uint32 1>}>" if route else ''
    return ("{'schema': <'pecm30-native-speech-owner-v1'>, 'binding': <'" + binding + "'>, 'epoch': <uint32 1>, "
            "'generation': <uint32 1>, 'owner': <'41b79b9b-ea6f-45a8-a6b4-a3aea7d190cf'>, 'sequence': <uint64 2>, "
            "'phase': <'" + phase + "'>, 'call-id': <uint64 " + str(call) + ">, 'transaction-id': <uint64 " +
            str(transaction) + ">, "
            "'kernel-phase': <uint32 0>, 'kernel-flags': <uint32 1>, 'last-ack-id': <uint32 0>, "
            "'expected-call-id': <uint64 0>, 'expected-transaction-id': <uint64 0>" + tail + "}")


class Case(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.proc = self.root / 'proc'
        (self.proc / 'sys/kernel/random').mkdir(parents=True)
        (self.proc / 'sys/kernel/random/boot_id').write_text(BOOT + '\n')
        (self.proc / 'cmdline').write_text(
            'console=tty0 androidboot.serialno=PECM30TEST000001 systemd.mask=x.service\n')
        self.journal = self.root / 'var/lib/pecm30-speech-owner'
        self.journal.mkdir(parents=True, mode=0o700)
        os.chmod(self.root / 'var/lib', 0o700)
        self.intent = self.journal / 'intent'
        self.lock = self.journal / 'owner.lock'
        self.write_intent(DEAD, phase='channel-idle', call=0)
        self.lock.write_bytes(b'')
        os.chmod(self.lock, 0o600)
        self.device = self.root / 'dev/ccci_aud'

    def tearDown(self):
        self.temporary.cleanup()

    def write_intent(self, boot, phase='channel-idle', call=0, text=None, transaction=0, route=False):
        self.intent.write_text(text or record(boot, phase, call, transaction, route))
        os.chmod(self.intent, 0o600)

    def run_plan(self):
        return MODULE.plan(self.root, self.proc, BOOT, 'PECM30TEST000001')

    def run_reconcile(self):
        return MODULE.reconcile(self.root, self.proc, BOOT, 'PECM30TEST000001')

    def test_reconciles_dead_boot(self):
        receipt = self.run_reconcile()
        archive = self.root / 'var/lib/pecm30-speech-intent-reconcile' / BOOT
        self.assertFalse(os.path.lexists(self.intent))
        self.assertEqual(sorted(entry.name for entry in self.journal.iterdir()), ['owner.lock'])
        self.assertEqual(sorted(entry.name for entry in archive.iterdir()), ['intent', 'receipt.json'])
        self.assertEqual(os.stat(archive / 'receipt.json').st_mode & 0o777, 0o600)
        self.assertEqual(json.loads((archive / 'receipt.json').read_text()), dict(
            receipt, intent=receipt['intent'], checks=receipt['checks']))
        self.assertEqual(receipt['intent']['boot'], DEAD)
        self.assertTrue(receipt['checks']['owner_dead'])
        self.assertEqual((archive / 'intent').read_text(), record(DEAD))

    def test_check_does_not_mutate(self):
        found = self.run_plan()
        self.assertEqual(found['bound_boot'], DEAD)
        self.assertTrue(self.intent.exists())
        self.assertFalse((self.root / 'var/lib/pecm30-speech-intent-reconcile').exists())

    def test_same_boot_refused(self):
        self.write_intent(BOOT)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_busy_lock_refused(self):
        descriptor = os.open(self.lock, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(ValueError):
                self.run_plan()
        finally:
            os.close(descriptor)
        self.run_plan()

    def test_unexpected_entry_refused(self):
        (self.journal / 'intent.next').write_bytes(b'')
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_untrusted_modes_refused(self):
        os.chmod(self.intent, 0o644)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_journal_mode_refused(self):
        os.chmod(self.journal, 0o750)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_unknown_record_refused(self):
        self.write_intent(DEAD, text='not a record\n')
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_active_call_refused(self):
        self.write_intent(DEAD, phase='call-active', call=7)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_call_idle_after_call_reconciles(self):
        self.write_intent(DEAD, phase='call-idle', call=5, transaction=10, route=True)
        receipt = self.run_reconcile()
        self.assertTrue(receipt['checks']['phase_idle'])
        self.assertFalse(os.path.lexists(self.intent))

    def test_channel_idle_with_call_refused(self):
        self.write_intent(DEAD, phase='channel-idle', call=5)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_unknown_tail_refused(self):
        self.write_intent(DEAD, text=record(DEAD)[:-1] + ", 'other': <1>}")
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_truncated_route_tail_refused(self):
        self.write_intent(DEAD, text=record(DEAD, route=True)[:-1])
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_wrong_serial_refused(self):
        self.intent.write_text(record(DEAD).replace('PECM30TEST000001:43733', 'AAAA0000000000:43733'))
        os.chmod(self.intent, 0o600)
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_live_owner_refused(self):
        process = self.proc / '43733'
        (process / 'fd').mkdir(parents=True)
        (process / 'stat').write_text('43733 (ModemManager) S 1 ' + ' '.join(['0'] * 18) + ' 44464 0\n')
        os.symlink(self.intent, process / 'fd/7')
        with self.assertRaises(ValueError):
            self.run_plan()
        os.unlink(process / 'fd/7')
        self.run_plan()

    def test_current_boot_argument(self):
        self.assertEqual(MODULE.resolve_boot('current', self.root), BOOT)
        self.assertEqual(MODULE.resolve_boot(BOOT, self.root), BOOT)
        for argument in ('', '2d1e5f54-7d4c-419b-a9c6-deb5f1693000', 'CURRENT'):
            with self.assertRaises(ValueError):
                MODULE.resolve_boot(argument, self.root)

    def test_second_run_refused(self):
        self.run_reconcile()
        self.write_intent(DEAD)
        with self.assertRaises(ValueError):
            self.run_reconcile()


if __name__ == '__main__':
    unittest.main()
