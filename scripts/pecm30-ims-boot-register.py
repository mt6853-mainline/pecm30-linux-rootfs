#!/usr/bin/python3 -IB
"""One shot per boot: wait for a quiet, registration-ready modem, refresh the original-NV
baseline, then hand over to the pinned native IMS registration entry.

Runs as a boot unit after pecm30-radio-ready.service. It never stops, resets or reconfigures
the modem: it only observes conditions, records the read-only NV baseline for this boot and
delegates the single registration attempt to pecm30-ims-native-register.py.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time


SERIAL = 'PECM30TEST000001'
TOOLS = Path('/var/lib/pecm30-ims-boot-tools')
NATIVE = TOOLS / 'pecm30-ims-native-register.py'
BASELINE = Path('/var/lib/pecm30-ims-native-baseline.json')
EVIDENCE = Path('/var/lib/pecm30-ims-boot-register')
LOADER = 'pecm30_md_loader'
MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
API = MANAGER + '.Modem.Pecm30.Ims'
ACCESS = (16384, 32768, 49152)  # LTE, NR, LTE+NR
DEVICES = {'nvram': '/dev/sdc24', 'nvdata': '/dev/sdc14', 'nvcfg': '/dev/sdc13',
           'protect1': '/dev/sdc18', 'protect2': '/dev/sdc19'}
BOOT = Path('/proc/sys/kernel/random/boot_id')
OWNER = 0


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hash_device(path):
    hasher = hashlib.sha256()
    with open(path, 'rb', buffering=0) as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
    return hasher.hexdigest()


def parameter(module, name, root=Path('/')):
    return (root / 'sys/module' / module / 'parameters' / name).read_text().strip()


def bus(*arguments, run=subprocess.run):
    result = run(['busctl', '--system', '--json=short', *arguments], capture_output=True, text=True)
    require(result.returncode == 0, 'D-Bus call failed: ' + result.stderr.strip())
    return json.loads(result.stdout)


def unwrap(value):
    if isinstance(value, dict) and set(value) == {'type', 'data'}:
        return unwrap(value['data'])
    if isinstance(value, dict):
        return {key: unwrap(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    return value


def status(run=subprocess.run):
    return unwrap(bus('call', MANAGER, MODEM, API, 'GetStatus', run=run)['data'][0])


def modem_property(suffix, name, run=subprocess.run):
    return unwrap(bus('get-property', MANAGER, MODEM, MANAGER + '.Modem' + suffix, name, run=run)['data'])


def identity(root):
    tokens = (root / 'proc/cmdline').read_text().split()
    serials = [item.split('=', 1)[1] for item in tokens
               if item.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    require(serials == [SERIAL], 'wrong handset identity')
    require(tokens.count('pecm30.radio=1') == 1, 'radio boot policy missing')


def readiness(root, run=subprocess.run):
    identity(root)
    for name, expected in (('md_exceptions', '0'), ('svc_irq_fault', '0'), ('svc_pm_fault', '0'),
                           ('at_tty_tx_fault', '0'), ('fs_write_inplace', '0'), ('ims_stop_stage', '0'),
                           ('ims_stop_error', '0'), ('rpc_lhif_requests', '0'), ('ccism_hs2_seen', 'Y'),
                           ('svc_irq_active', 'Y'), ('speech_port', 'Y'), ('ims_speech_state', 'claimed-idle')):
        require(parameter(LOADER, name, root) == expected, 'loader not ready: ' + name)
    require(not list((root / 'sys/class/net').glob('ccmni*')), 'ordinary cellular data interface present')
    namespaces = root / 'run/netns'
    require(not namespaces.exists() or not list(namespaces.iterdir()), 'private namespace left behind')
    for group in ('ims-notification', 'ims-control', 'apn'):
        for name in ('lease', 'lease.next'):
            require(not os.path.lexists(root / 'run' / ('pecm30-' + group) / name), 'unreleased lease')
    state = status(run)
    require(state['configuration-control']['mode'] == 'passive', 'IMS control already active')
    require(state['speech-audio']['cold-platform']['state'] == 'claimed-idle', 'speech platform not idle')
    require(modem_property('', 'State', run) == 8, 'modem not enabled')
    access = modem_property('', 'AccessTechnologies', run)
    require(access in ACCESS, 'not camped on LTE or NR: ' + str(access))
    require(modem_property('.Modem3gpp', 'RegistrationState', run) == 1, 'not registered at home')
    require(modem_property('.Modem3gpp', 'PacketServiceState', run) == 2, 'packet service not attached')
    require(modem_property('', 'Bearers', run) == [] and modem_property('.Voice', 'Calls', run) == [], 'modem busy')
    return dict(access=access)


def record_baseline(root, boot, reason, devices=None):
    target = root / BASELINE.relative_to('/')
    partitions = {}
    for name, device in sorted((devices or DEVICES).items()):
        require(int((root / 'sys/class/block' / Path(device).name / 'ro').read_text()) == 1,
                'NV block not read-only: ' + name)
        partitions[name] = dict(device=device, sha256=hash_device(device), block_ro=1)
    changed, rotated = [], False
    if target.exists():
        require(stat.S_IMODE(target.stat().st_mode) == 0o600 and target.stat().st_uid == OWNER, 'untrusted baseline')
        prior = json.loads(target.read_text())
        changed = sorted(name for name in partitions
                         if prior.get('partitions', {}).get(name, {}).get('sha256') != partitions[name]['sha256'])
        if prior.get('boot') == boot:
            require(not changed, 'original NV changed inside this boot: ' + ','.join(changed))
            return dict(boot=boot, reused=True, changed=[])
        os.replace(target, target.with_name(target.name + '.previous'))
        rotated = True
    record = dict(schema='pecm30-ims-native-nv-baseline-v1', serial=SERIAL, boot=boot,
                  recorded_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), reason=reason,
                  linux_block_read_only=1, partitions=partitions, changed=changed, boot_automatic=True)
    with target.open('x') as output:
        json.dump(record, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    target.chmod(0o600)
    return dict(boot=boot, reused=False, rotated=rotated, changed=changed,
                baseline_sha256=hashlib.sha256(target.read_bytes()).hexdigest())


def wait_ready(root, seconds, run=subprocess.run, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + seconds
    last = None
    while True:
        try:
            return readiness(root, run)
        except (ValueError, OSError, KeyError) as error:
            reason = str(error)
            if reason != last:
                print(json.dumps(dict(waiting=reason), sort_keys=True))
                last = reason
            if clock() >= deadline:
                raise
            sleep(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--wait', type=int, default=420)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    os.umask(0o077)
    boot = BOOT.read_text().strip()
    if options.check:
        ready = wait_ready(Path('/'), options.wait)
        print(json.dumps(ready, sort_keys=True))
        return
    evidence = EVIDENCE / boot
    require(not os.path.lexists(evidence), 'already attempted in this boot')
    evidence.mkdir(mode=0o700, parents=True)
    evidence.chmod(0o700)
    receipt = dict(schema='pecm30-ims-boot-register-v1', boot=boot, serial=SERIAL,
                   started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    try:
        receipt['ready'] = wait_ready(Path('/'), options.wait)
        receipt['baseline'] = record_baseline(Path('/'), boot, 'automatic boot baseline before IMS registration')
        result = subprocess.run(['/usr/bin/python3', '-IB', str(NATIVE), '--boot', boot],
                                capture_output=True, text=True, timeout=1800,
                                env={'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'})
        receipt['register'] = dict(returncode=result.returncode, stdout=result.stdout.strip(),
                                   stderr=result.stderr.strip()[-4000:])
        require(result.returncode == 0, 'native registration failed')
        state = status()
        control = state['configuration-control']
        require(state['registered'] is True and control['mode'] == 'registered', 'IMS not registered after handover')
        receipt['registered'] = True
        receipt['services'] = control['active-services']
        receipt['access_technologies'] = modem_property('', 'AccessTechnologies')
    except Exception as error:  # evidence is written for every failure mode
        receipt['registered'] = False
        receipt['error'] = type(error).__name__ + ': ' + str(error)
    receipt['finished_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    path = evidence / 'receipt.json'
    with path.open('x') as output:
        json.dump(receipt, output, indent=2, sort_keys=True, default=str)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    path.chmod(0o600)
    print(json.dumps({key: receipt[key] for key in ('boot', 'registered', 'services', 'error')
                      if key in receipt}, sort_keys=True))
    raise SystemExit(0 if receipt['registered'] else 1)


if __name__ == '__main__':
    main()
