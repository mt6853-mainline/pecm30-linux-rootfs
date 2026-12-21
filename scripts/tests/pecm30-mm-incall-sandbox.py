#!/usr/bin/env python3
"""Exercise a real non-test ModemManager without a system bus or devices."""

import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time


DAEMON = Path('/usr/bin/ModemManager')
PLUGIN = Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')
STOCK = '271fd0f8bd4796e2f376a85725977e4d524d9ef4c44e9bca45f65ae9eac8d88a'
CANDIDATE = 'bab35d4c173cbb5502e74ad2130eae14ce43fa010b08527abc41aa0d5c53f583'
INSTALLED = 'd42efbcd2717552301bfdc6c57578a0421fe67ed33bf0d3236f06b17efc61dbb'
ORDER = '2484226d24f05d7a0537432c6b8751c91f04a353b45d397a8ebaf24e0178b64f'
BUS = 'unix:path=/run/isolated'
SERVICE = 'org.freedesktop.ModemManager1'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def call(*args):
    result = subprocess.run(['busctl', '--address=' + BUS, '--auto-start=no', '--timeout=3s', '--json=short',
                             'call', *args], timeout=5, check=True, capture_output=True)
    return json.loads(result.stdout)['data'][0]


def inspect(manager, expected, plugin):
    process = Path('/proc', str(manager.pid))
    executable = process / 'exe'
    require(os.readlink(executable) == str(DAEMON) and executable.samefile(DAEMON) and digest(executable) == expected,
            'incorrect daemon path, inode or content')
    require(call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                 'GetConnectionUnixProcessID', 's', SERVICE) == manager.pid, 'wrong private bus owner')
    require(call(SERVICE, '/org/freedesktop/ModemManager1', 'org.freedesktop.DBus.ObjectManager',
                 'GetManagedObjects') == {}, 'unexpected managed object')
    rows = [line.split(None, 5) for line in (process / 'maps').read_text().splitlines() if PLUGIN.name in line]
    info = PLUGIN.stat()
    require(any('x' in row[1] for row in rows) and all(len(row) == 6 and row[5] == str(PLUGIN) and
            int(row[4]) == info.st_ino and tuple(int(part, 16) for part in row[3].split(':')) ==
            (os.major(info.st_dev), os.minor(info.st_dev)) for row in rows) and digest(PLUGIN) == plugin,
            'plugin not mapped')
    print('private owner verified; no modem objects; mapped', expected[:8], plugin[:8], flush=True)
    if os.environ.get('PECM30_OUTSIDE') == '1':
        print('check-private-pid', manager.pid, flush=True)
        time.sleep(2)


def main(mode):
    os.umask(0o077)
    expected, plugin = {'stock': (STOCK, INSTALLED), 'incall': (CANDIDATE, INSTALLED),
                        'both': (CANDIDATE, ORDER)}[mode]
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and
            os.environ.get('PECM30_ISOLATED') == '1' and os.getcwd() == '/run', 'private process required')
    require(all(not os.path.lexists(path) for path in ('/sys/module', '/var/lib', '/run/dbus', '/run/systemd',
            '/dev/snd', '/dev/ccci_aud', '/dev/mem', '/dev/gsmtty1', '/dev/ttyCCCI0', '/etc/machine-id')) and
            all(name == 'lo' for _, name in socket.if_nameindex()), 'missing isolation')
    require(digest(DAEMON) == expected and digest(PLUGIN) == plugin, 'unexpected candidate')
    Path('/etc/passwd').write_text('root:x:0:0:root:/run:/bin/sh\n')
    Path('/etc/group').write_text('root:x:0:\n')
    Path('/etc/machine-id').write_bytes(subprocess.check_output(['dbus-uuidgen']))
    Path('bus.conf').write_text('<busconfig><type>session</type><listen>' + BUS + '</listen>'
        '<policy context="default"><allow own="*"/><allow send_destination="*"/>'
        '<allow receive_sender="*"/></policy></busconfig>')
    env = dict(PATH='/usr/bin', LC_ALL='C', LD_BIND_NOW='1', DBUS_SYSTEM_BUS_ADDRESS=BUS, DBUS_SESSION_BUS_ADDRESS=BUS)
    with subprocess.Popen(['dbus-daemon', '--config-file=/run/bus.conf', '--nofork', '--nopidfile'], env=env) as bus:
        try:
            for attempt in range(100):
                if Path('/run/isolated').is_socket():
                    break
                time.sleep(.02)
            require(Path('/run/isolated').is_socket(), 'sandbox bus unavailable')
            args = ['setpriv', '--inh-caps=-all', '--', DAEMON, '--test-session', '--test-no-udev',
                    '--test-no-qrtr', '--test-no-suspend-resume', '--no-auto-scan', '--log-level=INFO']
            with subprocess.Popen(args, env=env) as manager:
                try:
                    for attempt in range(200):
                        require(manager.poll() is None, 'sandbox daemon exited early')
                        if call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                                'NameHasOwner', 's', SERVICE):
                            break
                        time.sleep(.025)
                    inspect(manager, expected, plugin)
                finally:
                    if manager.poll() is None:
                        manager.terminate()
                    require(manager.wait(12) == 0, 'daemon did not exit cleanly')
        finally:
            if bus.poll() is None:
                bus.terminate()
            bus.wait(5)
    print('normal exit', mode, flush=True)


if __name__ == '__main__':
    main(sys.argv[1])
