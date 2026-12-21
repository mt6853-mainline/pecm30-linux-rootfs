#!/usr/bin/env python3
"""Exercise Stop and its subsequent GetStatus on a networkless ARM64 guest."""

import os
from pathlib import Path
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve()
PARENT = HERE.with_name('test-pecm30-ims-prefix-stack.py')
STACK = runpy.run_path(str(PARENT))
ROOT, once = STACK['ROOT'], STACK['once']


def guest(work):
    listing = subprocess.run([sys.executable, '-IB', PARENT, '--guest', work], stdin=sys.stdin, text=True,
                             stdout=subprocess.PIPE, check=True).stdout
    source = work / 'sync-runner'
    target = work / 'standby-runner'
    code = HERE.with_name('pecm30-ims-standby.py').read_text()
    check = '''
import runpy
from copy import deepcopy
client = runpy.run_path('/run/admission.py')
first = json.loads(Path('stop.json').read_bytes())['data'][0]
expected = client['generations'](first)
verify_pair(client, expected, first, record)
for group, key, value in (('configuration-control', 'engine-off-proved', False),
                          ('configuration-control', 'private-interface-confirmed', 100),
                          ('configuration-control', 'shutdown-contradicted', True),
                          ('bearer-control', 'durable-intent', True), ('bearer-control', 'queued', 1),
                          ('speech-audio', 'audio-ready', True), ('apn-preparation', 'pending', True)):
    wrong = deepcopy(record)
    wrong[group]['data'][key]['data'] = value
    try:
        verify_pair(client, expected, first, wrong)
    except ValueError:
        continue
    raise AssertionError('accepted unsafe state: ' + key)
print('standby: Stop and GetStatus verified, seven unsafe states rejected')
'''
    anchor = "record=json.loads(Path('stopped.json').read_bytes())['data'][0]"
    with target.open('x') as stream:
        stream.write(once(source.read_text(), anchor, anchor + '\n' + code + check))
    sys.stdout.write(once(listing, str(source), str(target)))


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:2] == ['--guest']:
        guest(Path(sys.argv[2]).resolve(strict=True))
    else:
        STACK['main'].__globals__['HERE'] = HERE
        STACK['main']()
