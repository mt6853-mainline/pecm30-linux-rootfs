#!/usr/bin/python3 -IB
"""Wait for a Call object on ModemManager's Voice interface and accept it once.

Reads the Modem.Voice Calls property (a local D-Bus property, no AT traffic) so it does not
poll the modem, then issues a single Call.Accept per call path.  Never dials.
"""

import subprocess
import sys
import time

MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
VOICE = MANAGER + '.Modem.Voice'
CALL = MANAGER + '.Call'


def bus(*arguments):
    result = subprocess.run(['busctl', '--timeout=8', *arguments], capture_output=True, text=True)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


deadline = time.monotonic() + float(sys.argv[1])
accepted = set()
while time.monotonic() < deadline:
    rc, out, err = bus('get-property', MANAGER, MODEM, VOICE, 'Calls')
    paths = []
    if rc == 0 and out.startswith('ao'):
        paths = [item.strip('"') for item in out.split()[2:]]
    for path in paths:
        if path in accepted:
            continue
        rc, out, err = bus('call', MANAGER, path, CALL, 'Accept')
        print(time.strftime('%FT%TZ', time.gmtime()), 'accept', path, rc, out or err, flush=True)
        if rc == 0:
            accepted.add(path)
    time.sleep(0.2)
print('accept window done', flush=True)
