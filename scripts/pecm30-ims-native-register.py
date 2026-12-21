#!/usr/bin/python3 -IB
"""One-shot native IMS registration through the pinned private helper and the MM D-Bus API.

Diagnostic entry used when the pinned Python harness cannot run because the archived NV
baseline no longer matches (a vendor Android boot rewrote nvdata/nvcfg/protect1/protect2).
It performs its own preflight, keeps temporary receipts, and never stops or resets anything.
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
MASKED = 'b1ce66a2-02b1-4991-84ef-d06df5a58ee9'
STAGE = Path('/var/lib/pecm30-ims-speech-a7585fc8')
HELPER = STAGE / 'delta-v1/isolated/pecm30-ims-private.py'
HELPER_SHA = 'ba84193d729255902636e62ab61a7061e7014e5e4abadde07ca8e65e09f9ee70'
MODULE_SHA = 'bb8b8c89e1c91a04d81e432240d24c8d43380a7d31e22b578a3b4decc2699941'
PROFILE = 'volte-sms'
ACCESS = (16384, 32768, 49152)  # LTE, NR, LTE+NR
MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
API = MANAGER + '.Modem.Pecm30.Ims'
LOADER = 'pecm30_md_loader'
PLUGIN = Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')
BASELINE = Path('/var/lib/pecm30-ims-native-baseline.json')
BOOT = Path('/proc/sys/kernel/random/boot_id')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parameter(module, name):
    return Path('/sys/module', module, 'parameters', name).read_text().strip()


def hash_device(path):
    hasher, total = hashlib.sha256(), 0
    with open(path, 'rb', buffering=0) as stream:
        while block := stream.read(1024 * 1024):
            hasher.update(block)
            total += len(block)
    return hasher.hexdigest(), total


def process(name):
    pid = subprocess.run(['pgrep', '-o', name], capture_output=True, text=True, check=True).stdout.strip()
    stat = Path('/proc', pid, 'stat').read_text().rsplit(')', 1)[1].split()
    return int(pid), int(stat[19])


def bus(*arguments):
    result = subprocess.run(['busctl', '--system', '--json=short', *arguments], capture_output=True, text=True)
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


def status():
    return unwrap(bus('call', MANAGER, MODEM, API, 'GetStatus')['data'][0])


def modem_property(suffix, name):
    return unwrap(bus('get-property', MANAGER, MODEM, MANAGER + '.Modem' + suffix, name))


def baseline(path):
    require(stat.S_IMODE(path.stat().st_mode) == 0o600 and path.stat().st_uid == 0, 'untrusted NV baseline')
    record = json.loads(path.read_text())
    require(record['serial'] == SERIAL and len(record['partitions']) == 5, 'wrong NV baseline')
    return [(name, entry['device'], entry['sha256']) for name, entry in sorted(record['partitions'].items())]


def preflight(boot, path):
    require(boot != MASKED and BOOT.read_text().strip() == boot, 'wrong boot')
    serials = [item.split('=', 1)[1] for item in Path('/proc/cmdline').read_text().split()
               if item.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    require(serials == [SERIAL], 'wrong handset identity')
    require(digest(HELPER) == HELPER_SHA, 'helper changed')
    require(digest(HELPER.with_name('pecm30-dpmaif.ko')) == MODULE_SHA, 'private DMA module changed')
    observed_nv = {}
    for name, device, expected in baseline(path):
        observed, total = hash_device(device)
        require(observed == expected, 'original NV hash differs: ' + name)
        require(total > 0, 'empty NV block')
        observed_nv[name] = dict(device=device, sha256=observed)
        require(int(Path('/sys/class/block', Path(device).name, 'ro').read_text()) == 1, 'NV block not read-only')
    for group in ('ims-notification', 'ims-control', 'apn'):
        for name in ('lease', 'lease.next'):
            require(not os.path.lexists(Path('/run/pecm30-' + group, name)), 'unreleased lease')
    for name, expected in (('md_exceptions', '0'), ('svc_irq_fault', '0'), ('svc_pm_fault', '0'),
                           ('at_tty_tx_fault', '0'), ('fs_write_inplace', '0'), ('ims_stop_stage', '0'),
                           ('ims_stop_error', '0'), ('rpc_lhif_requests', '0'), ('ccism_hs2_seen', 'Y'),
                           ('svc_irq_active', 'Y'), ('speech_port', 'Y'), ('ims_speech_state', 'claimed-idle')):
        require(parameter(LOADER, name) == expected, 'loader not ready: ' + name)
    require(not list(Path('/sys/class/net').glob('ccmni*')), 'ordinary cellular data owner present')
    namespaces = Path('/run/netns')
    require(not namespaces.exists() or not list(namespaces.iterdir()), 'namespace left behind')
    pid, start = process('ModemManager')
    require(modem_property('', 'State') == 8, 'modem not enabled')
    access = modem_property('', 'AccessTechnologies')
    require(access in ACCESS, 'not camped on LTE or NR: ' + str(access))
    require(modem_property('.Modem3gpp', 'RegistrationState') == 1, 'not registered')
    require(modem_property('.Modem3gpp', 'PacketServiceState') == 2, 'packet service not attached')
    require(modem_property('', 'Bearers') == [] and modem_property('.Voice', 'Calls') == [], 'busy modem')
    require(status()['configuration-control']['mode'] == 'passive', 'control already active')
    return dict(boot=boot, manager=[pid, start], plugin=digest(PLUGIN), nv=observed_nv,
                nv_baseline=digest(path), access_technologies=access)


def serve(context, evidence):
    unit = 'pecm30-ims-admission-' + context['boot'] + '.service'
    argv = ['/usr/bin/python3', '-IB', str(HELPER), '--serve-speech-handoff-prefix-once', context['boot'],
            *map(str, context['manager']), context['plugin']]
    events = Path('/var/lib', 'pecm30-ims-private-' + context['boot'], 'events.jsonl')
    subprocess.run(['systemd-run', '--quiet', '--unit=' + unit, '-p', 'Type=exec', '-p', 'Restart=no',
                    '-p', 'UMask=0077', '-p', 'LimitCORE=0', '/usr/bin/env', '-i',
                    'PATH=/usr/bin:/usr/sbin', 'LC_ALL=C', *argv], check=True)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if events.exists():
            first = events.read_bytes().split(b'\n', 1)[0]
            if first:
                row = json.loads(first)
                require(row.get('phase') == 'listening', 'helper did not listen')
                return unit, argv, row
        time.sleep(0.2)
    raise TimeoutError('helper did not start')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--baseline', type=Path, default=BASELINE)
    options = parser.parse_args()
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'use isolated root')
    os.umask(0o077)
    context = preflight(options.boot, options.baseline)
    evidence = Path('/var/lib', 'pecm30-ims-native-' + options.boot)
    require(not os.path.lexists(evidence), 'already attempted in this boot')
    evidence.mkdir(mode=0o700)
    (evidence / 'before.json').write_text(json.dumps(context, indent=2, sort_keys=True) + '\n')
    unit, argv, first = serve(context, evidence)
    (evidence / 'helper.json').write_text(json.dumps(dict(unit=unit, argv=argv, first=first),
                                                     indent=2, sort_keys=True) + '\n')
    (evidence / 'start-request.json').write_text(json.dumps(status(), indent=2, sort_keys=True) + '\n')
    after = unwrap(bus('call', MANAGER, MODEM, API, 'Start', 's', PROFILE)['data'][0])
    (evidence / 'started.json').write_text(json.dumps(after, indent=2, sort_keys=True) + '\n')
    control = after['configuration-control']
    require(after['registered'] is True and control['mode'] == 'registered', 'IMS not registered')
    require(control['active-services'] == 5 and control['requested-services'] == 5, 'unexpected service set')
    report = after['registration-reports']
    require(report['EIREG']['observed'] is True and report['EIREG']['registration-state'] == 1, 'no EIREG registration')
    print(json.dumps(dict(boot=context['boot'], registered=True, active_services=control['active-services'],
                          rat=report['EIREG']['rat'], access=report['EIREG']['reported-access-hint'],
                          engine=after.get('engine'), voice=after.get('voice-available'),
                          sms=after.get('sms-available'), profile=PROFILE, evidence=str(evidence)),
                     sort_keys=True, default=str))


if __name__ == '__main__':
    main()
