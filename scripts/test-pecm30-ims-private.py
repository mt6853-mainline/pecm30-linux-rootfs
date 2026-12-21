#!/usr/bin/env python3
"""Exercise the real GLib control callbacks against the isolated NetAgent, without a modem."""

import fcntl
import importlib.util
import os
from pathlib import Path
import re
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PRIVATE = load('pecm30-ims-private')
NET = PRIVATE.NET
FIXTURES = load('test-pecm30-ims-netagent')


class SimulatedDma:
    prefix = True

    def __init__(self, scenario, tun):
        self.scenario = scenario
        self.tun = tun
        self.events = []
        self.released = False
        self.withdrawn = False

        class Link(NET.PrefixInterface):
            @staticmethod
            def check_driver(link):
                NET.require(link['linkinfo']['info_kind'] == ('tun' if self.tun else 'dummy'), 'not the isolated test device')
                if self.tun:
                    flags = set(link['flags'])
                    NET.require({'POINTOPOINT', 'NOARP'} <= flags and 'MULTICAST' not in flags and
                                link['link_type'] == 'none', 'unexpected private TUN flags')

            def acquire(link, owner, guard):
                if not self.scenario.startswith('prefix'):
                    link.generation = owner.generation
                    guard()
                    return None
                if getattr(link, 'generation', None) == owner.generation:
                    return super().acquire(owner, guard)
                link.generation = owner.generation
                link.received = link.clock()
                link.released = False
                link.renewal = None
                link.renewed = False
                link.options = ('pio', 'mtu')
                if self.scenario in ('prefix-ndopt', 'prefix-infinite'):
                    link.options = ('sllao', 'pio') if owner.generation == 1 else ('mtu', 'pio', 'sllao')
                return super().acquire(owner, guard)

            def read_slot(link):
                if not self.scenario.startswith('prefix'):
                    return f'waiting generation={link.generation}'
                if self.scenario in ('prefix-early', 'prefix-rebind') and (
                        self.scenario == 'prefix-early' or link.generation == 2) and link.clock() - link.received < 1800000000:
                    return f'waiting generation={link.generation}'
                if self.scenario.startswith('prefix-delay-link') and not link.released:
                    goal = 3 if self.scenario == 'prefix-delay-link-remove' else 2
                    confirmations = sum(row[0] == 'confirmed' and row[1].generation == link.generation for row in self.events)
                    if confirmations < goal:
                        return f'waiting generation={link.generation}'
                    if self.scenario == 'prefix-delay-link-reorder' and not getattr(link, 'reordered', False):
                        link.reordered = True
                        link.run('ip', '-6', 'address', 'del', 'fe80::1/64', 'dev', 'ccmni0')
                        link.run('ip', '-6', 'address', 'add', 'fe80::1/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
                    if not getattr(link, 'arrived', False):
                        link.arrived = True
                        link.received = link.clock()
                if self.scenario in ('prefix-absent', 'prefix-poll-mtu', 'prefix-fallback') or (self.scenario.startswith('prefix-delay') and
                        not self.scenario.startswith('prefix-delay-link') and link.clock() - link.received < 1800000000):
                    return f'waiting generation={link.generation}'
                state = 'released' if link.released else 'ready'
                generation = link.generation + int(link.released and self.scenario == 'prefix-changed')
                generation += int(self.scenario == 'prefix-delay-wrong')
                if self.scenario in ('prefix-renew', 'prefix-ndopt') and link.released and not link.renewed and not link.renewal:
                    now = link.clock()
                    if now - link.received >= 3000000000:
                        link.renewal = now
                mtu = 1400 if 'mtu' in link.options else 0
                lifetime = 'preferred=4294967295 valid=4294967295' if self.scenario == 'prefix-infinite' else 'preferred=60 valid=120'
                return (f'{state} generation={generation} network=20010db800530001 '
                        f'{lifetime} mtu={mtu} received={link.received}' +
                        (f' renew={link.renewal}' if link.renewal else ''))

            def inject(link):
                packet = load('test-pecm30-ims-slaac').advertisement(
                    options=link.options, unicast=self.scenario in ('prefix-ndopt', 'prefix-infinite') and link.generation == 2,
                    infinite=self.scenario == 'prefix-infinite')
                assert self.tun.write(packet) == len(packet)

            def write_slot(link, request):
                assert not link.renewed and link.released and link.renewal
                assert request == f'renew:{link.generation}:{link.renewal}\n'
                link.renewed = True
                link.received = link.renewal
                link.renewal = None
                if self.scenario != 'prefix-lost-renewal':
                    link.inject()

            def release_slot(link, owner):
                assert not link.released and link.generation == owner.generation
                link.released = True
                link.inject()

        self.link = Link()

    def start(self):
        class Authority(NET.LhifAuthority):
            def __init__(self):
                self.count = 10
                self.number = 0
                self.result = '0'
                self.changed = False
                super().__init__('fixture', '5a16e40c-3106-44a4-bff9-5a79587d3857', 101, 123)

            check_owner = FIXTURES.ProofFixture.check_owner
            provider_identity = staticmethod(FIXTURES.ProofFixture.provider_identity)
            parameter = FIXTURES.ProofFixture.parameter
            advance = FIXTURES.ProofFixture.advance

            def begin(self, transport):
                self.advance()
                return super().begin(transport)

        self.agent = NET.MappedNetAgent(Authority(), lambda *row: self.events.append(row))
        self.agent.link = self.link

    def guard(self):
        pass

    def hold(self):
        NET.require(self.agent.phase == 'held' and not self.agent.pending.up, 'not a withdrawal')
        self.agent.guard()
        self.agent.link.verify(self.agent.owner, False)
        self.held = True

    def withdraw(self, channel, pending):
        receipt = pending.owner
        NET.require(self.agent.phase == 'sent' and self.agent.pending is pending and not pending.up,
                    'not a rejected interface withdrawal')
        self.agent.guard()
        self.agent.reject_withdrawn(channel, pending)
        self.agent.link.verify(receipt, False)
        self.withdrawn = True

    def close(self):
        NET.require(self.agent.phase == 'idle' and self.agent.owner is None, 'unclean release')
        self.agent.current.idle()
        self.released = True


def isolated(binary, scenario, original):
    NET.require(os.stat('/proc/self/ns/net').st_ino != os.fstat(original).st_ino, 'not isolated')
    subprocess.run(['mount', '--make-rprivate', '/'], check=True)
    subprocess.run(['mount', '-t', 'tmpfs', '-o', 'mode=0755,nodev,nosuid', 'private-test', '/run'], check=True)
    before = os.fstat(original).st_ino
    if scenario.startswith('prefix'):
        return tunnel(binary, scenario, before)
    NET.PrivateInterface.run('ip', 'link', 'add', 'ccmni0', 'type', 'dummy')
    session(binary, scenario, before, None)


def tunnel(binary, scenario, before):
    NET.require(os.stat('/proc/self/ns/net').st_ino != before and socket.if_nameindex() == [(1, 'lo')],
                'not an isolated TUN fixture')
    NET.PrivateInterface.run('ip', 'link', 'set', 'lo', 'down')
    NET.PrivateInterface.run('ip', 'addr', 'flush', 'dev', 'lo')
    with open('/dev/net/tun', 'r+b', buffering=0) as tun:
        fcntl.ioctl(tun, 0x400454ca, struct.pack('16sH22x', b'ccmni0', 0x1001))
        NET.PrivateInterface.run('ip', 'link', 'set', 'dev', 'ccmni0', 'multicast', 'off')
        session(binary, scenario, before, tun)


def session(binary, scenario, before, tun):
    if scenario == 'endpoint-absent':
        assert not os.path.lexists(PRIVATE.STATE)
        subprocess.run([binary, scenario], check=True, timeout=4)
        return
    PRIVATE.STATE.mkdir(mode=0o700)
    if scenario == 'endpoint-file':
        PRIVATE.SOCKET.touch(mode=0o600)
        subprocess.run([binary, scenario], check=True, timeout=4)
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(PRIVATE.SOCKET))
        PRIVATE.SOCKET.chmod(0o600)
        if scenario == 'endpoint-mode':
            PRIVATE.SOCKET.chmod(0o660)
        if scenario == 'endpoint-directory':
            PRIVATE.STATE.chmod(0o750)
        if scenario == 'endpoint-link':
            target = PRIVATE.SOCKET.rename(PRIVATE.STATE / 'target')
            PRIVATE.SOCKET.symlink_to(target)
        listener.listen(1)
        listener.settimeout(4)
        child = subprocess.Popen([binary, scenario])
        try:
            if scenario in ('alias', 'early-replace') or scenario.startswith('endpoint-'):
                assert child.wait(timeout=5) == 0
                listener.setblocking(False)
                try:
                    listener.accept()
                except BlockingIOError:
                    return
                raise AssertionError('unexpected private connection')
            peer, _ = listener.accept()
            with peer, patch.object(NET.PrivateInterface, 'original_namespace', return_value=before):
                peer.settimeout(4)
                begin = PRIVATE.receive(peer)
                assert re.fullmatch('BEGIN-PREFIX-V1 fixture-modem-generation [a-f0-9-]{36}', begin), begin
                dma = SimulatedDma(scenario, tun)
                refusals = {'refuse': 'DENIED', 'legacy-ready': 'READY', 'version-ready': 'READY-PREFIX-V2',
                            'extra-ready': 'READY-PREFIX-V1 surplus'}
                if scenario in refusals:
                    PRIVATE.reply(peer, refusals[scenario])
                    assert child.wait(timeout=4) == 0
                elif scenario in ('wrong-token', 'legacy-done'):
                    PRIVATE.reply(peer, 'READY-PREFIX-V1')
                    assert PRIVATE.receive(peer) == 'SELECT\t+EDRETRY: "ims"'
                    PRIVATE.reply(peer, 'SELECTED')
                    assert PRIVATE.receive(peer).startswith('EVENT\t+EIF: 100,')
                    if scenario == 'legacy-done':
                        PRIVATE.reply(peer, 'CLAIM 1 100 UP')
                        assert PRIVATE.receive(peer) == 'OK 1 100 UP'
                        PRIVATE.reply(peer, 'DONE 1 100 UP')
                        assert child.wait(timeout=4) == 0
                    else:
                        PRIVATE.reply(peer, 'CLAIM 1 900 UP')
                elif scenario == 'lost-peer' or scenario.startswith('prefix-lost-'):
                    send = PRIVATE.reply

                    def interrupt(client, text):
                        send(client, text)
                        if scenario == 'lost-peer' and text == 'WAIT 1 100 UP':
                            time.sleep(0.2)
                            client.shutdown(socket.SHUT_RDWR)
                        elif text.startswith('APPLIED '):
                            link = dma.agent.link
                            if scenario == 'prefix-lost-address':
                                link.run('ip', '-6', 'address', 'del', link.global_address + '/64', 'dev', 'ccmni0')
                            elif scenario == 'prefix-lost-slot':
                                link.generation += 1
                            elif scenario == 'prefix-lost-preferred':
                                link.clock = lambda: link.received + 60 * 10**9
                            elif scenario == 'prefix-lost-mapping':
                                dma.agent.current.advance()
                            elif scenario == 'prefix-lost-renewal':
                                link.received -= 4000000000
                                link.proof = NET.replace(link.proof, received=link.received)
                                link.renewal = link.clock()

                    with patch.object(PRIVATE, 'reply', interrupt):
                        try:
                            PRIVATE.serve(peer, dma)
                        except NET.InterfaceError:
                            peer.shutdown(socket.SHUT_RDWR)
                    assert not dma.released and dma.agent.phase == 'up'
                    if scenario == 'prefix-lost-renewal':
                        assert dma.agent.link.renewed and not any(row[0] == 'prefix-renewed' for row in dma.events)
                else:
                    try:
                        PRIVATE.serve(peer, dma)
                    except (NET.InterfaceError, ConnectionError):
                        if scenario.startswith(('deferred-', 'boundary-', 'overlap-', 'prefix-delay-readback')) or scenario in ('success', 'late', 'extended', 'prefix', 'prefix-overlap',
                                                                          'prefix-absent', 'prefix-delay', 'prefix-delay-mtu', 'prefix-poll-mtu', 'prefix-fallback'):
                            raise
                    if scenario.startswith('ack-'):
                        assert child.wait(timeout=4) == 0
                    if scenario.startswith('overlap-') or scenario == 'prefix-overlap':
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.extra
                        assert not dma.agent.link.global_address and dma.agent.link.mtu == 1500
                        assert [row[0] for row in dma.events if row[0].startswith('applying-')] == (
                            ['applying-ipadd', 'applying-mtu'] if scenario == 'overlap-address' else
                            ['applying-mtu', 'applying-ipadd']) * 2
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == (
                            [100] * 4 + [900] * 4 if scenario == 'prefix-overlap' else [100] * 3 + [900] * 3)
                    elif scenario in ('prefix-early', 'prefix-rebind'):
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.global_address
                        assert [row[0] for row in dma.events if row[0].startswith('prefix-')] == (
                            (['prefix-absent'] if scenario == 'prefix-early' else []) +
                            ['prefix-derived', 'prefix-absent', 'prefix-derived'])
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == [100]*3 + [900]*3
                    elif scenario == 'prefix-infinite':
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.global_address
                        assert [row[0] for row in dma.events if row[0].startswith('prefix-')] == ['prefix-derived'] * 2
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == [100]*3 + [900]*3
                    elif scenario in ('prefix-renew', 'prefix-ndopt'):
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.global_address
                        assert [row[0] for row in dma.events if row[0].startswith('prefix-')] == [
                            'prefix-derived', 'prefix-renewed'] * 2
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == [100]*3 + [900]*3
                    elif scenario == 'prefix-delay-link-reorder':
                        assert dma.agent.link.reordered and not dma.agent.link.released and not dma.released
                        assert sum(row[0] == 'confirmed' for row in dma.events) == 2
                    elif scenario in ('prefix-delay-link', 'prefix-delay-link-remove'):
                        assert dma.released and not dma.agent.link.extra and not dma.agent.link.global_address
                        assert [row[0] for row in dma.events if row[0].startswith('prefix-')] == [
                            'prefix-absent', 'prefix-derived', 'prefix-absent']
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == (
                            [100] * (5 if scenario.endswith('-remove') else 4) + [900, 900])
                    elif scenario in ('prefix-delay', 'prefix-delay-mtu') or scenario.startswith('prefix-delay-readback'):
                        assert dma.released and [row[0] for row in dma.events if row[0].startswith('prefix-')] == [
                            'prefix-absent', 'prefix-derived', 'prefix-absent']
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == [100, 100, 100, 900, 900]
                    elif scenario == 'prefix-delay-wrong':
                        assert not dma.released and not dma.agent.link.released
                    elif scenario in ('prefix', 'prefix-ack', 'prefix-absent', 'prefix-poll-mtu', 'prefix-fallback') or scenario.startswith('prefix-vops-final-'):
                        derived = scenario in ('prefix', 'prefix-ack') or scenario.startswith('prefix-vops-final-')
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.global_address
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == (
                            [100, 100, 100, 900, 900, 900] if derived else [100, 100, 900, 900])
                        assert [row[0] for row in dma.events if row[0].startswith('prefix-')] == [
                            'prefix-derived' if derived else 'prefix-absent'] * 2
                    elif scenario == 'prefix-early-down':
                        assert not dma.released and dma.agent.phase == 'prepared'
                        assert dma.events[-1][0] == 'prefix-derived' and dma.agent.pending.operation == 'global'
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True]
                    elif scenario.startswith('prefix-'):
                        assert not dma.released and not getattr(dma, 'held', False)
                        assert dma.agent.phase == {'prefix-changed': 'uncertain', 'prefix-rejected': 'held',
                                                   'prefix-timeout': 'sent'}[scenario]
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True]
                    elif scenario.startswith(('deferred-', 'boundary-')):
                        assert dma.released and dma.agent.phase == 'idle'
                    elif scenario in ('success', 'late', 'early-down-alone', 'early-down-detach', 'early-down-detach-first',
                                      'ack-claim', 'ack-command', 'ack-terminal', 'ack-terminal-reset', 'ack-release'):
                        assert dma.released and [row[0] for row in dma.events] == [
                            'applying', 'configured', 'sending', 'confirmed', 'prefix-absent',
                            'applying', 'configured', 'sending', 'confirmed'] * 2
                        assert [row[1].transport for row in dma.events if row[0] == 'confirmed'] == [100, 100, 900, 900]
                    elif scenario in ('ack-terminal-timeout', 'ack-terminal-reject', 'ack-terminal-owner'):
                        assert not dma.released and dma.agent.phase == 'up'
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True]
                    elif scenario == 'extended':
                        assert dma.released and dma.agent.phase == 'idle' and not dma.agent.link.extra
                        assert dma.agent.link.mtu == 1500 and dma.agent.revision == 7
                        assert sum(row[0] == 'verified-mtu' for row in dma.events) == 4
                        assert [row[0] for row in dma.events if row[0].startswith('configured-ip')] == [
                            'configured-ipadd', 'configured-ipdel', 'configured-ipadd']
                    elif scenario in ('ip-rejected', 'ip-timeout'):
                        assert not dma.released and not getattr(dma, 'held', False)
                        assert dma.agent.pending.operation == 'ipadd'
                        assert dma.agent.phase == ('held' if scenario == 'ip-rejected' else 'sent')
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True]
                    elif scenario in ('early-down-owner', 'early-down-duplicate', 'early-down-update'):
                        assert not dma.released and not any(row[0] == 'confirmed' and not row[2] for row in dma.events)
                    elif scenario in ('down-rejected', 'detach-rejected', 'early-down-rejected'):
                        assert not dma.released and dma.withdrawn and not getattr(dma, 'held', False)
                        assert dma.agent.phase == 'idle' and dma.agent.owner is None and dma.agent.pending is None
                        assert dma.events[-1][0] == 'withdrawn-unconfirmed' and dma.events[-1][2] is False
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True]
                    elif scenario in ('stop-down-rejected-other',):
                        assert not dma.released and dma.withdrawn and dma.agent.phase == 'idle'
                        assert dma.events[-1][0] == 'withdrawn-unconfirmed' and dma.events[-1][2] is False
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True, False, True]
                    elif scenario == 'stop-down-rejected':
                        assert dma.released and dma.withdrawn and not getattr(dma, 'held', False)
                        assert dma.agent.phase == 'idle' and dma.agent.owner is None and dma.agent.pending is None
                        assert dma.events[-1][0] == 'withdrawn-unconfirmed' and dma.events[-1][2] is False
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == [True, False, True]
                        assert [row[0] for row in dma.events].count('applying') == 4
                    elif scenario == 'up-rejected':
                        assert not dma.released and not dma.withdrawn
                        assert dma.agent.phase == 'held' and not getattr(dma, 'held', False)
                        assert dma.events[-1][0] == 'rejected' and dma.events[-1][2] is True
                        assert [row[2] for row in dma.events if row[0] == 'confirmed'] == []
                    else:
                        assert not dma.released and not any(row[0] == 'confirmed' for row in dma.events)
            assert child.wait(timeout=5) == 0
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


class PrefixHandshake(unittest.TestCase):
    def setUp(self):
        self.peer, self.manager = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.peer.close)
        self.addCleanup(self.manager.close)
        self.manager.settimeout(1)
        self.start_dma = self.enterContext(patch.object(PRIVATE.PrivateDma, 'start', autospec=True))
        self.run = self.enterContext(patch.object(PRIVATE.PrivateDma, 'run'))
        self.journal = Mock()

    def tearDown(self):
        self.run.assert_not_called()

    def test_old_entry_rejected_before_preflight(self):
        with patch.object(sys, 'argv', ['helper', '--serve-once', 'boot', '123', '10', 'a' * 64]), \
                patch.object(os, 'geteuid', return_value=0), patch.object(os, 'umask') as preflight, \
                self.assertRaisesRegex(NET.InterfaceError, 'explicit isolated prefix'):
            PRIVATE.main()
        preflight.assert_not_called()
        self.start_dma.assert_not_called()

    def test_old_or_unbound_request_rejected_before_dma(self):
        with patch.object(PRIVATE, 'check_manager') as check, patch.object(PRIVATE, 'PrivateDma') as factory:
            for packet in ('BEGIN boot:fixture tx', 'BEGIN-PREFIX-V2 boot:fixture tx',
                           'BEGIN-PREFIX-V1 other:fixture tx', 'BEGIN-PREFIX-V1 boot:fixture tx extra'):
                PRIVATE.reply(self.manager, packet)
                with self.subTest(packet=packet), self.assertRaises((NET.InterfaceError, ValueError)):
                    PRIVATE.accept_session(self.peer, 'boot', 123, 10, 'a' * 64, self.journal)
        check.assert_not_called()
        factory.assert_not_called()
        self.journal.assert_not_called()

    def test_non_prefix_link_never_starts(self):
        dma = PRIVATE.PrivateDma(Mock(), self.journal)
        for enabled, link in ((False, NET.PrefixInterface()), (True, NET.PrivateInterface())):
            dma.prefix, dma.link = enabled, link
            with self.assertRaisesRegex(NET.InterfaceError, 'prefix policy required'):
                PRIVATE.serve(self.peer, dma)
        self.start_dma.assert_not_called()

    def test_replaced_link_not_ready(self):
        dma = PRIVATE.PrivateDma(Mock(), self.journal, prefix=True)
        dma.agent = Mock(link=NET.PrefixInterface())
        with self.assertRaisesRegex(NET.InterfaceError, 'wrong prefix interface'):
            PRIVATE.serve(self.peer, dma)
        self.manager.setblocking(False)
        with self.assertRaises(BlockingIOError):
            PRIVATE.receive(self.manager)

    def test_explicit_session_constructs_prefix_dma(self):
        def simulate_start(dma):
            self.assertIs(dma.prefix, True)
            self.assertIsInstance(dma.link, NET.PrefixInterface)
            dma.agent = Mock(link=dma.link, phase='idle')

        self.start_dma.side_effect = simulate_start
        PRIVATE.reply(self.manager, 'BEGIN-PREFIX-V1 boot:fixture tx')
        PRIVATE.reply(self.manager, 'RELEASE')
        with patch.object(PRIVATE, 'check_manager') as check, patch.object(NET, 'SessionIdentity') as identity, \
                patch.object(PRIVATE.PrivateDma, 'close') as close:
            PRIVATE.accept_session(self.peer, 'boot', 123, 10, 'a' * 64, self.journal)
        check.assert_called_once_with(123, 10, 'a' * 64)
        identity.assert_called_once_with('boot:fixture', 'tx', 123, 10)
        identity.return_value.check_owner.assert_called_once_with()
        self.start_dma.assert_called_once()
        self.assertEqual(PRIVATE.receive(self.manager), 'READY-PREFIX-V1')
        self.assertEqual(PRIVATE.receive(self.manager), 'RELEASED')
        close.assert_called_once_with()


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=ROOT / 'out')))
        for suffix in ('', '-control', '-bearer'):
            source = (ROOT / f'scripts/mm-ims{suffix}-pecm30.c').read_text()
            (directory / f'ims{suffix}-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
        (directory / 'ims-shutdown-actual.inc').write_bytes((ROOT / 'scripts/mm-ims-shutdown-pecm30.inc').read_bytes())
        cls.binary = directory / 'controller'
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-O1', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie',
                        '-I', directory, '-I', ROOT / 'scripts', ROOT / 'scripts/tests/pecm30-ims-private-runtime.c',
                        '-o', cls.binary, *flags], check=True)

    def scenario(self, name):
        original = os.open('/proc/self/ns/net', os.O_RDONLY)
        try:
            subprocess.run(['unshare', '-Urnm', sys.executable, '-IB', __file__, '--inside', self.binary, name,
                            str(original)], pass_fds=(original,), check=True, timeout=18)
        finally:
            os.close(original)

    def test_full_handshake(self):
        self.scenario('success')

    def test_ack_during_claim(self):
        self.scenario('ack-claim')

    def test_ack_during_command(self):
        self.scenario('ack-command')

    def test_ack_during_terminal(self):
        self.scenario('ack-terminal')

    def test_ack_during_terminal_timeout(self):
        self.scenario('ack-terminal-timeout')

    def test_ack_during_terminal_reject(self):
        self.scenario('ack-terminal-reject')

    def test_ack_during_terminal_owner(self):
        self.scenario('ack-terminal-owner')

    def test_ack_during_terminal_reset(self):
        self.scenario('ack-terminal-reset')

    def test_ack_during_prefix(self):
        self.scenario('prefix-ack')

    def test_ack_during_release(self):
        self.scenario('ack-release')

    def test_regrant_after_both_replies(self):
        self.scenario('boundary-regrant-full')

    def test_vops_gate_config_in_flight(self):
        self.scenario('boundary-vops-config')

    def test_vops_gate_while_query_pending(self):
        self.scenario('boundary-vops-pending')

    def test_vops_gate_stale_query_after_restore(self):
        self.scenario('boundary-vops-stale')

    def test_vops_probe_without_new_indication(self):
        self.scenario('boundary-probe-fresh')

    def test_vops_probe_newer_withdrawal(self):
        self.scenario('boundary-probe-withdrawn')

    def test_vops_probe_registration_superseded(self):
        self.scenario('boundary-probe-superseded')

    def test_vops_probe_budget_exhausted(self):
        self.scenario('boundary-probe-exhausted')

    def test_vops_final_fresh(self):
        self.scenario('prefix-vops-final-fresh')

    def test_vops_final_withdrawn(self):
        self.scenario('prefix-vops-final-withdrawn')

    def test_vops_final_superseded(self):
        self.scenario('prefix-vops-final-superseded')

    def test_vops_gate_registered(self):
        self.scenario('boundary-vops-active')

    def test_vops_gate_restore_during_ack(self):
        self.scenario('boundary-vops-queued')

    def test_regrant_preserves_voice(self):
        self.scenario('boundary-regrant-voice-stays')

    def test_regrant_preserves_sms(self):
        self.scenario('boundary-regrant-sms-stays')

    def test_regrant_superseded_by_withdrawal(self):
        self.scenario('boundary-regrant-withdrawn')

    def test_regrant_superseded_by_reset(self):
        self.scenario('boundary-regrant-reset')

    def test_endpoint_absent_no_fallback(self):
        self.scenario('endpoint-absent')

    def test_endpoint_not_a_socket(self):
        self.scenario('endpoint-file')

    def test_endpoint_symlink(self):
        self.scenario('endpoint-link')

    def test_endpoint_insecure_directory(self):
        self.scenario('endpoint-directory')

    def test_endpoint_insecure_socket(self):
        self.scenario('endpoint-mode')

    def test_prefix_renew(self):
        self.scenario('prefix-renew')

    def test_prefix_ndopt(self):
        self.scenario('prefix-ndopt')

    def test_infinite_lifetime_handover(self):
        self.scenario('prefix-infinite')

    def test_prefix_after_registration(self):
        self.scenario('prefix-early')

    def test_prefix_after_interface_rebind(self):
        self.scenario('prefix-rebind')

    def test_voice_withdrawal_preserves_registered_sms(self):
        self.scenario('boundary-sms-remains')

    def test_sms_withdrawal_preserves_voice_epoch(self):
        self.scenario('boundary-voice-remains')

    def test_sms_profile_rejects_unrequested_voice(self):
        self.scenario('boundary-sms-only')

    def test_unrequested_video_never_becomes_available(self):
        self.scenario('boundary-extra-video')

    def test_prefix_renew_missing_kernel_update(self):
        self.scenario('prefix-lost-renewal')

    def test_overlap_mtu_first(self):
        self.scenario('overlap-mtu')

    def test_overlap_address_first(self):
        self.scenario('overlap-address')

    def test_overlap_global_confirmation(self):
        self.scenario('prefix-overlap')

    def test_overlap_duplicate(self):
        self.scenario('invalid-queue-duplicate')

    def test_overlap_mismatched_owner(self):
        self.scenario('invalid-queue-owner')

    def test_overlap_primary(self):
        self.scenario('invalid-queue-primary')

    def test_overlap_unowned_delete(self):
        self.scenario('invalid-queue-delete')

    def test_before_up_confirmation(self):
        self.scenario('boundary-up')

    def test_during_down_confirmation(self):
        self.scenario('boundary-down')

    def test_detach_before_ifdown(self):
        self.scenario('boundary-detach')

    def test_early_down_without_detach(self):
        self.scenario('early-down-alone')

    def test_early_down_before_detach(self):
        self.scenario('early-down-detach')

    def test_early_down_after_detach(self):
        self.scenario('early-down-detach-first')

    def test_early_down_conflicting_prefix(self):
        self.scenario('prefix-early-down')

    def test_early_down_rejected(self):
        self.scenario('early-down-rejected')

    def test_early_down_wrong_owner(self):
        self.scenario('early-down-owner')

    def test_early_down_duplicate(self):
        self.scenario('early-down-duplicate')

    def test_early_down_update(self):
        self.scenario('early-down-update')

    def test_detach_before_config_ack(self):
        self.scenario('boundary-detach-config')

    def test_detach_crossing_first_interface(self):
        self.scenario('boundary-detach-crossing')

    def test_detach_during_recheck(self):
        self.scenario('boundary-detach-query')

    def test_last_query_cancelled_by_detach(self):
        self.scenario('boundary-detach-deferred')

    def test_detach_without_release_proof(self):
        self.scenario('detach-rejected')

    def test_deregister_during_update(self):
        self.scenario('boundary-busy')

    def test_capability_loss_during_update(self):
        self.scenario('boundary-capability')

    def test_deferred_last_query(self):
        self.scenario('deferred-last')

    def test_deferred_deadline(self):
        self.scenario('deferred-deadline')

    def test_lost_peer(self):
        self.scenario('lost-peer')

    def test_lost_global_address(self):
        self.scenario('prefix-lost-address')

    def test_lost_prefix_generation(self):
        self.scenario('prefix-lost-slot')

    def test_lost_preferred_time(self):
        self.scenario('prefix-lost-preferred')

    def test_lost_mapping(self):
        self.scenario('prefix-lost-mapping')

    def test_mtu_during_prefix_poll(self):
        self.scenario('prefix-poll-mtu')

    def test_delayed_prefix(self):
        self.scenario('prefix-delay')

    def test_last_query_after_prefix(self):
        self.scenario('prefix-delay-readback')

    def test_last_query_prefix_just_before_timer(self):
        self.scenario('prefix-delay-readback-imminent')

    def test_last_query_prefix_short_window(self):
        self.scenario('prefix-delay-readback-short')

    def test_last_query_notification_while_waiting(self):
        self.scenario('prefix-delay-readback-notified')

    def test_last_query_cancelled_by_notification(self):
        self.scenario('prefix-delay-readback-urc')

    def test_last_query_never_extends_deadline(self):
        self.scenario('prefix-delay-readback-expiry')

    def test_last_query_without_prefix(self):
        self.scenario('prefix-fallback')

    def test_overlap_delayed_mtu(self):
        self.scenario('prefix-delay-mtu')

    def test_iid_secondary_before_prefix(self):
        self.scenario('prefix-delay-link')

    def test_iid_removed_before_prefix(self):
        self.scenario('prefix-delay-link-remove')

    def test_iid_reordered_before_prefix(self):
        self.scenario('prefix-delay-link-reorder')

    def test_delayed_prefix_wrong_generation(self):
        self.scenario('prefix-delay-wrong')

    def test_global_address_two_generations(self):
        self.scenario('prefix')

    def test_absent_prefix_no_claim(self):
        self.scenario('prefix-absent')

    def test_replaced_prefix_no_confirmation(self):
        self.scenario('prefix-changed')

    def test_rejected_global_address(self):
        self.scenario('prefix-rejected')

    def test_timeout_global_address(self):
        self.scenario('prefix-timeout')

    def test_mtu_race_add_remove_and_implicit_cleanup(self):
        self.scenario('extended')

    def test_only_one_pending_mtu(self):
        self.scenario('double-mtu')

    def test_no_aliased_port(self):
        self.scenario('alias')

    def test_no_replacement_during_prerequisites(self):
        self.scenario('early-replace')

    def test_rejected_secondary_address(self):
        self.scenario('ip-rejected')

    def test_uncertain_secondary_address(self):
        self.scenario('ip-timeout')

    def test_late_release(self):
        self.scenario('late')

    def test_refusal_before_activation(self):
        self.scenario('refuse')

    def test_legacy_ready(self):
        self.scenario('legacy-ready')

    def test_unknown_ready_version(self):
        self.scenario('version-ready')

    def test_surplus_ready(self):
        self.scenario('extra-ready')

    def test_no_silent_prefix_skip(self):
        self.scenario('legacy-done')

    def test_conflicting_token(self):
        self.scenario('wrong-token')

    def test_withdrawal_before_confirmation(self):
        self.scenario('withdrawn')

    def test_replaced_command_port(self):
        self.scenario('replace')

    def test_ambiguous_terminal(self):
        self.scenario('timeout')

    def test_real_down_rejection_not_pending_or_released(self):
        self.scenario('down-rejected')

    def test_stop_with_rejected_withdrawal_releases_cleanly(self):
        self.scenario('stop-down-rejected')

    def test_stop_with_unexpected_down_rejection_still_faults(self):
        self.scenario('stop-down-rejected-other')

    def test_rejected_activation(self):
        self.scenario('up-rejected')

    def test_replaced_data_object(self):
        self.scenario('replace-data')

    def test_rsra_timeout(self):
        self.scenario('rsra-timeout')

    def test_unexpected_eif_response(self):
        self.scenario('eif-surplus')


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == '--inside':
        isolated(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        unittest.main()
