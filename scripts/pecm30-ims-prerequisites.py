#!/usr/bin/env python3
"""Diagnose original IMS prerequisites or explicitly request an off baseline; never enable IMS or data."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time


BOOT_ID = 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'
SERIAL = 'PECM30TEST000001'
HELPER = Path('/usr/local/lib/pecm30-cellular-mm/pecm30-modem-at.py')
HELPER_HASH = '6f2be257e3228368500944aa7caa223d02a04e773a0fed2617004ece13527394'
COMMANDS = ('AT', 'AT+CMEE?', 'AT+EMDVER?', 'AT+EMULTIIMS?', 'AT+CIREG?',
            'AT+CIREP?', 'AT+ECFGGET="user_agent"', 'AT+CGDCONT?', 'AT+CGACT?', 'AT+C5GUSMS?')
OFF_COMMANDS = ('AT+EIMSRCS=0,0', 'AT+EIMSCFG=0,0,0,0,0,0')
TERMINAL = re.compile(r'^(?:OK|ERROR|\+CM[ES] ERROR: [^\r\n]+)$')


def owned_terminal(response, command):
    lines = response.decode('ascii', errors='strict').replace('\r', '').split('\n')[:-1]
    echoes = [index for index, line in enumerate(lines) if line == command]
    if len(echoes) > 1:
        raise ValueError('duplicate command echo; refusing ambiguous response')
    if not echoes:
        return None
    terminals = [line for line in lines[echoes[0] + 1:] if TERMINAL.fullmatch(line)]
    if len(terminals) > 1:
        raise ValueError('duplicate final result; refusing ambiguous response')
    return terminals[0] if terminals else None


def feature_versions(response):
    versions = {}
    for line in response.replace('\r', '').splitlines():
        if not line.startswith('+EMDVER:'):
            continue
        match = re.fullmatch(r'\+EMDVER:\s*(?:"([^"\r\n]{1,128})"|([^,"\r\n]{1,128}?))\s*,\s*(?:"([0-9]{1,10})"|([0-9]{1,10}))\s*', line)
        if not match:
            raise ValueError('malformed modem feature version')
        name = (match[1] or match[2]).strip()
        version = int(match[3] or match[4])
        if not name or name in versions or version > 2147483647 or len(versions) >= 256:
            raise ValueError('ambiguous or excessive modem feature versions')
        versions[name] = version
    if not versions:
        raise ValueError('no actual modem feature versions returned')
    return versions


def query(descriptor, helper, command, health_check, clock=time.monotonic, allowed_commands=COMMANDS):
    if command not in allowed_commands:
        raise ValueError('command is not in the immutable read-only inventory')
    health_check()
    pending = helper.read_available(descriptor)
    if pending:
        print(json.dumps({'unsolicited': pending.decode('ascii', errors='replace')}), flush=True)
    wire = command.encode('ascii') + b'\r\n'
    if os.write(descriptor, wire) != len(wire):
        raise OSError('short diagnostic command write; no subsequent command')
    response = bytearray()
    deadline = clock() + 10
    while clock() < deadline:
        health_check()
        if select.select([descriptor], [], [], 0.2)[0]:
            response.extend(helper.read_available(descriptor, 65536 - len(response)))
            terminal = owned_terminal(response, command)
            if terminal:
                health_check()
                row = {'command': command, 'terminal': terminal,
                       'response': response.decode('ascii').replace('\r', '')}
                print(json.dumps(row), flush=True)
                return row
    print(json.dumps({'command': command, 'terminal': None,
                      'response': response.decode('ascii', errors='replace')}), flush=True)
    raise TimeoutError('diagnostic response not synchronized; no subsequent command')


def summarize(rows):
    if [row['command'] for row in rows] != list(COMMANDS):
        raise ValueError('incomplete or reordered diagnostic inventory')
    successful = {row['command']: row['response'] for row in rows if row['terminal'] == 'OK'}
    result = {'ims_activation_attempted': False, 'ordinary_data_requested': False,
              'sms_or_calls_requested': False, 'rejected': [row['command'] for row in rows if row['terminal'] != 'OK']}
    if 'AT+EMDVER?' in successful:
        versions = feature_versions(successful['AT+EMDVER?'])
        result['feature_versions'] = versions
        result['ims_over_3gpp_version'] = versions.get('IMS over 3gpp')
    return result


def require_inactive(response):
    lines = [line for line in response.splitlines() if line.startswith('+CGACT:')]
    states = [re.fullmatch(r'\+CGACT:[ \t]*([0-9]{1,10}),[ \t]*([01])[ \t]*', line) for line in lines]
    if not states or any(state is None for state in states):
        raise ValueError('PDP activation response is absent or malformed')
    contexts = [int(state[1]) for state in states]
    if len(set(contexts)) != len(contexts) or any(context > 2147483647 for context in contexts) or any(state[2] != '0' for state in states):
        raise ValueError('PDP contexts are active or cannot be verified')


def require_unregistered(response):
    lines = [line for line in response.splitlines() if line.startswith('+CIREG:')]
    match = re.fullmatch(r'\+CIREG:[ \t]*[0-2],[ \t]*0(?:,[ \t]*(?:"[0-9A-Fa-f]{1,8}"|[0-9A-Fa-f]{1,8}))?[ \t]*', lines[0]) if len(lines) == 1 else None
    if not match:
        raise ValueError('IMS is registered or its state is ambiguous')


class OffCompletion:
    def __init__(self):
        self.buffers = {}
        self.completed = False
        self.contradicted = False
        self.total = 0

    def feed(self, channel, chunk):
        self.total += len(chunk)
        if self.total > 262144:
            raise ValueError('excessive IMS off-baseline unsolicited output')
        buffered = self.buffers.get(channel, b'') + chunk
        lines = buffered.split(b'\n')
        self.buffers[channel] = lines.pop()
        if len(self.buffers[channel]) > 4096:
            raise ValueError('oversized incomplete IMS diagnostic line')
        for line in lines:
            decoded = line.decode('ascii', errors='strict').strip('\r')
            if re.fullmatch(r'\+EIMCFLAG:[ \t]*0[ \t]*', decoded):
                self.completed = True
            elif re.fullmatch(r'\+(?:EIMS|EIMCFLAG):[ \t]*1[ \t]*', decoded):
                self.contradicted = True

    def proved(self):
        return self.completed and not self.contradicted


def off_baseline(exchange, observe):
    for command, validate in (('AT', None), ('AT+CGACT?', require_inactive), ('AT+CIREG?', require_unregistered)):
        row = exchange(command)
        if row['terminal'] != 'OK':
            raise ValueError('IMS off-baseline prerequisite rejected: ' + command)
        if validate:
            validate(row['response'])
    result = {'ims_activation_attempted': False, 'ordinary_data_requested': False,
              'sms_or_calls_requested': False, 'off_configuration_accepted': False,
              'off_completion_observed': False, 'registered': None}
    for command in OFF_COMMANDS:
        row = exchange(command)
        if row['terminal'] != 'OK':
            result['rejected'] = command
            return result
    result['off_configuration_accepted'] = True
    result['off_completion_observed'] = observe()
    for command, validate in (('AT+CIREG?', require_unregistered), ('AT+CGACT?', require_inactive)):
        row = exchange(command)
        if row['terminal'] != 'OK':
            raise ValueError('IMS off-baseline final state unavailable: ' + command)
        validate(row['response'])
    result['registered'] = False
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--off-baseline', action='store_true')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'commands': COMMANDS if not arguments.off_baseline else OFF_COMMANDS, 'ims_activation': False,
                          'ordinary_data': False, 'sms_or_calls': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('wrong boot; no hardware access')
    if os.geteuid() != 0 or Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT_ID:
        raise ValueError('wrong diagnostic target or privilege')
    serials = [token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if not serials or any(serial != SERIAL for serial in serials):
        raise ValueError('target serial mismatch')
    if (subprocess.check_output(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'], text=True).strip() != '0' or
            subprocess.check_output(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value'], text=True).strip() != 'masked' or
            Path('/run/pecm30-ereg/lease').exists()):
        raise ValueError('native ModemManager owner has not relinquished the port')
    if hashlib.sha256(HELPER.read_bytes()).hexdigest() != HELPER_HASH:
        raise ValueError('reviewed AT helper changed')
    specification = importlib.util.spec_from_file_location('reviewed_prerequisite_at', HELPER)
    helper = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(helper)

    def health_check():
        if (Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0' or
                Path('/sys/module/pecm30_dpmaif').exists() or Path('/sys/class/net/ccmni0').exists()):
            raise ValueError('MD exception or unexpected ordinary-data driver; stopping read-only diagnostic')

    descriptor = os.open('/dev/gsmtty5', os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    observers = []
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        helper.configure_at_port(descriptor)
        if arguments.off_baseline:
            for name in ('gsmtty1', 'gsmtty2', 'gsmtty44', 'gsmtty45'):
                observer = os.open('/dev/' + name, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
                observers.append(observer)
                fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                helper.configure_at_port(observer)
            completion = OffCompletion()

            def exchange(command):
                if command == OFF_COMMANDS[-1]:
                    for observer in observers:
                        pending = helper.read_available(observer, 65536)
                        if pending:
                            print(json.dumps({'before_off_configuration': observer, 'response': pending.decode('ascii', errors='replace')}), flush=True)
                row = query(descriptor, helper, command, health_check, allowed_commands=COMMANDS + OFF_COMMANDS)
                if command == OFF_COMMANDS[-1]:
                    completion.feed(descriptor, row['response'].split(command + '\n', 1)[1].encode('ascii'))
                return row

            def observe():
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    health_check()
                    ready = select.select([descriptor] + observers, [], [], 0.2)[0]
                    for observer in ready:
                        pending = helper.read_available(observer, 65536)
                        completion.feed(observer, pending)
                        decoded = pending.decode('ascii', errors='strict').replace('\r', '')
                        print(json.dumps({'after_off_configuration': observer, 'response': decoded}), flush=True)
                return completion.proved()

            result = off_baseline(exchange, observe)
            print(json.dumps({'ims_off_baseline': result}), flush=True)
        else:
            rows = [query(descriptor, helper, command, health_check) for command in COMMANDS]
            print(json.dumps({'ims_prerequisites': summarize(rows)}), flush=True)
    finally:
        for observer in observers:
            os.close(observer)
        os.close(descriptor)


if __name__ == '__main__':
    main()
