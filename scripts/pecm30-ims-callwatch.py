#!/usr/bin/python3 -IB
"""Read-only observer for one IMS call window: samples modem/voice/speech state, never acts on the modem.

Used to capture what the deployed stack does while a call is placed from the handset.  The script never
dials, never answers, never writes AT, never touches NV/DMA, and records no phone numbers.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
IMS = MANAGER + '.Modem.Pecm30.Ims'
LOADER = '/sys/module/pecm30_md_loader/parameters/'
PARAMETERS = ('ims_speech_state', 'speech_online', 'speech_fault', 'speech_epoch', 'speech_released',
              'md_exceptions', 'md_src_error', 'svc_irq_fault', 'ccism_hs2_seen', 'rpc_lhif_requests',
              'ims_stop_stage', 'ims_stop_error')


def parameter(name):
    try:
        return Path(LOADER + name).read_text().strip()
    except OSError:
        return '?'


def unwrap(value):
    if isinstance(value, dict) and set(value) == {'type', 'data'}:
        return unwrap(value['data'])
    if isinstance(value, dict):
        return {key: unwrap(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    return value


def bus(*arguments):
    result = subprocess.run(['busctl', '--system', '--json=short', *arguments], capture_output=True, text=True)
    if result.returncode:
        return {'error': result.stderr.strip()[:120]}
    try:
        return unwrap(json.loads(result.stdout))
    except ValueError:
        return {'error': 'unparsable bus reply'}


def property_of(path, interface, name):
    return bus('get-property', MANAGER, path, interface, name)


def snapshot():
    status = bus('call', MANAGER, MODEM, IMS, 'GetStatus')
    if isinstance(status, list) and status:
        state = status[0]
    elif isinstance(status, dict) and 'error' not in status:
        state = status
    else:
        state = {}
    control = state.get('configuration-control', {}) if isinstance(state, dict) else {}
    audio = state.get('speech-audio', {}) if isinstance(state, dict) else {}
    cold = audio.get('cold-platform', {}) if isinstance(audio, dict) else {}
    calls = property_of(MODEM, MANAGER + '.Modem.Voice', 'Calls')
    rows = []
    if isinstance(calls, list):
        for item in calls:
            row = {'path': str(item)[-1] if not isinstance(item, str) else item}
            for field in ('State', 'StateReason', 'Direction'):
                row[field] = property_of(row['path'], MANAGER + '.Call', field)
            rows.append(row)
    return {
        'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'mode': control.get('mode'),
        'registered': state.get('registered') if isinstance(state, dict) else None,
        'services': control.get('active-services'),
        'voice-available': state.get('voice-available') if isinstance(state, dict) else None,
        'speech-phase': audio.get('phase'),
        'speech-audio-ready': audio.get('audio-ready'),
        'speech-backend-attached': audio.get('backend-attached'),
        'speech-call-id': audio.get('call-id'),
        'speech-transaction-id': audio.get('transaction-id'),
        'speech-inhibited': audio.get('start-inhibited'),
        'cold-platform': cold.get('state'),
        'calls': rows,
        'loader': {name: parameter(name) for name in PARAMETERS},
        'dpmaif': Path('/sys/module/pecm30_dpmaif').exists(),
        'netns': sorted(p.name for p in Path('/run/netns').glob('*')),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--seconds', type=int, default=90)
    parser.add_argument('--interval', type=float, default=1.0)
    parser.add_argument('--out', type=Path, required=True)
    options = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('run as root: speech and modem parameters are root-only')
    os.umask(0o077)
    deadline = time.monotonic() + options.seconds
    descriptor = os.open(options.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='ascii') as output:
        while time.monotonic() < deadline:
            output.write(json.dumps(snapshot(), sort_keys=True) + '\n')
            output.flush()
            os.fsync(output.fileno())
            time.sleep(options.interval)
    print(json.dumps({'samples': str(options.out)}, sort_keys=True))


if __name__ == '__main__':
    main()
