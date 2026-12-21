#!/usr/bin/env python3
"""Local only: no modem, no default routes and no command transmission."""

from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('ims_netagent', Path(__file__).with_name('pecm30-ims-netagent.py'))
NET = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = NET
SPEC.loader.exec_module(NET)
UP = '+EIF: 100, ifup, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0'
DOWN = '+EIF: 100, ifdown, 0'


class Fixture:
    up = False

    def inspect(self, owner):
        pass

    def verify(self, owner, up):
        NET.require(self.up == up, 'changed interface')

    def apply(self, owner, up, guard):
        guard()
        self.verify(owner, not up)
        self.up = up


class ProofFixture(NET.LhifAuthority):
    def __init__(self):
        self.count = 10
        self.number = 0
        self.result = '0'
        self.changed = False
        super().__init__('fixture', '5a16e40c-3106-44a4-bff9-5a79587d3857', 101, 123)

    def check_owner(self):
        NET.require(not self.changed, 'lost ownership')

    @classmethod
    def provider_identity(cls):
        return 1, 2, 3

    def parameter(self, module, name):
        if name == 'ims_binding':
            netns = os.stat('/proc/self/ns/net').st_ino
            return (f'netns={netns} ifindex=2 run=1 ready={int(bool(self.number))} '
                    f'txq={3 if self.number else 0} generation={self.number}')
        return {'rpc_lhif_requests': str(self.count), 'rpc_lhif_queue': '3',
                'rpc_lhif_netif': '0', 'rpc_lhif_result': self.result}[name]

    def advance(self):
        self.count += 1
        self.number += 1


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(NET.PrivateInterface, 'original_namespace', return_value=0))
        self.authority = ProofFixture()
        self.agent = NET.MappedNetAgent(self.authority, lambda *entry: None)
        self.agent.link = Fixture()

    def select(self):
        self.agent.indicate(2, '+EDRETRY: "ims"')

    def test_update_parser_scope(self):
        octets = 'FE:80:' + '00:' * 13 + 'AC'
        for event in ('ipadd', 'ipdel'):
            line = f'+EIF: 900, {event}, 2, {octets.lower()}'
            self.assertEqual(NET.update_event(line), (900, event, octets))
            for change in ('01', '00'):
                with self.assertRaises(NET.InterfaceError):
                    NET.update_event(line[:-2] + change)
            with self.assertRaises(NET.InterfaceError):
                NET.update_event(line.replace('fe:80', '20:01'))
            for malformed in (line + ', 0', line + '\r', line.replace('900', '901'), line.replace(', 2,', ', 1,')):
                self.assertIsNone(NET.update_event(malformed))
        for mtu in (1279, 1501):
            with self.assertRaises(NET.InterfaceError):
                NET.update_event(f'+EIF: 100, mtu, {mtu}')

    def test_update_wrong_transport_or_replaced_mapping(self):
        self.select()
        self.authority.advance()
        self.agent.indicate(44, UP)
        self.agent.claim()
        self.agent.complete(45, self.agent.pending, 'OK')
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, '+EIF: 900, mtu, 1440')
        self.authority.advance()
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, '+EIF: 100, mtu, 1440')
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_no_mapping(self):
        self.select()
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, UP)
        self.assertFalse(self.agent.link.up)
        self.assertTrue(self.authority.failed)

    def test_negative_rpc(self):
        self.select()
        self.authority.advance()
        self.authority.result = '-95'
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, UP)
        self.assertFalse(self.agent.link.up)

    def test_unselected_or_ambiguous(self):
        self.authority.advance()
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, UP)
        self.select()
        self.authority.count += 1
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(44, UP)
        self.assertFalse(self.agent.link.up)

    def test_mapping_changed_before_approval(self):
        self.select()
        self.authority.advance()
        self.agent.indicate(44, UP)
        self.authority.advance()
        with self.assertRaises(NET.InterfaceError):
            self.agent.claim()
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_empty_selection_before_approval(self):
        self.select()
        self.authority.advance()
        self.agent.indicate(44, UP)
        with self.assertRaises(NET.InterfaceError):
            self.agent.indicate(2, '+EDRETRY: ""')
        with self.assertRaises(NET.InterfaceError):
            self.agent.claim()

    def test_mapping_late_terminal(self):
        self.select()
        self.authority.advance()
        self.agent.indicate(44, UP)
        self.agent.claim()
        self.authority.changed = True
        with self.assertRaises(NET.InterfaceError):
            self.agent.complete(45, self.agent.pending, 'OK')
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_new_mapping_required_for_each_id(self):
        for transport in ('100', '900'):
            self.select()
            self.authority.advance()
            for line in (UP, DOWN):
                self.agent.indicate(44, line.replace('100', transport))
                channel, command = self.agent.claim()
                self.assertEqual(channel, 45)
                self.assertTrue(command.startswith('AT+EIF=' + transport + ','))
                self.agent.complete(channel, self.agent.pending, 'OK')
            self.assertEqual(self.agent.phase, 'idle')
            self.assertIsNone(self.authority.transport)
        self.assertEqual(self.agent.last_generation, 2)


class PrefixTests(unittest.TestCase):
    owner = NET.Receipt('fixture', 42, 2, 100, 1, True, True)
    raw = 'ready generation=1 network=20010db800530001 preferred=60 valid=120 mtu=1400 received=100'

    def test_infinite_prefix_is_bound_to_ra_and_generation(self):
        link = NET.PrefixInterface()
        forever = 0xffffffff
        raw = self.raw.replace('preferred=60 valid=120', f'preferred={forever} valid={forever}')
        link.proof = NET.PrefixProof.parse(raw, self.owner, 'ready', 100)
        link.global_address = link.proof.address
        link.clock = lambda: 86400 * 10**9
        released = raw.replace('ready', 'released')
        link.read_slot = lambda: released
        address = dict(family='inet6', scope='global', dynamic=True, protocol='kernel_ra', local='2001:db8:53:1::1',
                       prefixlen=64, preferred_life_time=forever, valid_life_time=forever)
        link.verify_global(self.owner, [address])
        with patch.object(link, 'write_slot') as send:
            self.assertFalse(link.renew(self.owner, lambda: self.fail('unexpected renewal')))
            send.assert_not_called()
        for change in (dict(protocol='static'), dict(protocol=None), dict(dynamic=False), dict(deprecated=True),
                       dict(valid_life_time=forever-1), dict(preferred_life_time=60)):
            with self.assertRaises(NET.InterfaceError):
                link.verify_global(self.owner, [{**address, **change}])
        for receipt in (released + f' renew={link.clock()}', released.replace('generation=1', 'generation=2'),
                        released.replace(str(forever), '60', 1), released.replace(str(forever), str(forever+1))):
            link.read_slot = lambda: receipt
            with self.assertRaises(NET.InterfaceError):
                link.verify_global(self.owner, [address])
        with self.assertRaises(NET.InterfaceError):
            NET.PrefixProof.parse(raw, self.owner, 'ready', 3000000100)

    def test_renewal_requires_original_proof_and_fresh_stamp(self):
        link = NET.PrefixInterface()
        link.proof = NET.PrefixProof.parse(self.raw, self.owner, 'ready', 100)
        link.global_address = link.proof.address
        link.clock = lambda: 6000000100
        raw = self.raw.replace('ready', 'released')
        link.read_slot = lambda: raw
        self.assertIsNone(link.renewal_stamp(self.owner))
        current = raw + ' renew=6000000000'
        link.read_slot = lambda: current
        self.assertEqual(link.renewal_stamp(self.owner), 6000000000)
        for wrong in (current.replace('generation=1', 'generation=2'), current.replace('received=100', 'received=101'),
                      current.replace('mtu=1400', 'mtu=1440'), current.replace('preferred=60', 'preferred=61'),
                      current.replace('network=2', 'network=3'), current + ' renew=6000000000', raw + ' renew=invalid',
                      raw + ' renew=3000000100', raw + ' renew=6000000101', raw + ' renew=0'):
            link.read_slot = lambda: wrong
            with self.assertRaises(NET.InterfaceError):
                link.renewal_stamp(self.owner)

    def test_renewal_cannot_borrow_replaced_receipt(self):
        link = NET.PrefixInterface()
        link.proof = NET.PrefixProof.parse(self.raw, self.owner, 'ready', 100)
        link.global_address = link.proof.address
        link.clock = lambda: 6000000100
        link.lifetimes = 54, 114
        link.verify = lambda owner, up: None
        raw = self.raw.replace('ready', 'released')
        with patch.object(link, 'write_slot') as send, patch.object(link, 'read_slot', side_effect=[
                raw + ' renew=6000000000', raw + ' renew=6000000001']):
            with self.assertRaises(NET.InterfaceError):
                link.renew(self.owner, lambda: None)
            send.assert_not_called()

    def test_receipt_scope_and_freshness(self):
        for field, bad in [('generation=1', 'generation=2'), ('network=2', 'network=f'), ('preferred=60', 'preferred=9'),
                           ('valid=120', 'valid=59'), ('mtu=1400', 'mtu=1501'), ('ready', 'released'),
                           ('received=100', 'received=101'), ('received=100', 'received=100 extra=1')]:
            with self.assertRaises(NET.InterfaceError):
                NET.PrefixProof.parse(self.raw.replace(field, bad), self.owner, 'ready', 100)
        with self.assertRaises(NET.InterfaceError):
            NET.PrefixProof.parse(self.raw, self.owner, 'ready', 3000000100)
        with self.assertRaises(NET.InterfaceError):
            NET.PrefixProof.parse(self.raw.replace('ready', 'released'), self.owner, 'released', 60000000100)

    def test_kernel_readback_exact(self):
        link = NET.PrefixInterface()
        link.proof = NET.PrefixProof.parse(self.raw, self.owner, 'ready', 100)
        link.global_address = link.proof.address
        link.clock = lambda: 200
        link.read_slot = lambda: self.raw.replace('ready', 'released')
        address = dict(family='inet6', scope='global', dynamic=True, local='2001:db8:53:1::1', prefixlen=64,
                       preferred_life_time=59, valid_life_time=119)
        link.verify_global(self.owner, [address])
        for change in (dict(temporary=True), dict(deprecated=True), dict(tentative=True), dict(dadfailed=True),
                       dict(local='2001:db8:53:1::2'), dict(prefixlen=48), dict(valid_life_time=121),
                       dict(preferred_life_time=0), dict(dynamic=False), dict(preferred_life_time=True)):
            with self.assertRaises(NET.InterfaceError):
                link.verify_global(self.owner, [{**address, **change}])
        with self.assertRaises(NET.InterfaceError):
            link.verify_global(self.owner, [address, address])


class Tests(unittest.TestCase):
    def test_command_failure_does_not_expose_addresses(self):
        for error in (subprocess.CalledProcessError(1, ['ip', 'fe80::abcd']),
                      subprocess.TimeoutExpired(['ip', 'fe80::abcd'], 2)):
            with patch.object(subprocess, 'check_output', side_effect=error) as invoke:
                with self.assertRaises(NET.InterfaceError) as failure:
                    NET.PrivateInterface.run('ip', 'fe80::abcd')
                self.assertNotIn('fe80', str(failure.exception))
                self.assertTrue(failure.exception.__suppress_context__)
                self.assertEqual(invoke.call_args.kwargs['stderr'], subprocess.DEVNULL)

    def setUp(self):
        self.receipt = NET.Receipt('test-binding', 10, 2, 100, 1, True, True)
        self.history = []
        self.agent = NET.NetAgent(Fixture(), lambda: self.receipt, lambda *entry: self.history.append(entry))

    def test_requires_specific_authority(self):
        initial = self.receipt
        for options in ({'ordinary_idle': False}, {'gate_closed': False}, {'transport': 900}, {'generation': 0}):
            self.receipt = replace(initial, **options)
            with self.assertRaises(NET.InterfaceError):
                self.agent.prepare(44, UP)
        self.assertFalse(self.history)

    def test_wrong_events(self):
        for port, line in ((1, UP), (45, UP), (44, DOWN), (44, UP.replace('100', '101')),
                           (44, UP.replace('FE:80', '20:01')), (44, '+EIF: 100, ifup, 1, 192.0.2.1, 0')):
            with self.assertRaises(NET.InterfaceError):
                self.agent.prepare(port, line)
        self.assertFalse(self.history)

    def run_cycle(self, transport):
        for line, suffix in ((UP, '"up",2'), (DOWN, '"down",0')):
            self.agent.prepare(44, line.replace('100', str(transport)))
            self.assertEqual(self.agent.claim(), (45, f'AT+EIF={transport},"ifst",{suffix}'))
            with self.assertRaises(NET.InterfaceError):
                self.agent.claim()
            self.agent.complete(45, self.agent.pending, 'OK')
        self.assertEqual(self.agent.phase, 'idle')

    def test_serialized_transports(self):
        self.run_cycle(100)
        with self.assertRaises(NET.InterfaceError):
            self.agent.prepare(44, UP)
        self.receipt = replace(self.receipt, transport=900, generation=2)
        self.run_cycle(900)
        self.assertEqual([row[0] for row in self.history], ['applying', 'configured', 'sending', 'confirmed'] * 4)

    def test_stale_callback(self):
        self.agent.prepare(44, UP)
        old = self.agent.pending
        self.agent.claim()
        self.agent.complete(45, old, 'OK')
        self.agent.prepare(44, DOWN)
        self.agent.claim()
        with self.assertRaises(NET.InterfaceError):
            self.agent.complete(45, old, 'OK')
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_timeout_not_replayed(self):
        self.agent.prepare(44, UP)
        self.agent.claim()
        with self.assertRaises(NET.InterfaceError):
            self.agent.complete(45, self.agent.pending, 'timeout')
        with self.assertRaises(NET.InterfaceError):
            self.agent.prepare(44, UP)
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_withdrawn_before_claim(self):
        self.agent.prepare(44, UP)
        with self.assertRaises(NET.InterfaceError):
            self.agent.prepare(44, DOWN)
        with self.assertRaises(NET.InterfaceError):
            self.agent.claim()
        self.assertEqual(self.history[-1][0], 'interrupted')

    def test_withdrawn_during_command(self):
        self.agent.prepare(44, UP)
        self.agent.claim()
        with self.assertRaises(NET.InterfaceError):
            self.agent.prepare(44, DOWN)
        with self.assertRaises(NET.InterfaceError):
            self.agent.complete(45, self.agent.pending, 'OK')
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_readback_lost(self):
        self.agent.prepare(44, UP)
        self.agent.link.up = False
        with self.assertRaises(NET.InterfaceError):
            self.agent.claim()
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_changed_owner_after_intent(self):
        def journal(phase, *args):
            if phase == 'sending':
                self.receipt = replace(self.receipt, ifindex=3)
        self.agent.journal = journal
        self.agent.prepare(44, UP)
        with self.assertRaises(NET.InterfaceError):
            self.agent.claim()
        self.assertEqual(self.agent.phase, 'uncertain')

    def test_real_isolated_link(self):
        if '--inside' not in sys.argv:
            original = os.open('/proc/self/ns/net', os.O_RDONLY)
            try:
                subprocess.run(['unshare', '-Urn', sys.executable, '-IB', __file__, '--inside', str(original)],
                               pass_fds=(original,), check=True, timeout=30)
            finally:
                os.close(original)
            return

        class IsolatedInterface(NET.PrivateInterface):
            @staticmethod
            def original_namespace():
                return os.fstat(int(sys.argv[2])).st_ino

        class TestInterface(IsolatedInterface):
            @staticmethod
            def check_driver(link):
                NET.require(link['linkinfo']['info_kind'] == 'dummy', 'not the test device')

        namespace = os.stat('/proc/self/ns/net').st_ino
        self.assertNotEqual(namespace, TestInterface.original_namespace())
        link = TestInterface()
        link.run('ip', 'link', 'add', 'ccmni0', 'type', 'dummy')
        self.receipt = replace(self.receipt, namespace=namespace)
        with self.assertRaises(NET.InterfaceError):
            IsolatedInterface().inspect(self.receipt)
        self.agent.link = link
        self.run_cycle(100)
        self.receipt = replace(self.receipt, transport=900, generation=2)
        self.run_cycle(900)
        link.verify(self.receipt, False)
        authority = ProofFixture()
        mapped = NET.MappedNetAgent(authority, lambda *entry: None)
        mapped.link = link
        mapped.indicate(2, '+EDRETRY: "ims"')
        authority.advance()
        for line in (UP, DOWN):
            mapped.indicate(44, line)
            mapped.claim()
            mapped.complete(45, mapped.pending, 'OK')
        link.verify(self.receipt, False)
        link.run('ip', 'link', 'add', 'other', 'type', 'dummy')
        with self.assertRaises(NET.InterfaceError):
            link.verify(self.receipt, False)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--inside':
        with patch.object(NET.PrivateInterface, 'original_namespace', return_value=os.fstat(int(sys.argv[2])).st_ino):
            unittest.main(argv=[sys.argv[0], 'Tests.test_real_isolated_link'])
    else:
        unittest.main()
