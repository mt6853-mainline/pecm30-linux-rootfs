#!/usr/bin/env python3
"""Validate an idle helper process and replay scoped, paired interface receipts."""

from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


HERE = Path(__file__).resolve()
if __name__ == '__main__' and '--inside' not in sys.argv:
    raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
        '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--ro-bind', HERE.parents[2], '/workspace',
        '--tmpfs', '/run', '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--unshare-pid', '--die-with-parent',
        '--clearenv', '--setenv', 'PATH', '/usr/bin:/usr/sbin', '--setenv', 'LC_ALL', 'C', '--', sys.executable, '-IB',
        '/workspace/scripts/tests/' + HERE.name, '--inside', *sys.argv[1:]], timeout=30).returncode)

sys.argv.remove('--inside')
os.umask(0o077)
assert __debug__ and os.geteuid() == 0 and socket.if_nameindex() == [(1, 'lo')] and not Path('/sys').exists()
SPEC = importlib.util.spec_from_file_location('client', HERE.parents[1] / 'pecm30-ims-admission.py')
CLIENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLIENT)
STAGE = CLIENT.STAGE if HERE.parents[1] == Path('/run') else Path('/workspace/out/pecm30-ims-alive-20261213/stage-v1')
HELPER = runpy.run_path(str(STAGE / 'delta-v1/isolated/pecm30-ims-private.py'))


def serve():
    journal = HELPER['Journal'](Path('events.jsonl'))
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(Path.cwd() / 'manager'))
        Path('manager').chmod(0o600)
        listener.listen(1)
        journal('listening', boot='boot', pid=100, start=120, plugin='candidate')
        print('ready', flush=True)
        for command in sys.stdin:
            if command.strip() == 'close':
                journal.stream.close()
            elif command.strip() == 'socket':
                listener.close()
            elif command.strip() == 'accepted':
                journal('accepted', binding='binding', transaction='transaction')
            else:
                raise ValueError('not a fixture action')
            print('done', flush=True)


class Listener(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/run')))
        session = self.session = CLIENT.ColdSession.__new__(CLIENT.ColdSession)
        session.argv = [sys.executable, '-IB', str(HERE), '--inside', '--serve']
        session.events = directory / 'events.jsonl'
        session.helper = dict(STATE=directory, SOCKET=directory / 'manager')
        session.boot, session.manager, session.plugin, session.unit = 'boot', (100, 120), 'candidate', 'fixture'
        child = self.child = self.enterContext(subprocess.Popen(session.argv, cwd=directory, stdin=subprocess.PIPE,
                                                               stdout=subprocess.PIPE, text=True))
        self.addCleanup(child.terminate)
        self.assertEqual(child.stdout.readline(), 'ready\n')
        session.reader = dict(command=Mock(return_value=f'MainPID={child.pid}\nActiveState=active\nNRestarts=0\nRestart=no'))
        self.identity = session.listener(False)

    def change(self, command):
        print(command, file=self.child.stdin, flush=True)
        self.assertEqual(self.child.stdout.readline(), 'done\n')

    def test_observe_without_connecting(self):
        self.assertEqual(self.session.listener(False), self.identity)
        self.assertEqual(len(CLIENT.events(self.session.events)), 1)

    def test_lost_event_writer(self):
        self.change('close')
        with self.assertRaisesRegex(ValueError, 'writer'):
            self.session.listener(False)

    def test_closed_socket_still_has_path(self):
        self.change('socket')
        self.assertTrue(self.session.helper['SOCKET'].is_socket())
        with self.assertRaisesRegex(ValueError, 'listener'):
            self.session.listener(False)

    def test_wrong_listener_process(self):
        endpoint = self.session.helper['SOCKET']
        self.change('socket')
        endpoint.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as other:
            other.bind(str(endpoint))
            endpoint.chmod(0o600)
            other.listen(1)
            with self.assertRaisesRegex(ValueError, 'does not hold'):
                self.session.listener(False)

    def test_prior_acceptance(self):
        self.change('accepted')
        with self.assertRaisesRegex(ValueError, 'already used'):
            self.session.listener(False)

    def test_incomplete_row(self):
        with self.session.events.open('ab') as stream:
            stream.write(b'{')
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            self.session.listener(False)


class Mapping(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/run')))
        self.path = self.root / 'events.jsonl'
        journal = self.journal = HELPER['Journal'](self.path)
        self.addCleanup(journal.stream.close)
        for phase in ('listening', 'accepted', 'creating'):
            journal(phase)
        journal('loading', netns=777)
        journal('starting')
        journal('running')
        journal('ready', self.receipt(0, 0))
        self.owner = self.receipt(100, 1)
        self.add('applying configured sending confirmed prefix-absent')

    def receipt(self, transport, generation):
        return HELPER['NET'].Receipt('binding', 777, 3, transport, generation, True, True)

    def add(self, phases, up=True):
        for phase in phases.split():
            self.journal(phase, self.owner, up)

    def test_delayed_prefix_and_updates(self):
        self.assertEqual(CLIENT.confirmed_mapping(CLIENT.events(self.path), (100, 1, False), 777), 3)
        self.add('applying-mtu configured-mtu verified-mtu applying-ipadd configured-ipadd sending confirmed')
        self.add('prefix-derived sending confirmed prefix-renewed')
        self.assertEqual(CLIENT.confirmed_mapping(CLIENT.events(self.path), (100, 1, True), 777), 3)

    def test_rebind_not_previous_owner(self):
        self.add('applying configured sending confirmed', False)
        self.owner = self.receipt(900, 2)
        self.add('applying configured sending confirmed prefix-derived sending confirmed')
        rows = CLIENT.events(self.path)
        self.assertEqual(CLIENT.confirmed_mapping(rows, (900, 2, True), 777), 3)
        for active in ((100, 1, False), (100, 2, True), (900, 1, True), (900, 2, False)):
            with self.subTest(active=active), self.assertRaises(ValueError):
                CLIENT.confirmed_mapping(rows, active, 777)

    def test_incomplete_or_changed(self):
        rows = CLIENT.events(self.path)
        for key, value in (('index', 2), ('netns', 778), ('generation', 2), ('up', False), ('phase', 'rejected')):
            altered = deepcopy(rows)
            altered[-2][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                CLIENT.confirmed_mapping(altered, (100, 1, False), 777)
        self.add('prefix-derived sending')
        with self.assertRaises(ValueError):
            CLIENT.confirmed_mapping(CLIENT.events(self.path), (100, 1, True), 777)

    def test_live_readback(self):
        rows = CLIENT.events(self.path)
        parameters = dict(rpc_lhif_requests='1', rpc_lhif_netif='0', rpc_lhif_queue='3', rpc_lhif_result='0',
                          ims_stop_stage='0', ims_stop_error='0', ims_only='Y', ims_slaac='Y', run='Y', faulted='N',
                          netif='0', tx_bytes='0', tx_packets='0', probe='N', ims_hold='0', last_error='0',
                          ims_binding='netns=777 ifindex=3 run=1 ready=1 txq=3 generation=1')
        helper = dict(DRIVER=HELPER['DRIVER'], provider=Mock(return_value=47))
        session = Mock(binding='binding', transaction='transaction')
        session.parameter.side_effect = lambda module, key: parameters[key]
        check = lambda: CLIENT.mapping_proof(helper, session, rows, (100, 1, False), 777)
        self.assertEqual(check(), (47, 777, 3, 'binding', 'transaction'))
        for key in parameters:
            original = parameters[key]
            parameters[key] = 'stale'
            with self.subTest(key=key), self.assertRaises(ValueError):
                check()
            parameters[key] = original
        helper['provider'].side_effect = (47, 48)
        with self.assertRaises(ValueError):
            check()

    def test_attempt_history(self):
        record = CLIENT.Attempt(self.root, 'boot', {})
        record('InspectTransport')
        (record.path / 'InspectTransport').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'record changed'):
            record('Refresh')
        self.assertFalse((record.path / 'Refresh').exists())


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve()
    else:
        unittest.main()
