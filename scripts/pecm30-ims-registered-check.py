#!/usr/bin/env python3
"""Read-only receipt and live-session check for the a7585fc8 sync client."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import sys
import time


ENTRY = Path('/var/lib/pecm30-ims-ra-a7585fc8-a04797e3-sync/pecm30-ims-admission.py')
CLIENT_SHA = '6b0aa09b85641019f263430348718d625f4941610eb7e84c685e4c84d15cb2bd'
BOOT = Path('/proc/sys/kernel/random/boot_id')
ACCESS = {16384: (0, 'lte'), 32768: (5, 'nr')}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def receipt(client, directory, expected):
    sequence = client['Attempt'].sequence
    client['private'](directory, stat.S_IFDIR, 0o700)
    require({path.name for path in directory.iterdir()} == set(sequence), 'incomplete attempt')
    times = {}
    previous = 0
    for phase in sequence:
        path = directory / phase
        client['private'](path, stat.S_IFREG, 0o600)
        row = json.loads(path.read_bytes())
        stamp = row['monotonic_ns']
        require(type(stamp) is int and previous < stamp <= time.monotonic_ns(), 'invalid receipt order')
        require(row['phase'] == phase and json.dumps(row['context'], sort_keys=True) ==
                json.dumps(expected, sort_keys=True), 'different registration context')
        times[phase] = previous = stamp
    return times


def parameter(module, name):
    return int(Path('/sys/module', module, 'parameters', name).read_text())


def reported_access(report, access, field):
    require(access in ACCESS, 'ambiguous MM access')
    rat, hint = ACCESS[access]
    require(field(report, 'observed', 'b') and field(report, 'field-count', 'u') == 8 and
            field(report, 'registration-state', 'i') == 1 and field(report, 'registration-type', 'i') == 0 and
            field(report, 'deregistration-cause', 'i') == 0 and field(report, 'extension-1', 'i') == 2 and
            field(report, 'rat', 'i') == rat and field(report, 'reported-access-hint', 's') == hint,
            'EIREG registration and MM access do not agree')
    return hint


class Registered:
    def __init__(self, client, boot, masked):
        self.client = client
        self.boot = boot
        self.masked = masked
        self.reader = reader = client['load_reader']()
        require(reader['STAGE'] == client['STAGE'] and reader['DELTA'] == client['DELTA'], 'wrong stage')
        serials = [item.partition('=')[2] for item in Path('/proc/cmdline').read_text().split()
                   if item.startswith(('oplusboot.serialno=', 'androidboot.serialno='))]
        require(serials == [reader['SERIAL']] and reader['digest'](Path('/sys/kernel/notes')) == reader['NOTES'],
                'incorrect target or kernel')
        api, reference, manifest = reader['published'](reader['STAGE'], masked)
        self.maintenance = api['MAINT']
        self.reference = reference
        self.plugin = manifest['files']['candidate/plugin']
        self.helper, self.peer = client['load_peer'](reader, manifest['files'])
        self.manager = reader['process']('ModemManager')
        self.mux = reader['process']('pecm30-gsm-mux')
        owner, pid = reader['owner'](reader['MANAGER'])
        require(pid == self.manager[0], 'unexpected MM owner')
        self.bus = client['Bus'](owner)
        self.nm = reader['network']()
        self.modules = {}
        for name, digest in reader['BUILDS'].items():
            base = Path('/sys/module', name)
            require((base / 'initstate').read_text().strip() == 'live' and
                    reader['digest'](base / 'notes/.note.gnu.build-id') == digest, 'provider mismatch')
            self.modules[name] = base.stat().st_ino
        self.speech = reader['check_channel'](self.helper, boot, self.modules, self.manager)
        self.unit = 'pecm30-ims-admission-' + boot + '.service'
        self.events = Path('/var/lib', 'pecm30-ims-private-' + boot, 'events.jsonl')
        self.argv = ['/usr/bin/python3', '-IB', str(client['HELPER']), '--serve-speech-handoff-prefix-once',
                     boot, *map(str, self.manager), self.plugin]
        self.mapping = None
        self.expected = client['generations'](self.bus.call('GetStatus'))
        self.access = json.loads(reader['command'](*reader['BUS'], 'get-property', owner, reader['MODEM'],
                                 reader['MANAGER'] + '.Modem', 'AccessTechnologies'))['data']
        require(type(self.access) is int and self.access in ACCESS, 'expected LTE or NR alone')
        self.directory = Path('/var/lib', 'pecm30-ims-admission-' + boot)
        self.context = dict(boot=boot, masked=masked, delta=client['DELTA'], peer=client['PAYLOAD'], client=CLIENT_SHA,
                            manager=self.manager, owner=owner, access=self.access, generations=self.expected,
                            profile=client['PROFILES'][self.access], ordinary_data=False, business_tests=False)
        self.times = receipt(client, self.directory, self.context)

    def listener(self, active):
        return self.client['ColdSession'].listener(self, active)

    def sample(self, listener=None):
        client = self.client
        status = self.bus.call('GetStatus')
        active = client['registered_status'](status, self.expected)
        require(active[2], 'missing global prefix')
        if listener is None:
            listener = self.listener(active)
        client['ColdSession'].guard(self, listener, active)
        field = client['field']
        self.reader['check_idle_audio'](field(status, 'speech-audio', 'a{sv}'), field)
        loader = 'pecm30_md_loader'
        for name in ('md_exceptions', 'fs_write_inplace', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault'):
            require(parameter(loader, name) == 0, 'modem fault or NV writes')
        report = field(field(status, 'registration-reports', 'a{sv}'), 'EIREG', 'a{sv}')
        hint = reported_access(report, self.access, field)
        control = field(status, 'configuration-control', 'a{sv}')
        require(field(control, 'transport-verified', 'b'), 'unverified transport')
        result = dict(boot=self.boot, manager=self.manager, mux=self.mux, access=self.access, default='wlan0',
                      ordinary_bearers=0, calls=0, audio='claimed-idle', registered=True, voice=True, sms=True,
                      revision=field(status, 'revision', 't'), services=field(control, 'active-services', 'u'),
                      eireg_rat=field(report, 'rat', 'i'), reported_access=hint, mapping=active,
                      start_to_receipt_ms=(self.times['registered'] - self.times['start']) // 1000000,
                      receipt_age_s=(time.monotonic_ns() - self.times['registered']) // 1000000000,
                      business_verified=False)
        result['dma'] = {key: parameter(self.helper['DRIVER'], key) for key in
                         ('rx_packets', 'rx_bytes', 'tx_packets', 'tx_bytes', 'last_error')}
        return listener, result

    def check(self):
        listener, first = self.sample()
        policy = self.maintenance.NvPolicy(self.reference)
        verified = self.maintenance.readonly_nv(self.reference['nv_original'], hashes=True)
        require(len(verified) == 5 and verified == policy.baseline, 'NV verification failed')
        require(self.times == receipt(self.client, self.directory, self.context), 'changed receipt')
        _, last = self.sample(listener)
        require(first['mapping'] == last['mapping'] and first['revision'] <= last['revision'], 'session changed')
        return dict(last, nv_original_readonly_matches=len(verified))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--installed-from', required=True)
    options = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    require(BOOT.read_text().strip() == options.boot and options.boot != options.installed_from, 'wrong boot')
    for path in (ENTRY, *ENTRY.parents):
        info = path.lstat()
        require(not info.st_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode), 'unsafe client')
    require(ENTRY.is_file() and hashlib.sha256(ENTRY.read_bytes()).hexdigest() == CLIENT_SHA, 'wrong client')
    session = Registered(runpy.run_path(str(ENTRY)), options.boot, options.installed_from)
    print(json.dumps(session.check(), sort_keys=True))


if __name__ == '__main__':
    main()
