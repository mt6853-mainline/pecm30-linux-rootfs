#!/usr/bin/env python3
"""Observe an independently operated IMS window, starting from a verified idle boot."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import signal
import stat
import sys
import time


CLIENTS = {
    'fastcall': ('pecm30-ims-client-0c9461a81e87', '0c9461a81e87e8c07f813fe2353bdff9efbfc65a2dd3592362427e0430001347'),
    'settle': ('pecm30-ims-speech-a7585fc8', 'c98daa0037979ac4a25a3c7a032a2fd1ae5423a4b788fdd0b090ecb5a20ef7cf'),
}
MODES = ('passive', 'preparing', 'waiting-registration', 'registered', 'stopping', 'stopped', 'faulted')
PHASES = ('listening', 'accepted', 'creating', 'loading', 'starting', 'running', 'ready', 'prefix-absent',
          'prefix-derived', 'prefix-renewed', 'confirmed', 'sending', 'held', 'uncertain', 'released')


def require(condition):
    if not condition:
        raise ValueError('unverified observation')


def phase(row):
    if row['detached']:
        return 'network-detached'
    if row['interface_rejected']:
        return 'interface-rejected'
    if row['failure'] or row['mode'] == 'faulted':
        return 'control-fault'
    if row['mode'] in ('passive', 'stopping', 'stopped'):
        return row['mode']
    if row['registered'] and row['known']:
        return 'registration-reported'
    if not row['configured']:
        return 'preparing'
    if not row['interface']:
        return 'interface-pending' if row['pending'] else 'no-confirmed-interface'
    if row['prefix']:
        return 'prefix-confirmed-no-registration'
    return 'waiting-prefix' if row['waiting'] else 'interface-without-confirmed-prefix'


def snapshot(client, status, expected):
    require(client['generations'](status) == expected)
    field = client['field']
    control = field(status, 'configuration-control', 'a{sv}')
    bearer = field(status, 'bearer-control', 'a{sv}')
    mode = field(control, 'mode', 's')
    require(mode in MODES)
    result = dict(mode=mode, failure='failure' in control or 'failure' in bearer,
                  revision=field(status, 'revision', 't'), known=field(status, 'registration-known', 'b'),
                  registered=field(status, 'registered', 'b'), capabilities=field(status, 'capabilities', 'u'),
                  engine=field(status, 'engine', 'u'), epoch=field(bearer, 'epoch', 't'),
                  queued=field(bearer, 'queued', 'u'), acknowledged=field(bearer, 'acknowledged', 'u'),
                  bearer_mode=field(bearer, 'mode', 'u'), writing=field(bearer, 'write-pending', 'b'),
                  rsra=field(control, 'private-rsra-accepted', 'b'), eif=field(control, 'private-eif-accepted', 'b'),
                  configured=field(control, 'configuration-accepted', 'b'),
                  pending=field(control, 'private-interface-pending', 'b'),
                  interface=field(control, 'private-interface-confirmed', 'u'),
                  mapping=field(control, 'private-interface-generation', 'u'),
                  interface_rejected=field(control, 'private-interface-rejected', 'b'),
                  detached=field(control, 'private-network-detached', 'b'),
                  prefix=field(control, 'private-global-confirmed', 'b'),
                  waiting=field(control, 'private-prefix-waiting', 'b'),
                  rechecks=field(control, 'registration-rechecks', 'u'),
                  scheduled=field(control, 'registration-recheck-scheduled', 'b'),
                  deferred=field(control, 'registration-recheck-deferred', 'b'),
                  services=field(control, 'active-services', 'u'))
    if field(status, 'reject-known', 'b'):
        result['reject'] = field(status, 'reject-cause', 'u')
    if 'vops-supported' in status:
        result['vops'] = field(status, 'vops-supported', 'b')
    reports = field(status, 'registration-reports', 'a{sv}')
    result['reports'] = field(reports, 'revision', 't')
    report = field(reports, 'EIREG', 'a{sv}')
    if field(report, 'observed', 'b'):
        for key in ('registration-state', 'deregistration-cause', 'rat'):
            if key in report:
                value = field(report, key, 'i')
                require(-(1 << 31) <= value < 1 << 31)
                result[key] = value
    result['phase'] = phase(result)
    return result


def counters(module, names):
    values = {}
    for name in names:
        text = Path('/sys/module', module, 'parameters', name).read_text().strip()
        require(re.fullmatch(r'-?[0-9]{1,20}', text))
        values[name] = int(text)
    return values


def check_owner(window):
    reader = window.reader
    require(Path('/proc/sys/kernel/random/boot_id').read_text().strip() == window.boot)
    require(reader['owner'](reader['MANAGER']) == (window.bus.unique, window.manager[0]))
    for process in (window.manager, window.mux):
        fields = Path('/proc', str(process[0]), 'stat').read_text().rpartition(')')[2].split()
        require(fields[0] not in ('Z', 'X') and int(fields[19]) == process[1])
    loader = 'pecm30_md_loader'
    require(window.helper['provider'](loader) == window.modules[loader])
    window.helper['check_manager'](*window.manager, window.plugin)
    window.helper['nv_read_only']()


def journal(client, path):
    if not os.path.lexists(path):
        return None
    client['private'](path.parent, stat.S_IFDIR, 0o700)
    client['private'](path, stat.S_IFREG, 0o600)
    rows = client['events'](path)
    latest = rows[-1]['phase']
    return dict(count=len(rows), last=latest if latest in PHASES else 'other',
                prefix_events=sum(row['phase'] == 'prefix-derived' for row in rows))


def observe(client, window, seconds):
    require(type(seconds) is int and 0 <= seconds <= 180)
    deadline = time.monotonic() + seconds
    previous = None
    provider = None
    while True:
        check_owner(window)
        status = window.bus.call('GetStatus', deadline=min(time.monotonic() + 3, deadline + 3))
        record = snapshot(client, status, window.expected)
        record['loader'] = counters('pecm30_md_loader', ('rpc_lhif_requests', 'rpc_lhif_result', 'md_exceptions'))
        driver = window.helper['DRIVER']
        if os.path.lexists(Path('/sys/module', driver)):
            identity = window.helper['provider'](driver)
            require(provider in (None, identity))
            provider = identity
            record['dma'] = counters(driver, ('rx_packets', 'rx_bytes', 'rx_dropped', 'tx_packets', 'tx_bytes', 'last_error'))
            require(window.helper['provider'](driver) == provider)
        record['journal'] = journal(client, window.events)
        check_owner(window)
        if previous:
            require(record['epoch'] >= previous['epoch'] and record['revision'] >= previous['revision'])
        if record != previous:
            yield dict(record, monotonic_ns=time.monotonic_ns())
        previous = record
        if time.monotonic() >= deadline:
            return
        time.sleep(min(1, max(0, deadline - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--installed-from', required=True)
    parser.add_argument('--release', required=True, choices=CLIENTS)
    parser.add_argument('--seconds', type=int, default=0)
    options = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'} and 0 <= options.seconds <= 180)
    signal.alarm(options.seconds + 45)
    directory, expected = CLIENTS[options.release]
    entry = Path('/var/lib', directory, 'pecm30-ims-admission.py')
    for component in (entry, *entry.parents):
        info = component.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode))
    require(stat.S_ISREG(entry.lstat().st_mode) and entry.lstat().st_nlink == 1 and
            hashlib.sha256(entry.read_bytes()).hexdigest() == expected)
    client = runpy.run_path(str(entry))
    window = client['ColdSession'](client['load_reader'](), options.boot, options.installed_from)
    window.guard(None)
    for row in observe(client, window, options.seconds):
        print(json.dumps(row, sort_keys=True), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit('IMS observation unavailable; no action taken')
