#!/usr/bin/env python3
"""Bounded, explicitly authorized SMS-only IMS registration experiment; never opens ordinary data."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import time


BOOT_ID = 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'
BASE = Path('/var/lib/pecm30-nr-sms-20261210/ims-register-v1')
HELPER = Path('/usr/local/lib/pecm30-cellular-mm/pecm30-modem-at.py')
HELPER_HASH = '6f2be257e3228368500944aa7caa223d02a04e773a0fed2617004ece13527394'
SMS_ONLY = 'AT+EIMSCFG=0,0,0,0,1,1'
IMS_OFF_CONFIG = 'AT+EIMSCFG=0,0,0,0,1,0'
TERMINAL = re.compile(r'^(?:OK|ERROR|\+CM[ES] ERROR: .+)$')


class CommandRejected(ValueError):
    pass


def owned_terminal(response, command):
    lines = response.decode('ascii', errors='replace').replace('\r', '').split('\n')[:-1]
    own_echo = False
    for line in lines:
        if line == command:
            own_echo = True
        elif own_echo and TERMINAL.fullmatch(line):
            return line
    return None


def ims_status(response):
    matches = re.findall(r'^\+CIREG:\s*[0-2],\s*([01])(?:,\s*([0-9A-Fa-f]+))?\s*$', response, re.M)
    if len(matches) != 1:
        raise ValueError('IMS registration response is absent or ambiguous')
    registered, capabilities = matches[0]
    return {'registered': registered == '1',
            'sms_capability_reported': registered == '1' and bool(int(capabilities or '0', 16) & 4)}


def guard_contexts(definitions, activation):
    contexts = dict(re.findall(r'^\+CGDCONT:\s*(\d+),"[^"\r\n]*","([^"\r\n]*)"', definitions, re.M))
    active = re.findall(r'^\+CGACT:\s*(\d+),\s*([01])\s*$', activation, re.M)
    if not active:
        raise ValueError('PDP activation state cannot be verified')
    for context, state in active:
        if state == '1':
            apn = contexts.get(context, '').lower()
            if apn != 'ims' and not apn.startswith('ims.'):
                raise ValueError('non-IMS or unidentified PDP became active; aborting IMS experiment')


class Client:
    def __init__(self, descriptor, helper):
        self.descriptor = descriptor
        self.helper = helper
        self.synchronized = True

    def exchange(self, command):
        if Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0':
            raise ValueError('MD exception; no further AT writes')
        pending = self.helper.read_available(self.descriptor)
        if pending:
            print(json.dumps({'unsolicited': pending.decode('ascii', errors='replace')}), flush=True)
        wire = command.encode('ascii') + b'\r\n'
        self.synchronized = False
        if os.write(self.descriptor, wire) != len(wire):
            raise OSError('short IMS command write')
        response = bytearray()
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if select.select([self.descriptor], [], [], 0.2)[0]:
                response.extend(self.helper.read_available(self.descriptor, 32768 - len(response)))
                terminal = owned_terminal(response, command)
                if terminal:
                    self.synchronized = True
                    decoded = response.decode('ascii', errors='replace').replace('\r', '')
                    print(json.dumps({'command': command, 'terminal': terminal, 'response': decoded}), flush=True)
                    if terminal != 'OK':
                        raise CommandRejected('IMS command rejected: ' + command)
                    return decoded
        print(json.dumps({'command': command, 'terminal': None,
                          'response': response.decode('ascii', errors='replace')}), flush=True)
        raise TimeoutError('IMS protocol unsynchronized; no blind subsequent writes')


def experiment(client, clock=time.monotonic, sleep=time.sleep):
    client.exchange('AT')
    definitions = client.exchange('AT+CGDCONT?')
    activation = client.exchange('AT+CGACT?')
    guard_contexts(definitions, activation)
    initial = ims_status(client.exchange('AT+CIREG?'))
    if initial['registered']:
        raise ValueError('IMS was already registered; refusing to replace an existing IMS owner')
    client.exchange('AT+EIMS=0')
    try:
        (BASE / 'ims-configuration-intent').touch(exist_ok=False)
        client.exchange(SMS_ONLY)
        client.exchange('AT+EIMS=1')
        deadline = clock() + 60
        while clock() < deadline:
            definitions = client.exchange('AT+CGDCONT?')
            activation = client.exchange('AT+CGACT?')
            guard_contexts(definitions, activation)
            status = ims_status(client.exchange('AT+CIREG?'))
            print(json.dumps({'ims_observation': status}), flush=True)
            if status['registered']:
                return status
            sleep(5)
        return {'registered': False, 'sms_capability_reported': False}
    finally:
        if not client.synchronized:
            raise RuntimeError('IMS state uncertain; refusing false cleanup proof or blind AT retry')
        client.exchange('AT+EIMS=0')
        try:
            client.exchange(IMS_OFF_CONFIG)
        except CommandRejected as error:
            print(json.dumps({'ims_config_disable_rejected': str(error)}), flush=True)
        final = ims_status(client.exchange('AT+CIREG?'))
        if final['registered']:
            raise ValueError('IMS unregister not confirmed after disable')
        (BASE / 'ims-off-confirmed').touch(exist_ok=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'ordinary_data': False, 'sms_or_calls': False,
                          'sms_only_profile': SMS_ONLY, 'registration_window_seconds': 60}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('wrong boot; no hardware access')
    if (Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT_ID or
            'androidboot.serialno=PECM30TEST000001' not in Path('/proc/cmdline').read_text().split() or os.geteuid()):
        raise ValueError('wrong IMS target or privilege')
    if (subprocess.check_output(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'], text=True).strip() != '0' or
            subprocess.check_output(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value'], text=True).strip() != 'masked' or
            Path('/run/pecm30-ereg/lease').exists()):
        raise ValueError('MM has not relinquished the native AT owner')
    if hashlib.sha256(HELPER.read_bytes()).hexdigest() != HELPER_HASH:
        raise ValueError('reviewed AT helper changed')
    specification = importlib.util.spec_from_file_location('reviewed_ims_at', HELPER)
    helper = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(helper)
    intent = BASE / 'ims-enable-intent'
    descriptor = os.open(intent, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.fsync(descriptor)
    os.close(descriptor)

    def interrupted(signum, frame):
        raise InterruptedError('IMS experiment interrupted; perform synchronized disable')

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    descriptor = os.open('/dev/gsmtty5', os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        helper.configure_at_port(descriptor)
        status = experiment(Client(descriptor, helper))
        print(json.dumps({'ims_trial_result': status, 'ordinary_data_requested': False}), flush=True)
    finally:
        os.close(descriptor)


if __name__ == '__main__':
    main()
