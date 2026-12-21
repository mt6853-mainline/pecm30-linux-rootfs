#!/usr/bin/env python3
"""Bounded Android-sequence LTE comparison; never activate cellular data or reset hardware."""

import argparse
from collections import Counter
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time


SERIAL = 'PECM30TEST000001'
HELPER = Path('/usr/local/lib/pecm30-cellular-mm/pecm30-modem-at.py')
HELPER_SHA256 = '6f2be257e3228368500944aa7caa223d02a04e773a0fed2617004ece13527394'
PORTS = ('gsmtty1', 'gsmtty2', 'gsmtty3', 'gsmtty5', 'gsmtty59', 'gsmtty45', 'gsmtty44')
QUERY_COMMANDS = {
    59: ('AT+EFUN?', 'AT+ERAT?'),
    3: ('AT+E5GOPT?', 'AT+EREG?', 'AT+COPS?', 'AT+CEREG?', 'AT+CGATT?'),
}


def load_checker():
    specification = importlib.util.spec_from_file_location(
        'lte_check', Path(__file__).with_name('pecm30-lte-reference-check.py'))
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CHECK = load_checker()


def protected(path):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError(f'unprotected control path: {component}')


def identity(boot_id):
    serials = {token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))}
    if os.geteuid() or serials != {SERIAL}:
        raise ValueError('root on the fixed target is required')
    if Path('/proc/sys/kernel/random/boot_id').read_text().strip() != boot_id:
        raise ValueError('boot ID changed')


def command(arguments, timeout=25):
    return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def data_guard():
    if Path('/sys/module/pecm30_dpmaif').exists() or Path('/sys/class/net/ccmni0').exists():
        raise ValueError('cellular data owner must be absent')
    profiles = command(['nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show']).splitlines()
    if any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles):
        raise ValueError('cellular autoconnect must be off')
    routes = json.loads(command(['ip', '-j', 'route', 'show', 'default']))
    if not routes or any(route.get('dev') != 'wlan0' for route in routes):
        raise ValueError('WLAN must remain the only default route')


def transport_guard(boot_id):
    identity(boot_id)
    data_guard()
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    for name, expected in (('ccism_hs2_seen', 'Y'), ('md_exceptions', '0')):
        if (parameters / name).read_text().strip() != expected:
            raise ValueError(f'modem health check failed: {name}')
    ready = json.loads(Path('/run/pecm30-gsm-mux/ready.json').read_text())
    if (ready['serial'] != SERIAL or ready['ports'] != list(PORTS) or ready['base'] != 0 or
            ready['pdp_activated'] is not False):
        raise ValueError('native transport inventory changed')
    process = Path(f'/proc/{ready["pid"]}')
    starttime = process.joinpath('stat').read_text().rsplit(')', 1)[1].split()[19]
    if starttime != str(ready['starttime']):
        raise ValueError('native transport PID was reused')
    descriptors = [str(path.readlink()) for path in process.joinpath('fd').iterdir()]
    devices = [target for target in descriptors if target.startswith(('/dev/gsmtty', '/dev/ttyCCCI'))]
    if Counter(devices) != Counter(['/dev/ttyCCCI0', *[f'/dev/{name}' for name in PORTS]]):
        raise ValueError('native transport does not hold every expected DLCI')
    if Path('/run/pecm30-gsm-mux/cold-recovery-required').exists():
        raise ValueError('native transport requires recovery')
    manager_pid = command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
    if manager_pid != '0':
        manager_ports = [str(path.readlink()) for path in Path(f'/proc/{manager_pid}/fd').iterdir()]
        if set(manager_ports).intersection({'/dev/gsmtty3', '/dev/gsmtty59'}):
            raise ValueError('ModemManager owns radio ports; use its mode API instead of raw AT')
    protected(HELPER)
    if hashlib.sha256(HELPER.read_bytes()).hexdigest() != HELPER_SHA256:
        raise ValueError('AT helper changed')


def restore_commands(original):
    commands = [(59, 'AT+ERAT=22,0')]
    if original['operator_mode'] == 1:
        operator = '46000' if original['operator_format'] == 2 else 'China Mobile'
        commands.append((3, f'AT+COPS=1,{original["operator_format"]},"{operator}",11'))
    elif original['operator_mode'] != 0:
        raise ValueError('unsupported original selection mode')
    return commands


class Comparison:
    def __init__(self, evidence, boot_id):
        self.evidence = evidence
        self.boot_id = boot_id
        self.sequence = 0
        self.observer = None
        self.observer_output = None

    def start_observer(self):
        self.observer_output = (self.evidence / 'passive-ports.jsonl').open('x')
        self.observer = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name('pecm30-radio-observe.py')),
             '--execute', '--expect-boot-id', self.boot_id],
            stdout=self.observer_output, stderr=subprocess.STDOUT)
        time.sleep(0.3)
        if self.observer.poll() is not None:
            raise ValueError('passive radio observer exited before comparison')

    def stop_observer(self):
        if self.observer is not None:
            self.observer.terminate()
            try:
                self.observer.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.observer.kill()
                self.observer.wait(timeout=5)
            self.observer = None
        if self.observer_output is not None:
            self.observer_output.close()
            self.observer_output = None

    def record(self, filename, value):
        with (self.evidence / filename).open('x') as destination:
            destination.write(json.dumps(value, indent=2) + '\n')

    def query(self, channel, commands, timeout=12):
        original = json.loads((self.evidence / 'original.json').read_text()) if (self.evidence / 'original.json').exists() else None
        allowed = set(QUERY_COMMANDS[channel])
        if channel == 59:
            allowed.add('AT+ERAT=3,0')
        if channel == 3:
            allowed.add('AT+EOPS=0')
        if original:
            allowed.update(value for port, value in restore_commands(original) if port == channel)
        if not commands or not set(commands).issubset(allowed):
            raise ValueError('command is not part of the fixed radio comparison')
        transport_guard(self.boot_id)
        if self.observer is not None and self.observer.poll() is not None:
            raise ValueError('passive radio observer exited during comparison')
        if list(self.evidence.glob('uncertain-port-*')):
            raise ValueError('an AT transaction is uncertain; do not send another command')
        self.sequence += 1
        prefix = f'{self.sequence:03d}-{time.monotonic_ns()}-port{channel}'
        try:
            process = subprocess.run(['python3', str(HELPER), f'--device=/dev/gsmtty{channel}',
                                      f'--timeout={timeout}', *commands], text=True,
                                     capture_output=True, timeout=timeout * len(commands) + 10)
        except subprocess.TimeoutExpired as error:
            (self.evidence / f'uncertain-port-{channel}').touch(exist_ok=False)
            (self.evidence / f'{prefix}.timeout').write_text(str(error))
            raise
        (self.evidence / f'{prefix}.jsonl').write_text(process.stdout)
        (self.evidence / f'{prefix}.stderr').write_text(process.stderr)
        try:
            rows = CHECK.records(self.evidence / f'{prefix}.jsonl')
            if set(rows) != set(commands):
                raise ValueError('AT response inventory is incomplete')
        except (ValueError, KeyError, json.JSONDecodeError):
            try:
                terminal_rows = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
                terminal_rows = [row for row in terminal_rows if 'command' in row]
                completed = {row.get('command') for row in terminal_rows if row.get('terminal')}
            except (ValueError, TypeError):
                terminal_rows, completed = [], set()
            if set(commands) != completed or len(terminal_rows) != len(commands):
                (self.evidence / f'uncertain-port-{channel}').touch(exist_ok=False)
            raise
        if process.returncode:
            raise ValueError(f'AT helper failed on channel {channel}: {process.returncode}')
        return rows

    def snapshot(self):
        return self.query(59, QUERY_COMMANDS[59]), self.query(3, QUERY_COMMANDS[3])

    def wait_registration(self, technology, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            rows = self.query(3, QUERY_COMMANDS[3])
            try:
                CHECK.network_configuration(rows)
                CHECK.registration(rows, technology)
            except ValueError:
                time.sleep(min(3, max(0, deadline - time.monotonic())))
                continue
            return rows
        raise TimeoutError(f'actual technology {technology} registration not observed')

    def restore(self):
        if (self.evidence / 'restored.json').exists():
            return
        self.stop_observer()
        transport_guard(self.boot_id)
        if (self.evidence / 'needs-restore').exists():
            if (self.evidence / 'restore-started').exists():
                raise ValueError('restoration already attempted; preserve the uncertain state')
            original = json.loads((self.evidence / 'original.json').read_text())
            (self.evidence / 'restore-started').touch(exist_ok=False)
            for port, value in restore_commands(original):
                self.query(port, (value,), 60)
            self.wait_registration(11, 90)
            radio, network = self.snapshot()
            CHECK.restored(radio, network, original)
            (self.evidence / 'needs-restore').unlink()
        if (self.evidence / 'mm-stopped').exists():
            self.stop_observer()
            command(['systemctl', 'unmask', '--runtime', 'ModemManager'])
            command(['systemctl', 'start', 'ModemManager'], 40)
        self.record('restored.json', {'boot_id': self.boot_id, 'original_mode_restored': True,
                                     'cellular_data': False, 'reset': False})

    def run(self):
        result = {'boot_id': self.boot_id, 'state': 'attempted-no-retry', 'cellular_data': False}
        try:
            radio, network = self.snapshot()
            original = CHECK.baseline(radio, network)
            self.record('original.json', original)
            self.record('mm-stopped', {'previous_state': 'active'})
            command(['systemctl', 'mask', '--runtime', 'ModemManager'])
            command(['systemctl', 'stop', 'ModemManager'])
            if command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0':
                raise ValueError('ModemManager still owns the command ports')
            self.start_observer()
            (self.evidence / 'needs-restore').touch(exist_ok=False)
            if original['operator_mode'] == 1:
                self.query(3, ('AT+EOPS=0',), 60)
            automatic = self.wait_registration(11, 90)
            if CHECK.fields(automatic, 'AT+COPS?', '+COPS:')[0] != '0':
                raise ValueError('automatic NR baseline was not established')
            self.record('automatic-nr.json', {'automatic_selection': True, 'actual_technology': 11})
            self.query(59, ('AT+ERAT=3,0',), 30)
            radio, network = self.snapshot()
            CHECK.selected(radio, network)
            network = self.wait_registration(7, 150)
            result.update(CHECK.lte(network), state='actual-LTE-home-attached-verified')
            self.record('lte.json', result)
        except BaseException as error:
            result.update(state='failed-no-automatic-retry', error=str(error))
            raise
        finally:
            self.record('result.json', result)
            try:
                self.restore()
            finally:
                self.stop_observer()


def preflight(boot_id):
    transport_guard(boot_id)
    modem = json.loads(command(['mmcli', '-m', '0', '-J']))['modem']['generic']
    if modem['state'] != 'registered' or modem['bearers']:
        raise ValueError('registered native baseline without bearers is required')
    if command(['busctl', 'get-property', 'org.freedesktop.ModemManager1',
                '/org/freedesktop/ModemManager1/Modem/0',
                'org.freedesktop.ModemManager1.Modem.Voice', 'Calls']) != 'ao 0':
        raise ValueError('a call exists')
    if command(['systemctl', 'show', 'ModemManager', '-p', 'ActiveState', '--value']) != 'active':
        raise ValueError('ModemManager baseline is not active')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--restore', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--evidence', type=Path)
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.restore, arguments.preflight_only)):
        print(json.dumps({'hardware_access': False, 'LTE_comparison': True,
                          'cellular_data': False, 'SMS': False, 'calls': False, 'reset': False}))
        return
    if not arguments.expect_boot_id or arguments.evidence is None or not arguments.evidence.is_absolute():
        parser.error('device access requires --expect-boot-id and absolute --evidence')
    identity(arguments.expect_boot_id)
    protected(Path(__file__).resolve())
    protected(Path(__file__).with_name('pecm30-lte-reference-check.py'))
    protected(Path(__file__).with_name('pecm30-radio-observe.py'))
    protected(arguments.evidence.parent)
    if arguments.preflight_only:
        preflight(arguments.expect_boot_id)
        print(json.dumps({'preflight': 'passed', 'cellular_data': False}))
        return
    with Path('/run/pecm30-radio-reference.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        comparison = Comparison(arguments.evidence, arguments.expect_boot_id)
        if arguments.restore:
            protected(arguments.evidence)
            if (arguments.evidence / 'mm-stopped').exists():
                comparison.restore()
            return
        preflight(arguments.expect_boot_id)
        arguments.evidence.mkdir(mode=0o700)
        comparison.run()


if __name__ == '__main__':
    os.umask(0o077)
    def interrupted(signum, _frame):
        raise InterruptedError(f'radio comparison interrupted: {signum}')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    main()
