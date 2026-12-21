#!/usr/bin/env python3
"""Bounded LTE IMS registration via one clean MM owner, restoring the previous automatic mode."""

import argparse
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import time


RELEASE = runpy.run_path(str(Path(__file__).with_name('pecm30-ims-release-once.py')))
require, idle, prop, save = (RELEASE[key] for key in ('require', 'idle', 'prop', 'save'))
AUTO = [30, 0]
LTE = [8, 0]


class Window:
    def __init__(self, boot):
        self.activation, self.monitor, self.client = RELEASE['deployment']()
        require(self.monitor['BOOT'].read_text().strip() == boot and boot != self.activation['MASKED'], 'boot changed')
        self.boot = boot
        self.reader = self.client['load_reader']()
        self.cold = self.cold_session(32768)
        self.owner = self.cold.bus.unique
        self.directory = Path('/var/lib', 'pecm30-ims-lte-window-' + boot)
        self.attempt = Path('/var/lib', 'pecm30-ims-admission-' + boot)
        self.release = Path('/var/lib', 'pecm30-ims-release-' + boot)
        self.activation_proof = None
        self.context = dict(boot=boot, manager=self.cold.manager, mux=self.cold.mux, owner=self.owner,
                            expected=self.cold.expected, modes=AUTO)

    def cold_session(self, access):
        session = self.client['ColdSession'](self.reader, self.boot, self.activation['MASKED'])
        session.guard(None)
        require(session.access == access, 'wrong initial access')
        return session

    def same_owner(self, session):
        require((session.bus.unique, session.manager, session.mux, session.expected, session.modules) ==
                (self.owner, self.cold.manager, self.cold.mux, self.cold.expected, self.cold.modules), 'owner changed')

    def no_dma(self, modes):
        require(self.monitor['BOOT'].read_text().strip() == self.boot, 'wrong boot')
        idle(self.reader, self.owner, self.cold.manager, self.cold.mux, modes)
        helper = self.cold.helper
        helper['check_manager'](*self.cold.manager, self.cold.plugin)
        helper['nv_read_only']()
        helper['driver_absent']()
        require(not os.path.lexists(helper['HANDLE']) and not list(Path('/sys/class/net').glob('ccmni*')),
                'private or ordinary cellular data owner')
        for group in ('apn', 'ims-notification', 'ims-control'):
            for name in ('lease', 'lease.next'):
                require(not os.path.lexists(Path('/run/pecm30-' + group, name)), 'unreleased lease')
        self.reader['ereg'](self.boot, self.cold.modules, self.cold.manager)
        require(self.reader['check_channel'](helper, self.boot, self.cold.modules, self.cold.manager) == self.cold.speech,
                'speech changed')
        for key in ('md_exceptions', 'fs_write_inplace', 'at_tty_tx_fault', 'ims_stop_error', 'ims_stop_stage'):
            require(self.monitor['parameter']('pecm30_md_loader', key) == 0, 'modem health: ' + key)

    def require_quiet(self, released):
        status = self.cold.bus.call('GetStatus')
        if released:
            RELEASE['standby'](self.client, status, self.cold.expected)
        else:
            require(self.reader['passive'](status) == self.cold.expected, 'unexpected IMS activity')

    def mode(self):
        return prop(self.reader, self.owner, '', 'CurrentModes')

    def camped(self, modes, access):
        read = lambda suffix, name: prop(self.reader, self.owner, suffix, name)
        if (self.mode() != modes or read('', 'State') != 8 or read('', 'AccessTechnologies') != access or
                read('.Modem3gpp', 'RegistrationState') != 1 or read('.Modem3gpp', 'PacketServiceState') != 2):
            return False
        signal, recent = read('', 'SignalQuality')
        return recent is True and 0 < signal <= 100

    def wait_radio(self, modes, access):
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if self.camped(modes, access):
                self.no_dma(modes)
                if self.camped(modes, access):
                    return
            time.sleep(3)
        raise TimeoutError('no stable local registration')

    def switch(self, target, released):
        previous = AUTO if target == LTE else LTE
        require(target in (AUTO, LTE), 'forbidden mode')
        self.no_dma(previous)
        self.require_quiet(released)
        marker = 'restore' if target == AUTO else 'select'
        save(self.directory / (marker + '-attempt.json'), dict(boot=self.boot, modes=target))
        subprocess.run(['busctl', '--system', '--auto-start=no', '--timeout=110s', 'call', self.owner,
                        self.reader['MODEM'], self.reader['MANAGER'] + '.Modem', 'SetCurrentModes', '(uu)',
                        *map(str, target)], timeout=115, capture_output=True, check=True)
        require(self.mode() == target, 'unverified mode selection')
        save(self.directory / (marker + '-confirmed.json'), dict(boot=self.boot, modes=target))

    def preflight(self):
        require(not any(os.path.lexists(path) for path in (self.attempt, self.release, self.directory)), 'used boot')
        self.no_dma(AUTO)
        self.require_quiet(False)
        require(self.camped(AUTO, 32768), 'automatic NR home attachment not proven')

    def register(self):
        fresh = self.cold_session(16384)
        self.same_owner(fresh)
        self.no_dma(LTE)
        require(self.camped(LTE, 16384), 'LTE changed')
        result = self.activation['operate'](self.client, self.monitor, self.boot, self.attempt, True)
        require(result['started'] and result['registered'] and result['services'] == 5 and
                result['reported_access'] == 'lte' and result['access'] == 16384, 'LTE IMS not verified')
        self.activation_proof = self.client['private'](self.attempt, stat.S_IFDIR, 0o700), result['mapping']
        save(self.directory / 'registered.json', result)
        print(json.dumps(result, sort_keys=True), flush=True)
        time.sleep(90)
        session = self.monitor['Registered'](self.client, self.boot, self.activation['MASKED'])
        self.same_owner(session)
        check = session.check()
        require(check['mapping'] == result['mapping'] and check['reported_access'] == 'lte' and
                check['receipt_age_s'] >= 90 and self.camped(LTE, 16384), 'LTE access no longer stable')
        save(self.directory / 'stable.json', check)
        print(json.dumps(check, sort_keys=True), flush=True)

    def restore(self):
        released = False
        if self.activation_proof is not None or os.path.lexists(self.attempt):
            require(self.activation_proof is not None and (self.attempt / 'registered').is_file(),
                    'unverified activation; retain evidence')
            session = self.monitor['Registered'](self.client, self.boot, self.activation['MASKED'])
            self.same_owner(session)
            require(session.access == 16384, 'not the verified LTE activation')
            require(self.activation_proof == (self.client['private'](self.attempt, stat.S_IFDIR, 0o700),
                                              session.check()['mapping']), 'LTE session replaced')
            result = RELEASE['operate'](self.client, session, self.release, LTE, True)
            require(result['released'] is True, 'release unproved')
            released = True
        if self.mode() == LTE:
            self.switch(AUTO, released)
        self.wait_radio(AUTO, 32768)
        self.require_quiet(released)
        confirmation = dict(boot=self.boot, original_mode=AUTO, access=32768, released=released)
        save(self.directory / 'restored.json', confirmation)
        print(json.dumps(confirmation, sort_keys=True), flush=True)

    def run(self, execute):
        self.preflight()
        if not execute:
            print(json.dumps(dict(self.context, registration_attempted=False), sort_keys=True))
            return
        self.directory.mkdir(mode=0o700)
        self.client['sync_directory'](self.directory.parent)
        save(self.directory / 'before.json', self.context)
        try:
            self.switch(LTE, False)
            self.wait_radio(LTE, 16384)
            self.register()
        finally:
            self.restore()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--execute', action='store_true')
    options = parser.parse_args()
    os.umask(0o077)
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    Window(options.boot).run(options.execute)
