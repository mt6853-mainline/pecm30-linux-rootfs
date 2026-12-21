#!/usr/bin/env python3
"""Offline comparison of private IPv6 policies, using only a disposable TUN."""

import fcntl
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
import unittest


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def ip(*arguments):
    return subprocess.check_output(['ip', *arguments], text=True, timeout=3)


def advertisement(hops=255, onlink=False, *, options=('pio', 'mtu'), unicast=False, infinite=False):
    source = ipaddress.IPv6Address('fe80::2').packed
    destination = ipaddress.IPv6Address('fe80::1' if unicast else 'ff02::1').packed
    prefix = ipaddress.IPv6Address('2001:db8:53:1::').packed
    payload = struct.pack('!BBHBBHII', 134, 0, 0, 64, 0, 30, 0, 0)
    lifetimes = (0xffffffff, 0xffffffff) if infinite else (120, 60)
    fields = {
        'pio': struct.pack('!BBBBIII16s', 3, 4, 64, 0xc0 if onlink else 0x40, *lifetimes, 0, prefix),
        'mtu': struct.pack('!BBHI', 5, 1, 0, 1400),
        'sllao': struct.pack('!BB6s', 1, 1, bytes.fromhex('020000000002')),
    }
    payload += b''.join(fields[name] for name in options)
    pseudo = source + destination + struct.pack('!II', len(payload), 58) + payload
    checksum = sum(value for value, in struct.iter_unpack('!H', pseudo))
    while checksum > 65535:
        checksum = (checksum >> 16) + (checksum & 65535)
    payload = payload[:2] + struct.pack('!H', 65535 - checksum) + payload[4:]
    return struct.pack('!IHBB', 6 << 28, len(payload), 58, hops) + source + destination + payload


class KernelAddressTests(unittest.TestCase):
    def exercise(self, enabled, valid, onlink=False, extra=(), replace_primary=False,
                 options=('pio', 'mtu'), unicast=False, infinite=False):
        self.assertEqual(socket.if_nameindex(), [(1, 'lo')])
        with open('/dev/net/tun', 'r+b', buffering=0) as descriptor:
            fcntl.ioctl(descriptor, 0x400454ca, struct.pack('16sH22x', b'ccmni0', 0x1001))
            ip('link', 'set', 'dev', 'ccmni0', 'multicast', 'off')
            policy = dict(addr_gen_mode=1, accept_ra=int(enabled), autoconf=int(enabled),
                          accept_dad=0, router_solicitations=0, forwarding=0, disable_ipv6=0,
                          use_tempaddr=0, accept_ra_defrtr=0, accept_ra_pinfo=1, accept_ra_mtu=0,
                          accept_redirects=0, accept_ra_rtr_pref=0)
            for name, value in policy.items():
                node = Path('/proc/sys/net/ipv6/conf/ccmni0', name)
                if name == 'accept_ra_rtr_pref' and not node.exists():
                    continue
                node.write_text(str(value))
                self.assertEqual(node.read_text().strip(), str(value))
            ip('-6', 'address', 'add', 'fe80::1/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
            ip('link', 'set', 'dev', 'ccmni0', 'up')
            for address in extra:
                ip('-6', 'address', 'add', address + '/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
            if replace_primary:
                ip('-6', 'address', 'del', 'fe80::1/64', 'dev', 'ccmni0')
                ip('-6', 'address', 'add', 'fe80::1/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
            before, = json.loads(ip('-j', '-d', 'address', 'show', 'dev', 'ccmni0'))
            self.assertTrue({'NOARP', 'POINTOPOINT', 'UP'} <= set(before['flags']))
            self.assertNotIn('MULTICAST', before['flags'])
            self.assertEqual(before['link_type'], 'none')
            local = [entry['local'] for entry in before['addr_info'] if entry['scope'] == 'link']
            self.assertEqual(local, list(reversed(('fe80::1', *extra) if not replace_primary else (*extra, 'fe80::1'))))
            self.assertFalse(json.loads(ip('-j', '-6', 'address', 'show', 'scope', 'global')))
            packet = advertisement(255 if valid else 254, onlink, options=options, unicast=unicast, infinite=infinite)
            self.assertEqual(descriptor.write(packet), 88 + 8 * (len(options) - 1))
            time.sleep(0.25)
            link, = json.loads(ip('-j', '-6', 'address', 'show', 'dev', 'ccmni0'))
            addresses = [entry for entry in link['addr_info'] if entry['scope'] == 'global']
            self.assertEqual(len(addresses), int(enabled and valid))
            if addresses:
                entry, = addresses
                self.assertEqual(entry['local'], '2001:db8:53:1::af' if replace_primary else '2001:db8:53:1::1')
                self.assertEqual(entry['prefixlen'], 64)
                self.assertTrue(entry['dynamic'])
                self.assertFalse(any(entry.get(flag) for flag in ('deprecated', 'tentative', 'dadfailed', 'temporary')))
                if infinite:
                    self.assertEqual(entry['protocol'], 'kernel_ra')
                    self.assertEqual((entry['preferred_life_time'], entry['valid_life_time']), (0xffffffff, 0xffffffff))
                else:
                    self.assertTrue(0 < entry['preferred_life_time'] <= entry['valid_life_time'] <= 120)
            routes = json.loads(ip('-j', '-6', 'route', 'show', 'table', 'all'))
            self.assertFalse(any(route.get('dst') in (None, 'default', '::/0') or 'gateway' in route for route in routes))
            self.assertEqual(any(route.get('dst') == '2001:db8:53:1::/64' for route in routes), onlink)
            self.assertEqual(Path('/proc/sys/net/ipv6/conf/ccmni0/mtu').read_text().strip(), '1500')
            ip('link', 'set', 'dev', 'ccmni0', 'down')
            self.assertFalse(json.loads(ip('-j', '-6', 'address', 'show', 'scope', 'global')))

    def test_private_policy_no_global_address(self):
        self.exercise(False, True)

    def test_inherited_iid_without_default_route(self):
        self.exercise(True, True)

    def test_infinite_pio_mtu(self):
        self.exercise(True, True, infinite=True)

    def test_infinite_pio_unicast_sllao(self):
        self.exercise(True, True, options=('sllao', 'pio'), unicast=True, infinite=True)

    def test_multicast_sllao_first(self):
        self.exercise(True, True, options=('sllao', 'pio'))

    def test_unicast_sllao_last(self):
        self.exercise(True, True, options=('pio', 'sllao'), unicast=True)

    def test_multicast_sllao_and_mtu(self):
        self.exercise(True, True, options=('sllao', 'mtu', 'pio'))

    def test_unicast_sllao_and_mtu(self):
        self.exercise(True, True, options=('mtu', 'pio', 'sllao'), unicast=True)

    def test_secondary_addresses_keep_primary_iid(self):
        self.exercise(True, True, extra=('fe80::af', 'fe80::b0', 'fe80::b1', 'fe80::b2'))

    def test_replaced_primary_changes_inherited_iid(self):
        self.exercise(True, True, extra=('fe80::af',), replace_primary=True)

    def test_invalid_hop_limit_ignored(self):
        self.exercise(True, False)

    def test_onlink_creates_unwanted_prefix_route(self):
        self.exercise(True, True, True)


if __name__ == '__main__':
    if '--inside' not in sys.argv:
        before = str(os.stat('/proc/self/ns/net').st_ino)
        with Path(__file__).open('rb') as source:
            result = subprocess.run(['bwrap', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
                '--symlink', 'usr/lib', '/lib64', '--symlink', 'usr/bin', '/bin', '--proc', '/proc', '--dev', '/dev',
                '--dev-bind', '/dev/net/tun', '/dev/net/tun', '--unshare-all', '--uid', '0', '--gid', '0',
                '--cap-add', 'CAP_NET_ADMIN', '--new-session', '--die-with-parent', '--tmpfs', '/run', '--clearenv',
                '--setenv', 'PATH', '/usr/bin', '--setenv', 'LC_ALL', 'C', '/usr/bin/python3', '-IB', '-',
                '--inside', before], stdin=source, timeout=20)
        raise SystemExit(result.returncode)
    require(sys.flags.isolated and sys.argv[1] == '--inside' and os.stat('/proc/self/ns/net').st_ino != int(sys.argv[2])
            and socket.if_nameindex() == [(1, 'lo')] and not Path('/sys/module').exists()
            and not Path('/dev/gsmtty1').exists() and not Path('/run/dbus').exists(), 'not an isolated TUN lab')
    unittest.main(argv=[sys.argv[0], '-v'])
