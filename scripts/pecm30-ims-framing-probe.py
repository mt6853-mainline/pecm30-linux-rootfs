#!/usr/bin/env python3
"""One read-only version query in a single write through the frozen MM owner's existing DLCI58 fd."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


BOOT = 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'
SERIAL = 'PECM30TEST000001'
PLUGIN = '114f30b78921418f4456f19a62a229240f864c0dfac9cdd21fe0f1ab48c53921'
IMS = 'org.freedesktop.ModemManager1.Modem.Pecm30.Ims'
LEASES = (Path('/run/pecm30-ims-control/lease'), Path('/run/pecm30-ims-notification/lease'))


def command(arguments):
    return subprocess.check_output(arguments, text=True, timeout=10)


def identity(pid, starttime):
    if os.geteuid() != 0 or os.uname().machine != 'aarch64':
        raise ValueError('root on the exact target is required')
    if Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT:
        raise ValueError('boot identity changed')
    serials = [value.split('=', 1)[1] for value in Path('/proc/cmdline').read_text().split()
               if value.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if serials != [SERIAL]:
        raise ValueError('target serial is absent or ambiguous')
    if int(command(['systemctl', 'show', 'ModemManager', '--value', '-p', 'MainPID'])) != pid:
        raise ValueError('native MM PID changed')
    process = Path('/proc') / str(pid)
    if (os.readlink(process / 'exe') != '/usr/bin/ModemManager' or
            int((process / 'stat').read_text().rsplit(')', 1)[1].split()[19]) != starttime):
        raise ValueError('native MM process identity changed')
    if hashlib.sha256(Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so').read_bytes()).hexdigest() != PLUGIN:
        raise ValueError('native plugin changed')
    if Path('/sys/class/net/ccmni0').exists() or Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0':
        raise ValueError('data owner or modem exception is present')
    response = command(['busctl', '--system', '--json=short', 'call', 'org.freedesktop.ModemManager1',
                        '/org/freedesktop/ModemManager1/Modem/0', IMS, 'GetStatus'])
    status = json.loads(response)['data'][0]
    configuration = status['configuration-control']['data']
    bearer = status['bearer-control']['data']
    if (configuration['mode']['data'] != 'faulted' or configuration['command-pending']['data'] or
            configuration['configuration-accepted']['data'] or not configuration['durable-intent']['data'] or
            bearer['mode']['data'] != 4 or bearer['write-pending']['data'] or bearer['queued']['data'] or
            not bearer['durable-intent']['data'] or status['registered']['data']):
        raise ValueError('the expected frozen pre-activation owner is not quiescent')
    leases = [path.read_bytes() for path in LEASES]
    for value in leases:
        fields = value.decode('ascii').splitlines()
        if fields[2:4] != [str(pid), str(starttime)] or fields[1] != ':'.join((BOOT, SERIAL, '43669', '44378', '1')):
            raise ValueError('durable IMS intent ownership changed')
    return leases


def run(pid, starttime):
    leases = identity(pid, starttime)
    matches = []
    for entry in (Path('/proc') / str(pid) / 'fd').iterdir():
        try:
            if os.readlink(entry) == '/dev/gsmtty58':
                matches.append(int(entry.name))
        except FileNotFoundError:
            pass
    if len(matches) != 1:
        raise ValueError('original DLCI58 fd is absent or ambiguous')
    cursor = command(['journalctl', '-u', 'ModemManager', '-n0', '--show-cursor', '--no-pager']).split('-- cursor: ')[-1].strip()
    if not cursor.startswith('s=') or '\n' in cursor:
        raise ValueError('journal cursor cannot be determined')
    process = os.pidfd_open(pid)
    descriptor = -1
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        descriptor = libc.syscall(ctypes.c_long(438), ctypes.c_int(process), ctypes.c_int(matches[0]), ctypes.c_uint(0))
        if descriptor < 0:
            raise OSError(ctypes.get_errno(), 'cannot duplicate the original MM fd; no direct-open fallback')
        command(['mmcli', '--set-logging=DEBUG'])
        try:
            if identity(pid, starttime) != leases:
                raise ValueError('intent changed before the read-only query')
            query = b'AT+EMDVER?\r'
            if os.write(descriptor, query) != len(query):
                raise OSError('short read-only query write; no retry')
            time.sleep(3)
            print(command(['journalctl', '-u', 'ModemManager', '--after-cursor=' + cursor,
                           '_PID=' + str(pid), '-n200', '--no-pager', '-o', 'short-monotonic']), end='')
            if identity(pid, starttime) != leases:
                raise ValueError('intent changed after the read-only query')
        finally:
            command(['mmcli', '--set-logging=INFO'])
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        os.close(process)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-pid', type=int)
    parser.add_argument('--expect-starttime', type=int)
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'query': 'AT+EMDVER?', 'writes_permitted': 1,
                          'IMS_configuration': False, 'lease_changes': False, 'data': False}))
    elif not arguments.expect_pid or not arguments.expect_starttime:
        parser.error('explicit original PID and starttime are required')
    else:
        run(arguments.expect_pid, arguments.expect_starttime)
