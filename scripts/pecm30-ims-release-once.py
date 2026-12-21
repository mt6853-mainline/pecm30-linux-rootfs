#!/usr/bin/env python3
"""Stop only a confirmed sync IMS session; leave MM, MUX and radio running."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import time


BASE = Path('/var/lib/pecm30-ims-activate-a7585fc8')
LAUNCHER = '7fc531b5da7e07cf1e9c98bca9be1ab880599fe4198a5eff9cbddc22e7c7ba51'
ORDER = 'f141a3c62c38e21c7980e8b00f05a2322dc0fee7dff250fc12f28f3e9629630c'

proof = runpy.run_path(str(Path(__file__).with_name('pecm30-ims-standby.py')))
require, standby, verify_pair = (proof[key] for key in ('require', 'standby', 'verify_pair'))


def deployment():
    path = BASE / 'pecm30-ims-activate.py'
    require(hashlib.sha256(path.read_bytes()).hexdigest() == LAUNCHER, 'wrong activation release')
    activation = runpy.run_path(str(path))
    pinned = activation['pinned']
    pinned(path, LAUNCHER)
    pinned(Path('/etc/systemd/system/pecm30-ims-admission-.service.d/40-order.conf'), ORDER)
    activation['verify_files'](activation['STAGE'], pinned(BASE / 'stage.sha256', activation['STAGE_LIST']))
    activation['verify_files'](activation['PEER'], pinned(BASE / 'peer.sha256', activation['PEER_LIST']), peer=True)
    check = BASE / 'pecm30-ims-registered-check.py'
    pinned(check, activation['CHECK'])
    monitor = runpy.run_path(str(check))
    pinned(monitor['ENTRY'], monitor['CLIENT_SHA'])
    return activation, monitor, runpy.run_path(str(monitor['ENTRY']))


def save(path, record):
    with path.open('x') as stream:
        stream.write(json.dumps(record, sort_keys=True) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def prop(reader, owner, suffix, key):
    return json.loads(reader['command'](*reader['BUS'], 'get-property', owner, reader['MODEM'],
                                        reader['MANAGER'] + '.Modem' + suffix, key))['data']


def idle(reader, owner, manager, mux, modes):
    require(reader['process']('ModemManager') == manager and reader['process']('pecm30-gsm-mux') == mux and
            reader['owner'](reader['MANAGER']) == (owner, manager[0]), 'incorrect service owner')
    reader['network']()
    require(prop(reader, owner, '', 'CurrentModes') == modes and
            prop(reader, owner, '', 'SupportedModes') == [[30, 0], [8, 0]], 'unexpected radio mode')
    require(prop(reader, owner, '', 'Bearers') == [] and prop(reader, owner, '.Voice', 'Calls') == [],
            'user activity')
    require(not reader['command']('systemctl', 'list-jobs', '--no-legend', '--no-pager'), 'service jobs pending')


def stop_call(client, unique):
    result = subprocess.run(['busctl', '--system', '--auto-start=no', '--json=short', '--timeout=45s', 'call',
                             unique, client['MODEM'], client['API'], 'Stop'], capture_output=True, timeout=50,
                            check=True)
    response = json.loads(result.stdout)
    require(response['type'] == 'a{sv}' and len(response['data']) == 1, 'unexpected Stop reply')
    return response['data'][0]


def released(client, session, before, modes):
    reader = session.reader
    idle(reader, session.bus.unique, session.manager, session.mux, modes)
    session.helper['check_manager'](*session.manager, session.plugin)
    session.helper['driver_absent']()
    session.helper['nv_read_only']()
    reader['ereg'](session.boot, session.modules, session.manager)
    require(reader['check_channel'](session.helper, session.boot, session.modules, session.manager) == session.speech,
            'changed speech channel')
    require(not os.path.lexists(session.helper['HANDLE']) and not list(Path('/sys/class/net').glob('ccmni*')) and
            not any(os.path.lexists(Path('/run/pecm30-' + group, name)) for group in
                    ('ims-control', 'ims-notification', 'apn') for name in ('lease', 'lease.next')), 'still owned')
    client['private'](session.events, stat.S_IFREG, 0o600)
    events = client['events'](session.events)
    require([row['phase'] for row in events[-4:]] == ['stopping', 'stopped', 'unloading', 'released'] and
            not any(row['phase'] in ('uncertain', 'held') for row in events), 'helper release unproved')
    maint = session.maintenance
    policy = maint.NvPolicy(session.reference)
    require(len(policy.baseline) == 5 and maint.readonly_nv(session.reference['nv_original'], hashes=True) ==
            policy.baseline, 'NV mismatch after Stop')
    revision = verify_pair(client, session.expected, before, session.bus.call('GetStatus'))
    return dict(boot=session.boot, revision=revision, released=True, md_active=True, speech='claimed-idle',
                nv_matches=5, manager=session.manager, mux=session.mux, modes=modes)


def operate(client, session, directory, modes, execute):
    status = session.check()
    require(not os.path.lexists(directory), 'release already attempted')
    idle(session.reader, session.bus.unique, session.manager, session.mux, modes)
    command = session.reader['command']
    for prop_name, dependency in [('Before', 'ModemManager.service'), ('After', 'pecm30-gsm-mux.service')]:
        require(dependency in command('systemctl', 'show', session.unit, '-p', prop_name, '--value').split(),
                'incorrect helper ordering')
    record = dict(boot=session.boot, manager=session.manager, mux=session.mux, owner=session.bus.unique,
                  expected=session.expected, modes=modes, access=session.access, mapping=status['mapping'])
    if not execute:
        return dict(record, release_attempted=False, nv_matches=status['nv_original_readonly_matches'])
    directory.mkdir(mode=0o700)
    client['sync_directory'](directory.parent)
    save(directory / 'before.json', record)
    require(session.sample()[1]['mapping'] == status['mapping'], 'interface changed')
    save(directory / 'attempt.json', dict(boot=session.boot, when=time.monotonic_ns()))
    reply = stop_call(client, session.bus.unique)
    revision = standby(client, reply, session.expected)
    save(directory / 'stop.json', dict(boot=session.boot, revision=revision))
    result = released(client, session, reply, modes)
    save(directory / 'released.json', result)
    return result


def release_main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--access', choices=('nr', 'lte'), required=True)
    parser.add_argument('--stop-once', action='store_true')
    options = parser.parse_args()
    os.umask(0o077)
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    activation, monitor, client = deployment()
    boot = monitor['BOOT'].read_text().strip()
    require(boot == options.boot and boot != activation['MASKED'], 'wrong boot')
    session = monitor['Registered'](client, boot, activation['MASKED'])
    access, modes = {'nr': (32768, [30, 0]), 'lte': (16384, [8, 0])}[options.access]
    require(session.access == access, 'wrong RAT')
    path = Path('/var/lib', 'pecm30-ims-release-' + boot)
    print(json.dumps(operate(client, session, path, modes, options.stop_once), sort_keys=True))


if __name__ == '__main__':
    release_main()
