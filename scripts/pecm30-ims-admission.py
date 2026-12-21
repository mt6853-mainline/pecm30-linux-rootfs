#!/usr/bin/env python3
"""Single-owner admission for a cold PECM30 IMS registration; no service autostart."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import time
from typing import NamedTuple


METHODS = ('InspectTransport', 'Refresh', 'InspectProvisioning', 'InspectConfiguration')
PROFILES = {16384: 'volte-sms', 32768: 'volte-vonr-sms'}
MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
API = MANAGER + '.Modem.Pecm30.Ims'
STAGE = Path('/var/lib/pecm30-ims-speech-87629d55')
READER = 'e93617715c43fdef41e6b9e6a5152807fcb225283319adc47f0fe9733cb27503'
DELTA = '87629d554bef7498d5d553a9de24a28751f95cc7d3c6940596363b09ae216e92'
HELPER = STAGE / 'delta-v1/isolated/pecm30-ims-private.py'
RECOVERY_SECONDS = 8
MAX_SAMPLES = 12


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def field(record, name, kind):
    entry = record[name]
    value = entry['data']
    require(entry['type'] == kind and type(value) is {'a{sv}': dict, 'b': bool, 's': str,
            'u': int, 't': int, 'i': int}[kind], 'wrong IMS field: ' + name)
    if kind in ('u', 't'):
        require(0 <= value < 1 << (32 if kind == 'u' else 64), 'invalid counter: ' + name)
    return value


def switches(record, expected, *names):
    for name in names:
        require(field(record, name, 'b') is expected, 'unexpected IMS flag: ' + name)


def generations(status):
    control = field(status, 'configuration-control', 'a{sv}')
    result = (field(status, 'api-generation', 't'), field(status, 'generation', 't'), field(control, 'generation', 't'))
    require(all(result), 'missing MM generation')
    return result


def check_voice_network(status):
    switches(status, True, 'vops-supported')
    latest = field(status, 'vops-indication-revision', 't')
    at_query = field(status, 'vops-query-indication-revision', 't') if 'vops-query-indication-revision' in status else 0
    require(at_query <= latest, 'inconsistent VoPS query revision')
    if latest:
        indication = field(status, 'vops-last-indication', 'b')
        require(indication or latest == at_query, 'unexpected IMS flag: vops-last-indication')


def inspect_status(status, completed, idle_audio):
    require(completed in range(len(METHODS) + 1), 'invalid inspection step')
    idle_audio(field(status, 'speech-audio', 'a{sv}'), field)
    switches(status, False, 'registered', 'voice-available', 'sms-available', 'video-available', 'shutdown-requested',
             'capabilities-known', 'reject-known', 'prerequisites-pending')
    switches(status, True, 'sms-submit-quiet')
    require(field(status, 'engine', 'u') in (0, 2), 'engine already active or transitioning')
    control = field(status, 'configuration-control', 'a{sv}')
    require('failure' not in control and field(control, 'mode', 's') == 'passive', 'control not passive')
    switches(control, False, 'command-pending', 'durable-intent', 'speech-stop-pending', 'speech-start-inhibited',
             'private-interface-pending', 'private-interface-rejected', 'private-network-detached', 'private-rsra-accepted',
             'private-eif-accepted', 'private-global-confirmed', 'private-prefix-waiting', 'configuration-accepted',
             'registration-recheck-scheduled', 'registration-recheck-deferred', 'shutdown-contradicted', 'recovery-attempted')
    for name in ('requested-services', 'active-services', 'private-interface-confirmed', 'private-interface-generation',
                 'registration-rechecks', 'private-interface-mtu'):
        require(field(control, name, 'u') == 0, 'prior control state: ' + name)
    apn = field(status, 'apn-preparation', 'a{sv}')
    switches(apn, False, 'pending', 'faulted', 'durable-intent', 'lock-uncertain')
    require(field(apn, 'prepared-mask', 'u') == 0, 'APN already prepared')
    switches(field(status, 'sms-policy', 'a{sv}'), False, 'pending', 'attempted', 'command-pending')
    transport = field(status, 'transport-observation', 'a{sv}')
    switches(transport, False, 'pending')
    switches(transport, completed >= 1, 'known')
    if completed >= 1:
        require(field(transport, 'feature-version', 'u') == 3, 'transport version mismatch')
    if completed >= 2:
        switches(status, True, 'prerequisites-known', 'registration-known')
        check_voice_network(status)
    if field(status, 'prerequisites-known', 'b'):
        switches(status, True, 'registration-known')
        require(field(status, 'feature-version', 'u') == 3 and field(status, 'multi-ims-count', 'u') == 2 and
                field(status, 'reporting-mode', 'i') == 0, 'unexpected modem baseline')
    provisioning = field(status, 'provisioning', 'a{sv}')
    switches(provisioning, False, 'pending', 'command-pending')
    switches(provisioning, completed >= 3, 'attempted', 'accepted', 'sms-over-ip-known')
    if completed >= 3:
        switches(provisioning, True, 'sms-over-ip')
    configuration = field(status, 'configuration-observation', 'a{sv}')
    switches(configuration, False, 'pending')
    switches(configuration, completed >= 4, 'attempted', 'known')
    if completed >= 4:
        switches(configuration, True, 'report-eimsreginfo-urc')
    return generations(status)


class Evidence(NamedTuple):
    mapping: tuple
    epoch: int
    query: int
    revision: int
    supported: bool
    voice: bool

    def follows(self, prior):
        require(self.mapping[:2] == prior.mapping[:2] and (not prior.mapping[2] or self.mapping[2]),
                'IMS interface changed')
        require(self.epoch == prior.epoch and self.query == prior.query, 'bearer or VoPS query changed')
        require(self.revision > prior.revision or (self.revision == prior.revision and self.supported == prior.supported),
                'inconsistent VoPS revision')


def registration_evidence(status, expected):
    require(generations(status) == expected, 'MM instance replaced during registration')
    switches(status, True, 'registration-known', 'registered', 'capabilities-known', 'sms-available')
    switches(status, True, 'prerequisites-known', 'sms-submit-quiet')
    switches(status, False, 'shutdown-requested', 'prerequisites-pending')
    voice = field(status, 'voice-available', 'b')
    if voice:
        check_voice_network(status)
    revision = field(status, 'vops-indication-revision', 't')
    query = field(status, 'vops-query-indication-revision', 't')
    supported = field(status, 'vops-supported', 'b')
    if not voice:
        require(revision > query and field(status, 'vops-last-indication', 'b') == supported,
                'unproven voice withdrawal')
    provisioning = field(status, 'provisioning', 'a{sv}')
    switches(provisioning, True, 'attempted', 'accepted', 'sms-over-ip-known', 'sms-over-ip')
    switches(provisioning, False, 'pending', 'command-pending')
    control = field(status, 'configuration-control', 'a{sv}')
    require(field(control, 'mode', 's') == 'registered' and 'failure' not in control and
            field(status, 'capabilities', 'u') & 5 == 5 and field(control, 'requested-services', 'u') == 5 and
            field(control, 'active-services', 'u') == (5 if voice else 4), 'registration or services missing')
    switches(control, True, 'configuration-accepted', 'private-rsra-accepted', 'private-eif-accepted', 'durable-intent')
    switches(control, False, 'speech-stop-pending', 'speech-start-inhibited', 'private-network-detached',
             'private-interface-rejected', 'shutdown-contradicted', 'command-pending', 'private-interface-pending',
             'registration-recheck-scheduled', 'registration-recheck-deferred')
    bearer = field(status, 'bearer-control', 'a{sv}')
    epoch = field(bearer, 'epoch', 't')
    require(epoch and field(bearer, 'mode', 'u') == 2 and field(bearer, 'queued', 'u') == 0 and
            'failure' not in bearer, 'bearer not ready')
    switches(bearer, True, 'subscription-attempted', 'durable-intent')
    switches(bearer, False, 'write-pending', 'notification-mode-uncertain', 'recovered-intent', 'recovery-suspended')
    interface = field(control, 'private-interface-confirmed', 'u')
    generation = field(control, 'private-interface-generation', 'u')
    require(interface in (100, 900) and generation, 'no confirmed IMS interface')
    mapping = interface, generation, field(control, 'private-global-confirmed', 'b')
    return Evidence(mapping, epoch, query, revision, supported, voice)


def registered_status(status, expected):
    switches(status, True, 'voice-available')
    return registration_evidence(status, expected).mapping


class Bus:
    def __init__(self, unique):
        require(re.fullmatch(r':\d+\.\d+', unique), 'unique MM name required')
        self.unique = unique

    def call(self, name, profile=None, *, deadline=None):
        require((name == 'Start' and profile in PROFILES.values()) or
                (name in (*METHODS, 'GetStatus') and profile is None), 'invalid operation')
        limit = 150 if name == 'Start' else 35
        timeout = limit + 5
        if deadline is not None:
            require(name == 'GetStatus', 'only status reads can use a recovery deadline')
            timeout = min(timeout, deadline - time.monotonic())
            require(timeout > 0, 'voice recovery timed out')
            limit = max(1, int(timeout))
        command = ['busctl', '--system', '--auto-start=no', '--json=short', f'--timeout={limit}s',
                   'call', self.unique, MODEM, API, name]
        if profile:
            command.extend(('s', profile))
        result = subprocess.run(command, timeout=timeout, capture_output=True, check=True)
        reply = json.loads(result.stdout)
        require(reply['type'] == 'a{sv}' and len(reply['data']) == 1 and type(reply['data'][0]) is dict,
                'bad MM reply')
        return reply['data'][0]


class Admission:
    def __init__(self, bus, access, expected, idle_audio, guard, record):
        require(access in PROFILES, 'ambiguous radio access')
        self.bus = bus
        self.profile = PROFILES[access]
        self.expected = expected
        self.idle_audio = idle_audio
        self.guard = guard
        self.record = record
        self.state = 'new'

    def verify(self, status, completed):
        require(inspect_status(status, completed, self.idle_audio) == self.expected, 'MM generation changed')

    def sample(self, completed, listener=None):
        self.guard(listener)
        status = self.bus.call('GetStatus')
        self.verify(status, completed)
        self.guard(listener)
        return status

    def fresh_radio(self, prior, completed):
        self.guard(None)
        status = self.bus.call('Refresh')
        self.verify(status, completed)
        expected = field(prior, 'revision', 't') + 2
        current = self.sample(completed)
        for sample in (status, current):
            switches(sample, True, 'prerequisites-known', 'registration-known')
            require(field(sample, 'revision', 't') == expected, 'missing fresh radio query or competing report')
        return current

    def refresh_only(self):
        require(self.state == 'new', 'radio inspection already attempted')
        self.state = 'radio-only'
        current = self.fresh_radio(self.sample(0), 0)
        keys = {'revision': 't', 'feature-version': 'u', 'multi-ims-count': 'u', 'reporting-mode': 'i',
                'vops-supported': 'b', 'vops-indication-revision': 't', 'vops-query-indication-revision': 't',
                'registration-known': 'b', 'registered': 'b', 'engine': 'u'}
        return dict({key: field(current, key, kind) for key, kind in keys.items()},
                    profile=self.profile, registration_attempted=False)

    def inspect(self):
        require(self.state == 'new', 'inspection not repeatable')
        self.state = 'inspecting'
        current = self.sample(0)
        for completed, method in enumerate(METHODS, 1):
            self.record(method)
            if method == 'Refresh':
                current = self.fresh_radio(current, completed)
                continue
            self.guard(None)
            self.verify(self.bus.call(method), completed)
            current = self.sample(completed)
        self.record('ready')
        self.state = 'ready'
        return self.profile

    def confirm_registration(self, listener, status, before):
        previous = None
        deadline = None
        for number in range(MAX_SAMPLES):
            sample = registration_evidence(status, self.expected)
            if previous is not None:
                sample.follows(previous)
            if not sample.voice:
                require(sample.revision > before and (not sample.supported or (previous and not previous.voice)),
                        'unproven voice withdrawal')
                if deadline is None:
                    deadline = time.monotonic() + RECOVERY_SECONDS
            self.idle_audio(field(status, 'speech-audio', 'a{sv}'), field)
            self.guard(listener, active=sample.mapping)
            require(deadline is None or time.monotonic() < deadline, 'voice recovery timed out')
            if sample.voice and previous and previous.voice:
                require(sample.revision == previous.revision, 'VoPS changed during confirmation')
                return sample.mapping
            require(number + 1 < MAX_SAMPLES, 'voice recovery sample limit reached')
            previous = sample
            if not sample.voice:
                time.sleep(min(0.35, max(0, deadline - time.monotonic())))
            status = self.bus.call('GetStatus', deadline=deadline)

    def register(self, start_helper):
        require(self.state == 'ready', 'registration not admitted')
        self.state = 'attempted'
        self.sample(len(METHODS))
        self.record('helper')
        listener = start_helper()
        require(listener is not None, 'missing helper')
        ready = self.sample(len(METHODS), listener)
        before = field(ready, 'vops-indication-revision', 't')
        self.record('start')
        self.guard(listener)
        current = self.confirm_registration(listener, self.bus.call('Start', self.profile), before)
        self.record('registered')
        self.state = 'registered'
        return dict(profile=self.profile, registered=True, prefix_confirmed=current[2], business_verified=False)


def private(path, kind, mode):
    info = path.lstat()
    require(not info.st_uid and info.st_mode == kind | mode and (kind == stat.S_IFDIR or info.st_nlink == 1),
            'unexpected proof metadata')
    return info.st_dev, info.st_ino


def sync_directory(path):
    descriptor = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Attempt:
    sequence = (*METHODS, 'ready', 'helper', 'start', 'registered')

    def __init__(self, parent, boot, context):
        self.path = parent / ('pecm30-ims-admission-' + boot)
        self.path.mkdir(mode=0o700)
        self.owner = private(self.path, stat.S_IFDIR, 0o700)
        sync_directory(parent)
        self.context = context
        self.index = 0
        self.records = {}

    def verify(self):
        require(private(self.path, stat.S_IFDIR, 0o700) == self.owner and set(self.path.iterdir()) == set(self.records),
                'attempt history changed')
        for path, (identity, data) in self.records.items():
            require(private(path, stat.S_IFREG, 0o600) == identity and path.read_bytes() == data,
                    'attempt record changed')

    def __call__(self, phase):
        require(self.index < len(self.sequence) and phase == self.sequence[self.index] and
                private(self.path, stat.S_IFDIR, 0o700) == self.owner, 'attempt already used or replaced')
        self.verify()
        path = self.path / phase
        data = json.dumps(dict(context=self.context, phase=phase, monotonic_ns=time.monotonic_ns()), sort_keys=True).encode()
        with path.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
            self.records[path] = ((info.st_dev, info.st_ino), data)
        sync_directory(self.path)
        self.verify()
        self.index += 1


def held_descriptors(process, endpoint, journal):
    rows = [row.split(None, 7) for row in Path('/proc/1/net/unix').read_text().splitlines()]
    listeners = [row[6] for row in rows if len(row) == 8 and row[7] == str(endpoint) and
                 row[3:6] == ['00010000', '0005', '01']]
    require(len(listeners) == 1 and listeners[0].isdecimal(), 'missing unique sequenced-packet listener')
    held = []
    writers = []
    for descriptor in (process / 'fd').iterdir():
        try:
            target = os.readlink(descriptor)
            if target == 'socket:[' + listeners[0] + ']':
                held.append(descriptor.name)
            elif target == str(journal) and descriptor.samefile(journal):
                details = (process / 'fdinfo' / descriptor.name).read_text().splitlines()
                flags = [int(line.split()[1], 8) for line in details if line.startswith('flags:')]
                if len(flags) == 1 and flags[0] & os.O_ACCMODE == os.O_WRONLY:
                    writers.append(descriptor.name)
        except FileNotFoundError:
            continue
    require(len(held) == len(writers) == 1, 'helper does not hold listener and event writer')
    return listeners[0], held[0], writers[0]


def events(path):
    with path.open('rb') as stream:
        data = stream.read(524289)
    require(len(data) <= 524288 and data.endswith(b'\n'), 'incomplete or oversized helper journal')
    rows = [json.loads(line) for line in data.splitlines()]
    previous = 0
    for index, row in enumerate(rows, 1):
        require(type(row['seq']) is int and row['seq'] == index and type(row['ns']) is int and
                previous < row['ns'] <= time.monotonic_ns(), 'discontinuous helper journal')
        previous = row['ns']
    return rows


def confirmed_mapping(rows, active, namespace):
    transport, generation, global_confirmed = active
    phases = [row['phase'] for row in rows]
    require(phases[:7] == ['listening', 'accepted', 'creating', 'loading', 'starting', 'running', 'ready'] and
            rows[3]['netns'] == namespace, 'incomplete DMA startup')
    baseline = rows[6]
    index = baseline['index']
    require(type(index) is int and index > 1 and baseline['netns'] == namespace and baseline['up'] is None and
            baseline['transport'] == baseline['generation'] == 0, 'wrong initial DMA identity')
    owner = None
    current = 0
    prefix = False
    position = 7
    while position < len(rows):
        event = rows[position]
        phase = event['phase']
        up = event['up']
        require(type(up) is bool, 'bad interface state')
        if phase == 'applying':
            if up:
                require(owner is None and event['transport'] in (100, 900), 'overlapping interface')
                current += 1
                owner = event['transport']
                prefix = False
            sequence = ['applying', 'configured', 'sending', 'confirmed']
        elif phase in ('applying-ipadd', 'applying-ipdel', 'applying-mtu'):
            require(up, 'invalid update state')
            sequence = [phase, phase.replace('applying-', 'configured-')]
            sequence += ['verified-mtu'] if phase == 'applying-mtu' else ['sending', 'confirmed']
        elif phase == 'prefix-derived':
            require(up and not prefix, 'duplicate prefix')
            sequence = [phase, 'sending', 'confirmed']
            prefix = True
        else:
            require(up and phase == ('prefix-renewed' if prefix else 'prefix-absent'), 'unknown or failed interface event')
            sequence = [phase]
        end = position + len(sequence)
        require(owner is not None and phases[position:end] == sequence, 'interface confirmation incomplete')
        for row in rows[position:end]:
            require(row['up'] is up and (row['netns'], row['index'], row['generation'], row['transport']) ==
                    (namespace, index, current, owner), 'mismatched helper receipt')
        if not up:
            owner = None
        position = end
    require((owner, current, prefix) == (transport, generation, global_confirmed), 'MM and helper interface differ')
    return index


def mapping_proof(helper, session, rows, active, namespace):
    index = confirmed_mapping(rows, active, namespace)
    driver = helper['DRIVER']
    generation = active[1]
    mapping = f'netns={namespace} ifindex={index} run=1 ready=1 txq=3 generation={generation}'
    loader = 'pecm30_md_loader'
    identity = helper['provider'](driver)
    for name, expected in (('rpc_lhif_requests', str(generation)), ('rpc_lhif_netif', '0'), ('rpc_lhif_queue', '3'),
                           ('rpc_lhif_result', '0'), ('ims_stop_stage', '0'), ('ims_stop_error', '0')):
        require(session.parameter(loader, name) == expected, 'wrong loader mapping: ' + name)
    for name, expected in dict(ims_binding=mapping, ims_only='Y', ims_slaac='Y', run='Y', faulted='N', netif='0',
                               tx_bytes='0', tx_packets='0', probe='N', ims_hold='0', last_error='0').items():
        require(session.parameter(driver, name) == expected, 'unexpected private DMA mode: ' + name)
    require(session.parameter(driver, 'ims_binding') == mapping and session.parameter(loader, 'rpc_lhif_requests') ==
            str(generation) and helper['provider'](driver) == identity, 'DMA changed during inspection')
    return identity, namespace, index, session.binding, session.transaction


class ColdSession:
    def __init__(self, reader, boot, masked):
        self.reader = reader
        self.boot = boot
        self.masked = masked
        require(reader['STAGE'] == STAGE and reader['DELTA'] == DELTA, 'wrong cold exchange')
        proof = reader['check'](boot, masked)
        require(proof['original_nv_verified'] == 5 and proof['registration_attempted'] is False and
                proof['ims_registered'] is False, 'unclean cold boot')
        _, _, manifest = reader['published'](STAGE, masked)
        self.files = manifest['files']
        self.plugin = self.files['candidate/plugin']
        self.helper = reader['pinned'](HELPER, self.files['isolated/pecm30-ims-private.py'])
        (self.modules, self.manager, self.mux, unique, self.nm, self.access, self.expected,
         self.speech) = reader['snapshot'](boot, masked, self.helper, self.plugin)
        require(self.access == proof['access'] and self.access in PROFILES, 'access changed or ambiguous')
        self.bus = Bus(unique)
        self.unit = 'pecm30-ims-admission-' + boot + '.service'
        self.events = Path('/var/lib', 'pecm30-ims-private-' + boot, 'events.jsonl')
        self.argv = ['/usr/bin/python3', '-IB', str(HELPER), '--serve-speech-handoff-prefix-once',
                     boot, *map(str, self.manager), self.plugin]
        self.mapping = None

    def listener(self, active):
        helper = self.helper
        state = private(helper['STATE'], stat.S_IFDIR, 0o700)
        endpoint = private(helper['SOCKET'], stat.S_IFSOCK, 0o600)
        private(self.events.parent, stat.S_IFDIR, 0o700)
        journal = private(self.events, stat.S_IFREG, 0o600)
        fields = dict(row.split('=', 1) for row in self.reader['command']('systemctl', 'show', self.unit,
                      '-p', 'MainPID', '-p', 'NRestarts', '-p', 'ActiveState', '-p', 'Restart').splitlines())
        pid = int(fields['MainPID'])
        require(pid > 1 and fields['NRestarts'] == '0' and fields['ActiveState'] == 'active' and
                fields['Restart'] == 'no', 'helper inactive or restarted')
        process = Path('/proc', str(pid))
        require((process / 'exe').samefile(self.argv[0]) and (process / 'cmdline').read_bytes() ==
                b'\0'.join(map(os.fsencode, self.argv)) + b'\0', 'foreign helper')
        start = int((process / 'stat').read_text().rpartition(')')[2].split()[19])
        require(start > 0, 'invalid helper start')
        descriptors = held_descriptors(process, helper['SOCKET'], self.events)
        rows = events(self.events)
        require(rows[0] == dict(seq=1, ns=rows[0]['ns'], phase='listening', boot=self.boot,
                pid=self.manager[0], start=self.manager[1], plugin=self.plugin), 'wrong helper target')
        if not active:
            require(len(rows) == 1 and (process / 'ns/net').samefile('/proc/1/ns/net'), 'helper already used')
        else:
            require(len(rows) > 1 and rows[1]['phase'] == 'accepted', 'missing helper acceptance')
            accepted = rows[1]
            session = helper['NET'].SessionIdentity(accepted['binding'], accepted['transaction'], *self.manager)
            session.check_owner()
            require(session.speech_identity == self.speech and (process / 'ns/net').samefile(helper['HANDLE']) and
                    not helper['HANDLE'].samefile('/proc/1/ns/net'), 'helper not isolated or speech replaced')
            mapping = mapping_proof(helper, session, rows, active, helper['HANDLE'].stat().st_ino)
            require(self.mapping is None or self.mapping == mapping, 'private DMA or lease replaced')
            self.mapping = mapping
        require(private(self.events, stat.S_IFREG, 0o600) == journal and
                private(helper['SOCKET'], stat.S_IFSOCK, 0o600) == endpoint, 'helper files changed')
        return pid, start, state, endpoint, journal, descriptors, rows[0]['ns']

    def start_helper(self):
        self.guard(None)
        self.reader['published'](STAGE, self.masked)
        self.reader['command']('systemd-run', '--quiet', '--unit=' + self.unit, '-p', 'Type=exec', '-p', 'Restart=no',
                               '-p', 'UMask=0077', '-p', 'LimitCORE=0', '/usr/bin/env', '-i',
                               'PATH=/usr/bin:/usr/sbin', 'LC_ALL=C', *self.argv)
        deadline = time.monotonic() + 10
        while True:
            if self.events.exists():
                private(self.events, stat.S_IFREG, 0o600)
                with self.events.open('rb') as stream:
                    first = stream.readline(2049)
                require(len(first) <= 2048, 'invalid startup record')
                if first.endswith(b'\n'):
                    return self.listener(False)
            require(time.monotonic() < deadline, 'helper did not start')
            time.sleep(0.1)

    def guard(self, listener, active=False):
        reader = self.reader
        if listener is None:
            require(not active, 'missing active helper')
            reader['identity'](self.boot, self.masked)
        else:
            require(Path('/proc/sys/kernel/random/boot_id').read_text().strip() == self.boot and
                    self.listener(active) == listener, 'boot or helper changed')
        require(reader['process']('ModemManager') == self.manager and reader['process']('pecm30-gsm-mux') == self.mux and
                reader['owner'](MANAGER) == (self.bus.unique, self.manager[0]), 'manager or MUX changed')
        self.helper['check_manager'](*self.manager, self.plugin)
        self.helper['nv_read_only']()
        if not active:
            self.helper['driver_absent']()
            require(not os.path.lexists(self.helper['HANDLE']) and reader['providers']() == self.modules and
                    not any(os.path.lexists(Path('/run/pecm30-' + owner, name)) for name in ('lease', 'lease.next')
                            for owner in ('ims-notification', 'ims-control', 'apn')), 'prior DMA or control activity')
        reader['ereg'](self.boot, self.modules, self.manager)
        require(reader['check_channel'](self.helper, self.boot, self.modules, self.manager) == self.speech,
                'speech channel changed')
        require(reader['network']() == self.nm, 'network owner changed')
        for suffix, name, expected in (('', 'Bearers', []), ('.Voice', 'Calls', []), ('.Modem3gpp', 'RegistrationState', 1),
                                       ('', 'AccessTechnologies', self.access)):
            observed = json.loads(reader['command'](*reader['BUS'], 'get-property', self.bus.unique, MODEM,
                                  MANAGER + '.Modem' + suffix, name))['data']
            require(observed == expected, 'modem changed: ' + name)

    def run(self, profile):
        require(profile == PROFILES[self.access], 'requested profile does not match observed RAT')
        self.guard(None)
        record = Attempt(Path('/var/lib'), self.boot, dict(boot=self.boot, masked=self.masked, delta=DELTA,
                         manager=self.manager, owner=self.bus.unique, access=self.access, generations=self.expected,
                         profile=profile, ordinary_data=False, business_tests=False))
        admission = Admission(self.bus, self.access, self.expected, self.reader['check_idle_audio'], self.guard, record)
        admission.inspect()
        return admission.register(self.start_helper)


def load_reader():
    path = STAGE / 'pecm30-ims-speech-check.py'
    for component in (path, *path.parents):
        info = component.lstat()
        require(not info.st_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode), 'unsafe reader path')
    require(stat.S_ISREG(path.lstat().st_mode) and path.lstat().st_nlink == 1 and
            hashlib.sha256(path.read_bytes()).hexdigest() == READER, 'wrong cold reader')
    return runpy.run_path(str(path))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--installed-from', required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--register-once', choices=tuple(PROFILES.values()))
    action.add_argument('--refresh-only', action='store_true')
    options = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'isolated root required')
    window = ColdSession(load_reader(), options.boot, options.installed_from)
    if options.refresh_only:
        admission = Admission(window.bus, window.access, window.expected, window.reader['check_idle_audio'],
                              window.guard, None)
        print(json.dumps(admission.refresh_only(), sort_keys=True))
    elif options.register_once:
        print(json.dumps(window.run(options.register_once), sort_keys=True))
    else:
        window.guard(None)
        print(json.dumps(dict(profile=PROFILES[window.access], registration_attempted=False), sort_keys=True))
