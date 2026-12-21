#!/usr/bin/env python3
"""IMS-only NetAgent interface transaction. No device discovery, TTY or data activation."""

from dataclasses import dataclass, replace
import errno
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid


SPEC = importlib.util.spec_from_file_location('pecm30_netagent', Path(__file__).with_name('pecm30-netagent-codec.py'))
CODEC = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CODEC
SPEC.loader.exec_module(CODEC)
INFINITE_LIFETIME = 0xffffffff


class InterfaceError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise InterfaceError(message)


@dataclass(frozen=True)
class Receipt:
    binding: str
    namespace: int
    ifindex: int
    transport: int
    generation: int
    gate_closed: bool
    ordinary_idle: bool


@dataclass(frozen=True)
class Confirmation:
    owner: Receipt
    up: bool
    operation: str = ''
    operand: str = ''
    revision: int = 0

    def token(self):
        action = f'{self.operation} {self.revision} {self.operand}' if self.operation else ('UP' if self.up else 'DOWN')
        return f'{self.owner.generation} {self.owner.transport} {action}'

    def command(self):
        if self.operation == 'global':
            require(self.up and not self.revision and re.fullmatch(
                r'[23][0-9A-F](?::[0-9A-F]{2}){7}(?::00){7}:01', self.operand), 'not an owned global /64')
            return 45, f'AT+EIF={self.owner.transport},"ipadd",2,"{self.operand}/64",0'
        if self.operation:
            require(self.operation in ('ipadd', 'ipdel') and self.up and self.revision > 0 and
                    link_octets(self.operand) == self.operand, 'not a confirmed address operation')
            return 45, f'AT+EIF={self.owner.transport},"{self.operation}",2,"{self.operand}"'
        direction, family = ('up', 2) if self.up else ('down', 0)
        return 45, f'AT+EIF={self.owner.transport},"ifst","{direction}",{family}'


def link_octets(raw):
    require(re.fullmatch(r'[Ff][Ee]:80:(?:00:){6}(?:[0-9A-Fa-f]{2}:){7}[0-9A-Fa-f]{2}', raw) and
            int(raw.replace(':', '')[16:], 16) > 1, 'not a secondary link-local address')
    return raw.upper()


def update_event(line):
    match = re.fullmatch(r'\+EIF: *(100|900) *, *(?:(mtu) *, *([1-9][0-9]{3})|'
                         r'(ipadd|ipdel) *, *2 *, *([0-9A-Fa-f:]{47})) *', line)
    if not match:
        return None
    transport, mtu, value, operation, raw = match.groups()
    if mtu:
        require(1280 <= int(value) <= 1500, 'outside private interface MTU range')
        return int(transport), mtu, value
    return int(transport), operation, link_octets(raw)

TRANSIENT_INPUT_ERRORS = frozenset((errno.ESTALE, errno.ENOENT, errno.EINTR))

class SessionIdentity:
    """Check the same modem incarnation and paired MM leases before any driver action."""

    serial = 'PECM30TEST000001'
    modules = ('pecm30_md_resource_owner', 'pecm30_md_loader')

    def __init__(self, binding, transaction, manager_pid, manager_start):
        require(str(uuid.UUID(transaction)) == transaction and manager_pid > 1 and manager_start > 0,
                'invalid transaction or process identity')
        self.binding = binding
        self.transaction = transaction
        self.manager_pid = manager_pid
        self.manager_start = manager_start
        self.providers = self.provider_identity()

    @staticmethod
    def read(path):
        # A provider parameter can be re-published while the modem re-establishes the private
        # PDN (RA change on RAT switch), which surfaces as ESTALE on the already-open attribute.
        # Retry transient attribute churn for a short bound instead of failing the session.
        deadline = time.monotonic() + 2.0
        while True:
            try:
                metadata = path.lstat()
                require(stat.S_ISREG(metadata.st_mode) and not metadata.st_uid and not metadata.st_mode & 0o022,
                        'untrusted ownership input')
                with path.open('r', encoding='ascii') as stream:
                    text = stream.read(4097)
                break
            except OSError as error:
                if error.errno not in TRANSIENT_INPUT_ERRORS or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        require(0 < len(text) <= 4096 and '\0' not in text, 'invalid ownership input')
        return text.removesuffix('\n')

    @classmethod
    def parameter(cls, module, name):
        return cls.read(Path('/sys/module', module, 'parameters', name))

    @classmethod
    def provider_identity(cls):
        origins = [Path('/sys/module', name).lstat() for name in cls.modules]
        require(all(stat.S_ISDIR(entry.st_mode) and entry.st_uid == 0 for entry in origins), 'untrusted providers')
        return tuple(entry.st_ino for entry in origins)

    def check_owner(self):
        serials = [part.split('=', 1)[1] for part in self.read(Path('/proc/cmdline')).split()
                   if part.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
        require(serials == [self.serial] and self.providers == self.provider_identity(), 'physical target or provider changed')
        boot = self.read(Path('/proc/sys/kernel/random/boot_id'))
        generation = self.parameter(self.modules[0], 'generation')
        require(re.fullmatch('[1-9][0-9]*', generation) and
                self.binding == f'{boot}:{self.serial}:{self.providers[0]}:{self.providers[1]}:{generation}',
                'physical binding mismatch')
        for field in ('md_exceptions', 'md_src_error', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault', 'fs_write_inplace'):
            require(self.parameter(self.modules[1], field) == '0', 'unhealthy modem or unprotected NV')
        require(self.parameter(self.modules[1], 'ccism_hs2_seen') == 'Y' and
                self.parameter(self.modules[1], 'speech_port') == 'N', 'expected passive HS2 loader')
        process = Path('/proc', str(self.manager_pid))
        fields = self.read(process / 'stat').rpartition(')')[2].split()
        require(len(fields) >= 20 and fields[0] not in ('Z', 'X') and fields[19] == str(self.manager_start) and
                self.read(process / 'comm') == 'ModemManager' and
                os.readlink(process / 'exe') == '/usr/bin/ModemManager' and
                os.stat(process / 'ns/net').st_ino == PrivateInterface.original_namespace(), 'MM owner changed')
        require(not any(os.path.lexists(Path('/run/pecm30-apn', name)) for name in ('lease', 'lease.next')),
                'a different APN transaction is present')
        for role, suffix, original in (('CONTROL', 'control', ('0', '1', '2')), ('NOTIFY', 'notification', ('0',))):
            base = Path('/run', 'pecm30-ims-' + suffix)
            directory = base.lstat()
            record = (base / 'lease').lstat()
            require(stat.S_ISDIR(directory.st_mode) and directory.st_uid == 0 and stat.S_IMODE(directory.st_mode) == 0o700 and
                    stat.S_IMODE(record.st_mode) == 0o600 and record.st_nlink == 1 and not os.path.lexists(base / 'lease.next'),
                    'unsafe or changing IMS ownership')
            fields = self.read(base / 'lease').split('\n')
            require(len(fields) == 8 and fields[4] in original and fields == [
                    'PECM30-IMS-' + role + '2', self.binding, str(self.manager_pid), str(self.manager_start),
                    fields[4], '1', self.transaction, '0'], 'unpaired or busy IMS lease')


class LhifAuthority(SessionIdentity):
    """Bind an IMS transaction to a new loader RPC and the private DPMAIF queue."""

    modules = SessionIdentity.modules + ('pecm30_dpmaif',)
    proof = re.compile(r'netns=([1-9][0-9]*) ifindex=([1-9][0-9]*) run=1 ready=([01]) txq=([03]) generation=(0|[1-9][0-9]*)')

    def __init__(self, binding, transaction, manager_pid, manager_start):
        super().__init__(binding, transaction, manager_pid, manager_start)
        self.transport = None
        self.generation = 0
        self.failed = False
        self.check_owner()
        namespace, index, ready, queue, generation, count = self.read_mapping()
        require((ready, queue, generation) == (0, 0, 0), 'preexisting private mapping')
        self.namespace, self.ifindex, self.baseline = namespace, index, count

    def check_owner(self):
        super().check_owner()
        for field, expected in (('ims_only', 'Y'), ('netif', '0'), ('run', 'Y'), ('faulted', 'N'),
                                ('probe', 'N'), ('tx_bytes', '0'), ('tx_packets', '0')):
            require(self.parameter(self.modules[2], field) == expected, 'private DMA or TX gate changed')

    def idle(self):
        require(not self.failed and self.transport is None, 'private mapping is not idle')
        self.check_owner()
        require(self.read_mapping() == (self.namespace, self.ifindex, int(bool(self.generation)),
                3 if self.generation else 0, self.generation, self.baseline + self.generation),
                'unaccounted mapping at shutdown')

    def read_mapping(self):
        loader, driver = self.modules[1:]
        before = self.parameter(loader, 'rpc_lhif_requests')
        snapshot = self.parameter(driver, 'ims_binding')
        match = self.proof.fullmatch(snapshot)
        require(match and re.fullmatch('0|[1-9][0-9]*', before), 'invalid private mapping proof')
        namespace, index, ready, queue, generation = map(int, match.groups())
        require(namespace == os.stat('/proc/self/ns/net').st_ino != PrivateInterface.original_namespace() and index > 1,
                'private interface namespace changed')
        if ready:
            require([self.parameter(loader, 'rpc_lhif_' + key) for key in ('netif', 'queue', 'result')] == ['0', '3', '0'],
                    'the modem did not request the IMS queue successfully')
        require(snapshot == self.parameter(driver, 'ims_binding') and before == self.parameter(loader, 'rpc_lhif_requests'),
                'queue mapping changed during inspection')
        return namespace, index, ready, queue, generation, int(before)

    def __call__(self):
        require(not self.failed and self.transport is not None, 'no live interface receipt')
        self.failed = True
        self.check_owner()
        require(self.read_mapping() == (self.namespace, self.ifindex, 1, 3, self.generation, self.baseline + self.generation),
                'expected exactly one successful queue 3 mapping per interface generation')
        self.failed = False
        return Receipt(self.binding, self.namespace, self.ifindex, self.transport, self.generation, True, True)

    def begin(self, transport):
        require(not self.failed and self.transport is None and transport in (100, 900), 'overlapping transport claim')
        self.transport = transport
        self.generation += 1
        return self()

    def release(self, owner):
        require(self() == owner, 'transport owner changed before release')
        self.transport = None


class PrivateInterface:
    """Operate only inside a caller-owned network namespace with one dedicated CCMNI."""

    settings = {'addr_gen_mode': 1, 'accept_ra': 0, 'autoconf': 0, 'accept_dad': 0,
                'router_solicitations': 0, 'forwarding': 0, 'disable_ipv6': 0}

    def __init__(self):
        self.extra = set()
        self.mtu = 1500
        self.global_address = None

    @staticmethod
    def original_namespace():
        return os.stat('/proc/1/ns/net').st_ino

    @staticmethod
    def run(*args):
        try:
            return subprocess.check_output(args, text=True, timeout=2, stderr=subprocess.DEVNULL,
                                           env={'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}).strip()
        except (OSError, subprocess.SubprocessError):
            raise InterfaceError('private network operation failed or timed out') from None

    @staticmethod
    def check_driver(link):
        require(link['link_type'] == 'none' and {'POINTOPOINT', 'NOARP'} <= set(link['flags']) and
                'linkinfo' not in link, 'not a raw point-to-point interface')

    def inspect(self, owner):
        require(os.stat('/proc/self/ns/net').st_ino == owner.namespace != self.original_namespace(),
                'must be inside a separate network namespace')
        links = json.loads(self.run('ip', '-j', '-d', 'address', 'show'))
        require(sorted(link['ifname'] for link in links) == ['ccmni0', 'lo'], 'unexpected network interfaces')
        link = next(link for link in links if link['ifname'] == 'ccmni0')
        require(link['ifindex'] == owner.ifindex and 'master' not in link and link['mtu'] >= 1280,
                'CCMNI identity, master or MTU changed')
        self.check_driver(link)
        for family in ('-4', '-6'):
            routes = json.loads(self.run('ip', '-j', family, 'route', 'show', 'table', 'all'))
            for route in routes:
                require(route.get('dev') == 'ccmni0' and family == '-6' and
                        (route.get('dst') in ('ff00::/8', 'fe80::1', 'fe80::/64') or route.get('dst') in self.extra or
                         (self.global_address and route.get('type') == 'local' and route.get('dst') == self.global_address)) and
                        route.get('protocol') == 'kernel' and 'gateway' not in route,
                        'unexpected route inside IMS namespace')
        return link

    def verify(self, owner, up):
        link = self.inspect(owner)
        require(('UP' in link['flags']) == up and ('LOWER_UP' in link['flags']) == up, 'unexpected interface flags or carrier')
        addresses = link['addr_info']
        require(link['mtu'] == self.mtu, 'unexpected private interface MTU')
        if not up:
            require(not addresses and not self.extra and not self.global_address and self.mtu == 1500,
                    'unowned or residual configuration')
            return
        if self.global_address:
            self.verify_global(owner, addresses)
            addresses = [entry for entry in addresses if entry.get('scope') != 'global']
        require(len(addresses) == 1 + len(self.extra) and {item.get('local') for item in addresses} == self.extra | {'fe80::1'},
                'unexpected private address set')
        if self.extra and self.settings.get('autoconf'):
            require(addresses[-1].get('local') == 'fe80::1', 'primary IID is no longer the oldest link-local address')
        for address in addresses:
            require(address.get('family') == 'inet6' and address.get('prefixlen') == 64 and address.get('scope') == 'link' and
                    address.get('nodad') and address.get('noprefixroute') and
                    not address.get('tentative') and not address.get('dadfailed'), 'IPv6 link-local not ready')
        for name, value in self.settings.items():
            require(Path('/proc/sys/net/ipv6/conf/ccmni0', name).read_text().strip() == str(value),
                    'IPv6 isolation settings changed')

    def verify_global(self, owner, addresses):
        raise InterfaceError('global addressing not enabled')

    def update(self, owner, operation, value, guard):
        guard()
        self.verify(owner, True)
        if operation == 'mtu':
            require(re.fullmatch('[1-9][0-9]{3}', value) and 1280 <= int(value) <= 1500, 'invalid private MTU')
            if self.mtu != int(value):
                guard()
                self.run('ip', 'link', 'set', 'dev', 'ccmni0', 'mtu', value)
                self.mtu = int(value)
        else:
            address = str(ipaddress.IPv6Address(bytes.fromhex(link_octets(value).replace(':', ''))))
            if operation == 'ipadd':
                require(address not in self.extra and len(self.extra) < 4, 'duplicate or excessive secondary address')
                guard()
                self.run('ip', '-6', 'address', 'add', address + '/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
                self.extra.add(address)
            else:
                require(operation == 'ipdel' and address in self.extra, 'unowned address withdrawal')
                guard()
                self.run('ip', '-6', 'address', 'del', address + '/64', 'dev', 'ccmni0')
                self.extra.remove(address)
        guard()
        self.verify(owner, True)

    def apply(self, owner, up, guard):
        guard()
        self.verify(owner, not up)
        if up:
            guard()
            self.run('sysctl', '-qw', *(f'net.ipv6.conf.ccmni0.{key}={value}' for key, value in self.settings.items()))
            guard()
            self.run('ip', '-6', 'address', 'add', 'fe80::1/64', 'dev', 'ccmni0', 'nodad', 'noprefixroute')
            guard()
            self.run('ip', 'link', 'set', 'dev', 'ccmni0', 'up')
        else:
            for address in sorted(self.extra):
                self.update(owner, 'ipdel', ipaddress.IPv6Address(address).packed.hex(':'), guard)
            if self.mtu != 1500:
                self.update(owner, 'mtu', '1500', guard)
            guard()
            self.run('ip', '-6', 'address', 'del', 'fe80::1/64', 'dev', 'ccmni0')
            guard()
            self.run('ip', 'link', 'set', 'dev', 'ccmni0', 'down')
            self.global_address = None
        guard()
        self.verify(owner, up)


@dataclass(frozen=True, repr=False)
class PrefixProof:
    generation: int
    network: str
    preferred: int
    valid: int
    mtu: int
    received: int

    @classmethod
    def parse(cls, raw, owner, phase, now):
        require(phase in ('ready', 'released'), 'invalid prefix state')
        match = re.fullmatch(phase + r' generation=([1-9][0-9]{0,9}) network=([23][a-f0-9]{15}) '
                             r'preferred=([1-9][0-9]{0,9}) valid=([1-9][0-9]{0,9}) mtu=(0|[1-9][0-9]{3}) '
                             r'received=([1-9][0-9]{0,19})', raw)
        require(match, 'invalid or absent private prefix receipt')
        generation, network, preferred, valid, mtu, received = match.groups()
        proof = cls(int(generation), network, int(preferred), int(valid), int(mtu), int(received))
        limit = 3 if phase == 'ready' else proof.preferred
        require(proof.generation == owner.generation and 10 <= proof.preferred <= proof.valid <= INFINITE_LIFETIME and
                (proof.valid != INFINITE_LIFETIME or proof.preferred == INFINITE_LIFETIME) and
                (not proof.mtu or 1280 <= proof.mtu <= 1500) and 0 <= now - proof.received < limit * 10**9,
                'stale or inconsistent prefix receipt')
        return proof

    @property
    def address(self):
        return str(ipaddress.IPv6Address(int(self.network, 16) << 64 | 1))


class PrefixInterface(PrivateInterface):
    settings = {**PrivateInterface.settings, 'accept_ra_defrtr': 0, 'accept_ra_pinfo': 1, 'accept_ra_mtu': 0,
                'use_tempaddr': 0, 'accept_redirects': 0, 'accept_ra': 1, 'autoconf': 1}

    @staticmethod
    def clock():
        return time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    @staticmethod
    def read_slot():
        return SessionIdentity.parameter('pecm30_dpmaif', 'ims_ra')

    @staticmethod
    def release_slot(owner):
        PrefixInterface.write_slot(f'{owner.generation}\n')

    @staticmethod
    def write_slot(request):
        value = request.encode('ascii')
        deadline = time.monotonic() + 2.0
        while True:
            try:
                with Path('/sys/module/pecm30_dpmaif/parameters/ims_ra').open('r+b', buffering=0) as stream:
                    written = stream.write(value)
                break
            except OSError as error:
                if error.errno not in TRANSIENT_INPUT_ERRORS or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        require(written == len(value), 'short private RA release')

    def renewal_stamp(self, owner):
        raw, separator, stamp = self.read_slot().partition(' renew=')
        now = self.clock()
        proof = PrefixProof.parse(raw, owner, 'released', now)
        require(proof == self.proof and proof.address == self.global_address, 'prefix changed after release')
        if not separator:
            return None
        require(proof.preferred != INFINITE_LIFETIME and re.fullmatch('[1-9][0-9]{0,19}', stamp) and
                int(stamp) >= proof.received + 3000000000 and
                0 <= now - int(stamp) < 3000000000, 'invalid renewal stamp')
        return int(stamp)

    def verify_global(self, owner, addresses):
        self.renewal_stamp(owner)
        proof = self.proof
        candidates = [entry for entry in addresses if entry.get('scope') == 'global']
        require(len(candidates) == 1, 'missing or multiple global addresses')
        address = candidates[0]
        preferred = address.get('preferred_life_time')
        valid = address.get('valid_life_time')
        if proof.preferred == INFINITE_LIFETIME:
            require(address.get('protocol') == 'kernel_ra' and preferred == valid == INFINITE_LIFETIME,
                    'infinite prefix missing kernel RA origin or exact lifetimes')
        require(address.get('family') == 'inet6' and address.get('local') == self.global_address and
                address.get('prefixlen') == 64 and address.get('dynamic') and
                not any(address.get(flag) for flag in ('tentative', 'temporary', 'deprecated', 'dadfailed')) and
                type(preferred) is int and type(valid) is int and 0 < preferred <= valid <= proof.valid and
                preferred <= proof.preferred, 'unexpected global address or lifetime')
        self.lifetimes = preferred, valid

    def renew(self, owner, guard):
        stamp = self.renewal_stamp(owner)
        if stamp is None:
            return False
        guard()
        self.verify(owner, True)
        preferred, valid = self.lifetimes
        guard()
        require(self.renewal_stamp(owner) == stamp, 'renewal changed before release')
        self.write_slot(f'renew:{owner.generation}:{stamp}\n')
        self.proof = replace(self.proof, received=stamp)
        deadline = self.clock() + 700000000
        while True:
            guard()
            self.verify(owner, True)
            if self.lifetimes[0] > preferred and self.lifetimes[1] > valid:
                return True
            require(self.clock() < deadline, 'kernel did not renew the existing address')
            time.sleep(0.025)

    def acquire(self, owner, guard):
        require(not self.global_address and len(self.extra) <= 4 and owner.gate_closed and owner.ordinary_idle and
                owner.transport in (100, 900), 'not an exclusive first address')
        guard()
        self.verify(owner, True)
        deadline = self.clock() + 1500000000
        while True:
            raw = self.read_slot()
            if raw != f'waiting generation={owner.generation}':
                break
            if self.clock() >= deadline:
                guard()
                self.verify(owner, True)
                return None
            time.sleep(0.04)
        deadline = self.clock() + 1500000000
        while True:
            proof = PrefixProof.parse(raw, owner, 'ready', self.clock())
            guard()
            self.verify(owner, True)
            latest = self.read_slot()
            if latest == raw:
                break
            # A re-advertisement during a RAT change is legitimate: adopt the fresh receipt
            # only after it has been stable for one consecutive read.
            require(self.clock() < deadline, 'RA changed before delivery')
            time.sleep(0.02)
            raw = latest
        self.release_slot(owner)
        self.proof = proof
        self.global_address = proof.address
        deadline = self.clock() + 700000000
        while True:
            guard()
            addresses = self.inspect(owner)['addr_info']
            if any(entry.get('scope') == 'global' for entry in addresses):
                break
            require(self.clock() < deadline, 'kernel did not derive a global address')
            time.sleep(0.025)
        self.verify(owner, True)
        octets = ipaddress.IPv6Address(self.global_address).packed.hex(':').upper()
        return Confirmation(owner, True, 'global', octets)


class NetAgent:
    """The caller owns the exclusive lease, receipt authority, journal and MM command queue."""

    def __init__(self, link, current, journal):
        self.link = link
        self.current = current
        self.journal = journal
        self.owner = None
        self.last_generation = 0
        self.revision = 0
        self.phase = 'idle'
        self.pending = None

    def guard(self):
        require(self.current() == self.owner, 'interface ownership changed')
        self.link.inspect(self.owner)

    def prepare(self, channel, line):
        require(channel == 44, 'wrong NetAgent indication port')
        if self.phase in ('prepared', 'sent'):
            self.phase = 'uncertain'
            self.journal('interrupted', self.owner, self.pending.up)
            raise InterfaceError('EIF crossed an outstanding confirmation')
        require(self.phase in ('idle', 'up'), 'interface operation is busy or uncertain')
        update = update_event(line)
        if update:
            transport, operation, operand = update
            require(self.phase == 'up' and self.owner.transport == transport and self.revision < 0xffffffff,
                    'update outside live IMS transport')
            self.phase = 'uncertain'
            self.guard()
            self.revision += 1
            self.journal('applying-' + operation, self.owner, True)
            self.link.update(self.owner, operation, operand, self.guard)
            self.journal('configured-' + operation, self.owner, True)
            self.pending = Confirmation(self.owner, True, operation, operand, self.revision)
            self.phase = 'prepared'
            return
        kind, transport, event = CODEC.parse_interface_event(line)
        require(transport in (100, 900) and kind in ('ifup', 'ifdown'), 'unverified interface event')
        up = kind == 'ifup'
        if up:
            require(self.phase == 'idle' and event.family == 2 and event.address6 == 'fe80::1' and
                    event.reason == '0', 'wrong IPv6 profile or duplicate activation')
            owner = self.current()
            require(isinstance(owner, Receipt) and isinstance(owner.binding, str) and owner.binding and
                    all(type(field) is int for field in (owner.transport, owner.generation, owner.ifindex, owner.namespace)) and
                    owner.namespace > 0 and owner.transport == transport and
                    owner.generation > self.last_generation and owner.ifindex > 1 and
                    owner.gate_closed is True and owner.ordinary_idle is True, 'missing IMS interface authority')
            self.owner = owner
            self.last_generation = owner.generation
        else:
            require(self.phase == 'up' and self.owner.transport == transport and event == '0',
                    'unmatched interface release')
        self.phase = 'uncertain'
        self.guard()
        self.journal('applying', self.owner, up)
        self.link.apply(self.owner, up, self.guard)
        self.journal('configured', self.owner, up)
        self.pending = Confirmation(self.owner, up)
        self.phase = 'prepared'

    def claim(self):
        require(self.phase == 'prepared' and self.pending.operation != 'mtu', 'no unique prepared confirmation')
        self.phase = 'uncertain'
        self.guard()
        self.link.verify(self.owner, self.pending.up)
        self.journal('sending', self.owner, self.pending.up)
        self.guard()
        self.link.verify(self.owner, self.pending.up)
        self.phase = 'sent'
        return self.pending.command()

    def local_mtu(self, pending):
        require(self.phase == 'prepared' and self.pending is pending and pending.operation == 'mtu',
                'not a prepared MTU change')
        self.phase = 'uncertain'
        self.guard()
        self.link.verify(self.owner, True)
        self.journal('verified-mtu', self.owner, True)
        self.pending = None
        self.phase = 'up'

    def rejected(self, channel, pending):
        require(self.phase == 'sent' and channel == 45 and pending is self.pending, 'no matching rejection')
        self.phase = 'uncertain'
        self.guard()
        self.link.verify(self.owner, pending.up)
        self.journal('rejected', self.owner, pending.up)
        self.phase = 'held'

    def reject_withdrawn(self, channel, pending):
        require(self.phase == 'sent' and channel == 45 and pending is self.pending and not pending.up,
                'no matching interface withdrawal')
        self.phase = 'uncertain'
        self.guard()
        self.link.verify(self.owner, False)
        self.journal('rejected', self.owner, False)
        self.journal('withdrawn-unconfirmed', self.owner, False)
        self.pending = None
        self.phase = 'idle'
        self.owner = None

    def complete(self, channel, pending, terminal):
        require(self.phase == 'sent', 'no in-flight confirmation')
        self.phase = 'uncertain'
        require(channel == 45 and pending is self.pending and terminal == 'OK', 'unproven confirmation')
        self.guard()
        self.link.verify(self.owner, pending.up)
        self.journal('confirmed', self.owner, pending.up)
        self.pending = None
        self.phase = 'up' if pending.up else 'idle'
        if not pending.up:
            self.owner = None


class MappedNetAgent(NetAgent):
    """Only accept the next selected IMS transport, never infer ownership from EIF alone."""

    def __init__(self, authority, journal):
        super().__init__(PrivateInterface(), authority, journal)
        self.selected = False

    def indicate(self, channel, line):
        if channel == 2:
            require(line in ('+EDRETRY: "ims"', '+EDRETRY: ""'), 'unknown selection indication')
            if self.phase in ('prepared', 'sent') and self.pending.up:
                self.phase = 'uncertain'
                self.journal('selection-changed', self.owner, True)
                raise InterfaceError('selection crossed an interface activation')
            self.selected = line == '+EDRETRY: "ims"'
            return
        require(channel == 44, 'wrong interface port')
        if self.phase == 'idle':
            kind, transport, event = CODEC.parse_interface_event(line)
            require(self.selected and kind == 'ifup' and event.family == 2 and event.address6 == 'fe80::1' and
                    event.reason == '0', 'missing fresh IMS selection or wrong interface event')
            self.selected = False
            self.current.begin(transport)
        self.prepare(channel, line)

    def complete(self, channel, pending, terminal):
        super().complete(channel, pending, terminal)
        if not pending.up:
            self.phase = 'uncertain'
            self.current.release(pending.owner)
            self.selected = False
            self.phase = 'idle'

    def reject_withdrawn(self, channel, pending):
        owner = pending.owner
        super().reject_withdrawn(channel, pending)
        self.phase = 'uncertain'
        self.current.release(owner)
        self.selected = False
        self.phase = 'idle'
