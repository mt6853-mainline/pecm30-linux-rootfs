#!/usr/bin/env python3
"""One exact-serial fastboot temporary boot after the separately verified ordered cold handoff."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
SERIAL = 'PECM30TEST000001'
OLD_BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
IMAGE = ROOT / 'out/pecm30-radio-startup-20261210/boot-rootfs-radio-auto.img'
IMAGE_HASH = 'fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37'
MANIFEST_HASH = '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331'
RELEASE = '7.3.0-00055-g3eb8974ab7f6-dirty'
TARGET = 'alarm@192.0.2.159'
TOOLS = '/var/lib/pecm30-source-coldboot-20261210/tools-v1'
UNIT = 'pecm30-source-cold-handoff-v1-5521'
EVIDENCE = ROOT / 'artifacts/pecm30-md-recovery-20261210/source-coldboot-host-v1'
PROBE = r'''
import hashlib,importlib.util,json,os,subprocess
from pathlib import Path
base=Path('/var/lib/pecm30-radio-startup')
manifest=hashlib.sha256((base/'bundle.json').read_bytes()).hexdigest()
if manifest!='72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331':
    raise ValueError('unexpected installed managed-source software')
specification=importlib.util.spec_from_file_location('fresh_source_boot_radio',base/'pecm30-radio-boot.py')
radio=importlib.util.module_from_spec(specification)
specification.loader.exec_module(radio)
boot=radio.identity()
radio.verify_bundle()
radio.data_guard()
result={'boot_id':boot,'manifest_sha256':manifest,'kernel_release':os.uname().release,'services':{}}
for unit in ('pecm30-radio-start','pecm30-radio-ready','ModemManager','pecm30-gsm-mux'):
    result['services'][unit]=dict(line.split('=',1) for line in radio.command(
        ['systemctl','show',unit,'-p','ActiveState','-p','SubState','-p','MainPID','-p','NRestarts','-p','ExecMainStatus']).splitlines())
for name,path in (('kernel',base/'runs'/boot/'kernel.json'),('registered',base/'runs'/boot/'registered.json'),
                  ('brom',base/'assets/runs'/boot/'brom.json')):
    result[name]=json.loads(path.read_text()) if path.exists() else None
try:
    result['source']=radio.load_startup().SOURCE_POLICY.observe('online-idle')
except (OSError,ValueError,TimeoutError) as error:
    result['source_error']=str(error)
try:
    result['modem']=json.loads(radio.command(['mmcli','-m','0','-J']))['modem']
except subprocess.SubprocessError as error:
    result['modem_error']=str(error)
result['stats']={path.name:path.read_text().strip() for path in Path('/sys/power/suspend_stats').iterdir()}
parameters=Path('/sys/module/pecm30_md_loader/parameters')
result['PM']={name:(parameters/name).read_text().strip() if (parameters/name).exists() else None for name in
              ('svc_pm_attempts','svc_pm_refused','svc_pm_suspends','svc_pm_resumes','svc_pm_noirq_count','ccism_scp_supported')}
result['routes']=json.loads(radio.command(['ip','-j','route','show','default']))
result['CPUs']=Path('/sys/devices/system/cpu/online').read_text().strip()
result['RTC']=Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip()
result['pm_test']=Path('/sys/power/pm_test').read_text().strip()
print(json.dumps(result,sort_keys=True))
'''


def command(arguments, timeout=15, payload=None):
    return subprocess.run(arguments, input=payload, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def ssh(arguments, timeout=15, payload=None):
    return command(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=4', TARGET, arguments], timeout, payload)


def save(name, value):
    with (EVIDENCE / name).open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def image_guard():
    if hashlib.sha256(IMAGE.read_bytes()).hexdigest() != IMAGE_HASH:
        raise ValueError('previously verified opt-in boot image changed')


def usb_guard(root=Path('/sys/bus/usb/devices')):
    matches = [str(path.parent) for path in root.glob('*/serial') if path.read_text().strip() == SERIAL]
    if len(matches) != 1:
        raise ValueError('exactly one physical USB device with the fixed target serial is required')
    return matches[0]


def fastboot_identity(output):
    matches = re.findall(r'(?:^|\n)(?:\(bootloader\)\s*)?serialno:\s*(\S+)', output)
    if matches != [SERIAL]:
        raise ValueError('fastboot getvar did not confirm the exact target serial')


def verify_ready(record):
    if (record['boot_id'] == OLD_BOOT or str(uuid.UUID(record['boot_id'])) != record['boot_id'] or
            record['manifest_sha256'] != MANIFEST_HASH or record['kernel_release'] != RELEASE):
        raise ValueError('a distinct new boot on the exact managed-source software is required')
    if set(record['services']) != {'pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'}:
        raise ValueError('the complete new automatic service chain is required')
    for unit, fields in record['services'].items():
        if fields['ActiveState'] != 'active' or fields['NRestarts'] != '0' or fields['ExecMainStatus'] != '0':
            raise ValueError('new automatic startup or native service is not accepted')
        if unit in ('pecm30-radio-start', 'pecm30-radio-ready') and fields['MainPID'] != '0':
            raise ValueError('new automatic startup is still running')
        if unit in ('ModemManager', 'pecm30-gsm-mux') and fields['MainPID'] == '0':
            raise ValueError('new native modem owner is absent')
    if (record['kernel']['boot_id'] != record['boot_id'] or
            record['kernel']['state'] != 'kernel-and-native-module-ready-not-registered' or
            record['kernel']['kernel']['state'] != 'HS2-and-AT-verified-not-registered' or
            record['registered']['boot_id'] != record['boot_id'] or
            record['registered']['state'] != 'automatic-boot-registered-no-data' or
            record['brom']['snapshot_valid'] is not True or record['brom']['brom_ready'] is not True):
        raise ValueError('real new BROM, HS2, startup AT and automatic registration evidence is absent')
    source = record['source']
    if (source['owner']['generation'] != '1' or source['owner']['released_generation'] != '0' or
            source['owner']['source_requests_on'] != source['owner']['source_requests_off'] or
            int(source['owner']['source_requests_on']) <= 0 or
            any(source['owner'][name] != value for name, value in {'fault_events': '0', 'source_error': '0',
                'source_pending': 'N', 'source_users': '0', 'source_awake': 'N', 'refcnt': '2',
                'clock_enables': '4095', 'rail_enables': '3'}.items()) or
            source['MD']['md_src_lock_en'] != '1' or source['SPM_source'] & 1):
        raise ValueError('fresh generation1 source-managed and physically idle boot is unproved')
    generic, network = record['modem']['generic'], record['modem']['3gpp']
    if (generic['state'] != 'registered' or generic['bearers'] or generic['signal-quality']['recent'] != 'yes' or
            int(generic['signal-quality']['value']) <= 0 or
            generic['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
            not set(generic['access-technologies']) & {'lte', '5gnr'} or
            network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
        raise ValueError('fresh automatic LTE/NR registration and signal are unproved')
    if (record['stats']['success'] != '0' or record['stats']['fail'] != '0' or
            any(value != '0' for name, value in record['PM'].items() if name != 'ccism_scp_supported') or
            record['PM']['ccism_scp_supported'] != 'N' or not record['routes'] or
            any(route.get('dev') != 'wlan0' for route in record['routes']) or record['CPUs'] != '0-7' or
            record['RTC'] not in ('', '0') or '[none]' not in record['pm_test']):
        raise ValueError('new PM epoch, stock CCISM or no-data policy changed')


def run():
    image_guard()
    usb_path = usb_guard()
    if EVIDENCE.exists():
        raise FileExistsError('host source cold-boot campaign was already attempted')
    EVIDENCE.mkdir(mode=0o700)
    save('host-before.json', {'serial': SERIAL, 'USB': usb_path, 'image_sha256': IMAGE_HASH, 'old_boot': OLD_BOOT})
    preflight = ssh('sudo -n python ' + TOOLS + '/pecm30-source-cold-handoff.py --preflight-only --expect-boot-id ' + OLD_BOOT, timeout=40)
    save('device-preflight.json', vars(preflight))
    if preflight.returncode:
        raise ValueError('device ordered-cold-handoff preflight failed')
    nonce = str(uuid.uuid4())
    receipt = {'nonce': nonce, 'boot_id': OLD_BOOT, 'serial': SERIAL, 'image_sha256': IMAGE_HASH}
    payload = ('import json,os,time\nfrom pathlib import Path\nos.umask(0o077)\nrecord=' + repr(receipt) + '\n'
               "record['device_monotonic_ns']=time.monotonic_ns()\n"
               "with Path('" + TOOLS + "/host-ready.json').open('x') as output: json.dump(record,output)\n")
    armed = ssh('sudo -n python -', payload=payload)
    save('watcher-armed.json', vars(armed))
    if armed.returncode:
        raise ValueError('fresh host watcher receipt was not committed')
    image_guard()
    usb_guard()
    save('handoff-launch-attempt.json', {'unit': UNIT, 'nonce': nonce, 'retry': False})
    try:
        launched = ssh('sudo -n systemd-run --unit=' + UNIT + ' --property=Type=exec /usr/bin/python ' + TOOLS +
                       '/pecm30-source-cold-handoff.py --execute --expect-boot-id ' + OLD_BOOT + ' --host-nonce ' + nonce)
        save('handoff-launch-result.json', vars(launched))
        if launched.returncode:
            print('Handoff launch observation failed; monitoring without relaunch.', flush=True)
    except subprocess.TimeoutExpired:
        save('handoff-launch-uncertain.json', {'retry': False})
    print('Ordered handoff launched once; waiting for exact-serial fastboot.', flush=True)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        listing = command(['fastboot', 'devices'], timeout=6)
        if any(line.split() == [SERIAL, 'fastboot'] for line in listing.stdout.splitlines()):
            identity = command(['fastboot', '-s', SERIAL, 'getvar', 'serialno'])
            save('fastboot-identity.json', vars(identity))
            if identity.returncode:
                raise ValueError('target fastboot identity query failed')
            fastboot_identity(identity.stdout + identity.stderr)
            userspace = command(['fastboot', '-s', SERIAL, 'getvar', 'is-userspace'])
            save('fastboot-userspace.json', vars(userspace))
            if 'is-userspace: yes' in userspace.stdout + userspace.stderr:
                raise ValueError('unexpected fastbootd; no second reset or fallback attempted')
            image_guard()
            save('temporary-boot-attempt.json', {'serial': SERIAL, 'image_sha256': IMAGE_HASH, 'flash': False, 'retry': False})
            try:
                booted = command(['fastboot', '-s', SERIAL, 'boot', str(IMAGE)], timeout=120)
                save('temporary-boot-result.json', vars(booted))
            except subprocess.TimeoutExpired:
                save('temporary-boot-uncertain.json', {'retry': False})
            break
        time.sleep(2)
    else:
        raise TimeoutError('target did not appear in exact-serial fastboot; do not repeat reset')
    print('Temporary boot requested once; waiting for the new automatic radio startup.', flush=True)
    deadline, sample = time.monotonic() + 900, 0
    while time.monotonic() < deadline:
        try:
            result = ssh('sudo -n python -', timeout=30, payload=PROBE)
            save('new-boot-observation-' + str(sample) + '.json', vars(result))
            sample += 1
            if result.returncode == 0:
                record = json.loads(result.stdout)
                if record.get('boot_id') != OLD_BOOT and any(
                        fields.get('ActiveState') == 'failed' and fields.get('MainPID') == '0'
                        for name, fields in record.get('services', {}).items()
                        if name in ('pecm30-radio-start', 'pecm30-radio-ready')):
                    save('new-boot-rejected.json', record)
                    raise RuntimeError('new automatic radio startup is terminally failed; no retry')
                try:
                    verify_ready(record)
                except (KeyError, TypeError, ValueError):
                    pass
                else:
                    save('new-boot-accepted.json', record)
                    outcome = {'state': 'new-managed-source-cold-boot-and-automatic-native-registration-verified',
                               'old_boot_id': OLD_BOOT, 'new_boot_id': record['boot_id'], 'image_sha256': IMAGE_HASH,
                               'manifest_sha256': MANIFEST_HASH, 'system_reset_attempts': 1, 'temporary_boot_attempts': 1,
                               'partitions_flashed': False, 'data_enabled': False}
                    save('result.json', outcome)
                    print(json.dumps(outcome, indent=2), flush=True)
                    return outcome
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        time.sleep(3)
    raise TimeoutError('new managed-source automatic boot was not accepted; no reset or boot retry')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'temporary_boot_sent': False}))
        return
    if arguments.expect_boot_id != OLD_BOOT:
        parser.error('--expect-boot-id must name the actual managed-source predecessor')
    run()


if __name__ == '__main__':
    os.umask(0o077)
    main()
