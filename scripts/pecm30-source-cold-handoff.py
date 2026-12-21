#!/usr/bin/env python3
"""One generation-5 ordered resource release and verified fastboot handoff for the managed boot bundle."""

import argparse
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import struct
import time
import uuid


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
TOOLS = Path('/var/lib/pecm30-source-coldboot-20261210/tools-v1')
EVIDENCE = TOOLS.parent / ('handoff-' + BOOT_ID)
RADIO = Path('/var/lib/pecm30-radio-startup')
MANIFEST_HASH = '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331'
IMAGE_HASH = 'fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37'
TRANSACTION = Path('/var/lib/pecm30-source-startup-20261210/staging-v3/pecm30-source-startup-transaction.py')
TRANSACTION_HASH = 'a151249a128e2c955c7240419dd66551cc86b68a0461ad650839cff8ed047117'
CONTRACT = Path('/var/lib/pecm30-creg-state-20261210/managed-source-generation5-v1/pecm30-managed-source-once.py')
CONTRACT_HASH = '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd'
SOURCE = Path('/var/lib/pecm30-creg-state-20261210/source-request-v1/pecm30-source-clock-once.py')
SOURCE_HASH = '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e'
CORE = Path('/var/lib/pecm30-creg-state-20261210/package-v1/pecm30-md-recovery-once.py')
CORE_HASH = 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029'
COMMIT = Path('/var/lib/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py')
COMMIT_HASH = 'd92910c875a042ef027574f81be9b52834b72ba81684ff009ebc309865a430ab'
HANDOFF = Path('/var/lib/pecm30-lte-reference-20261209/pecm30-fastboot-handoff-primary-ack.ko')
HANDOFF_HASH = '419ad3f6095bc317962c300fdb1990edab2909e7de810bab9f4969475a8d37cf'
STOP_HASH = '5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('reviewed cold-handoff dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def save(path, value):
    with path.open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def verify_host(nonce, radio):
    path = TOOLS / 'host-ready.json'
    radio.protected(path)
    record = json.loads(path.read_text())
    if (str(uuid.UUID(nonce)) != nonce or record['nonce'] != nonce or record['boot_id'] != BOOT_ID or
            record['serial'] != radio.SERIAL or record['image_sha256'] != IMAGE_HASH or
            not 0 <= time.monotonic_ns() - record['device_monotonic_ns'] <= 90_000_000_000):
        raise ValueError('fresh, matching host boot watcher receipt is absent')


def nonrst2():
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with mmap.mmap(descriptor.fileno(), 4096, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ,
                       offset=0x10007000) as region:
            return struct.unpack_from('<I', region, 0x24)[0]


def hardware():
    transaction = load('source_cold_current_software', TRANSACTION, TRANSACTION_HASH)
    old, radio, exchange, policy = transaction.assets()
    source = load('source_cold_resource_contract', SOURCE, SOURCE_HASH)
    core = load('source_cold_resource_primitives', CORE, CORE_HASH)
    contract = load('source_cold_ordered_release', CONTRACT, CONTRACT_HASH)
    commit = load('source_cold_verified_reset_commit', COMMIT, COMMIT_HASH)
    if contract.INITIAL_GENERATION != 4:
        raise ValueError('frozen release contract no longer explicitly admits generation5')
    contract.BASE, contract.EVIDENCE = TOOLS, EVIDENCE
    commit.BOOT_ID, commit.EVIDENCE = BOOT_ID, EVIDENCE

    class Device(core.Hardware):
        def __init__(self):
            self.radio = radio
            self.startup = radio.load_startup(RADIO)

        def policy(self):
            if self.radio.identity() != BOOT_ID or transaction.digest(RADIO / 'bundle.json') != MANIFEST_HASH:
                raise ValueError('cold-handoff target or installed software changed')
            self.radio.verify_bundle()
            self.radio.data_guard()
            if (self.read('/sys/devices/system/cpu/online') != '0-7' or '[none]' not in self.read('/sys/power/pm_test') or
                    self.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
                    self.read('/sys/power/suspend_stats/success') != '22' or self.read('/sys/power/suspend_stats/fail') != '0'):
                raise ValueError('another CPU, PM or RTC owner changed the predecessor')
            for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
                if self.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
                    raise ValueError('automatic sleep policy changed')
            routes = json.loads(self.command(['ip', '-j', 'route', 'show', 'default']))
            if not routes or any(route.get('dev') != 'wlan0' for route in routes):
                raise ValueError('WLAN must remain the only default route')

        def stop_control(self, phase):
            pid = self.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
            if pid != '185272':
                raise ValueError('cold handoff no longer owns the original MM process')
            self.command(['systemctl', 'stop', 'ModemManager'], timeout=40)
            journal = self.command(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
            (EVIDENCE / 'MM-native-stop.log').write_text(journal + '\n')
            requested = journal.rfind('native EREG lease requested original mode 0 target 5')
            restored = journal.rfind('native EREG original mode 0 restored on network DLCI3')
            if requested < 0 or restored <= requested or Path('/run/pecm30-ereg/lease').exists():
                raise ValueError('native EREG0 restoration is unproved; no hardware teardown')
            self.command(['systemctl', 'stop', 'pecm30-gsm-mux'], timeout=40)
            self.quiescent()

    device = Device()
    return transaction, source, core, contract, commit, device


def verify_released(source, contract, device):
    snapshot = device.snapshot()
    contract.verify_idle(snapshot['owner'], source, snapshot['registers'])
    if (snapshot['owner']['generation'] != '5' or snapshot['owner']['released_generation'] != '5' or
            snapshot['owner']['fault_events'] != '0' or
            snapshot['owner']['source_requests_on'] != snapshot['owner']['source_requests_off']):
        raise ValueError('original generation5 was not completely cold released')
    return snapshot


def preflight(transaction, source, core, contract, commit, device):
    device.policy()
    if EVIDENCE.exists():
        raise FileExistsError('source cold handoff was already attempted')
    old, radio, exchange, policy = transaction.assets()
    radio.protected(transaction.EVIDENCE / 'accepted')
    radio.protected(transaction.EVIDENCE / 'before.json')
    installed_before = json.loads((transaction.EVIDENCE / 'before.json').read_text())
    before = transaction.native_state(old, radio, policy)
    transaction.require_continuity(before, installed_before)
    if (before['native']['owner']['generation'] != '5' or before['native']['PM']['svc_pm_attempts'] != '5' or
            before['native']['stats']['success'] != '22'):
        raise ValueError('actual source-managed generation5/PM5 predecessor is unproved')
    device.radio.protected(TOOLS / 'pins.json')
    pins = json.loads((TOOLS / 'pins.json').read_text())
    if set(pins) != {'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko'}:
        raise ValueError('cold-handoff tools inventory changed')
    for name, expected in pins.items():
        device.radio.protected(TOOLS / name)
        if transaction.digest(TOOLS / name) != expected:
            raise ValueError('cold-handoff tool changed')
    if transaction.digest(Path(__file__)) != pins['pecm30-source-cold-handoff.py'] or pins['pecm30-scp-stop.ko'] != STOP_HASH:
        raise ValueError('unreviewed cold-handoff controller or stop helper')
    device.radio.protected(HANDOFF)
    if transaction.digest(HANDOFF) != HANDOFF_HASH:
        raise ValueError('reviewed RTC handoff helper changed')
    for path in (HANDOFF, TOOLS / 'pecm30-scp-stop.ko'):
        if device.command(['modinfo', '-F', 'vermagic', str(path)]).split()[0] != os.uname().release:
            raise ValueError('cold-handoff helper kernel mismatch')
    device.absent('pecm30_dpmaif', 'pecm30_scp_probe', 'pecm30_scp_stop', 'pecm30_fastboot_handoff', 'pecm30_md_source_probe')
    if Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('another MM runtime mask owner exists')
    device.startup.validate_reserved_memory()
    device.startup.BROM.verify_tee()
    device.startup.scp_logger_status()
    device.startup.scp_sensor_event_status()
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        mount = Path('/mnt') / partition
        fields = device.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(mount)]).split()
        if (len(fields) != 2 or mount.is_symlink() or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition) or
                'ro' not in fields[1].split(',') or not set(fields[1].split(',')) & {'noload', 'norecovery'}):
            raise ValueError('NV mounts must remain the original ro,noload partitions')
    if device.command(['mmcli', '-m', '0', '--voice-list-calls']) != 'No calls were found':
        raise ValueError('active call owner exists')
    marker = nonrst2()
    if marker & 0xe:
        raise ValueError('conflicting watchdog boot-mode request')
    return before, marker


def run(execute=False, nonce=None):
    transaction, source, core, contract, commit, device = hardware()
    with transaction.power_lock(device.radio):
        before, marker = preflight(transaction, source, core, contract, commit, device)
        if not execute:
            return {'state': 'source-generation5-ordered-cold-handoff-preflight-passed', 'reset_sent': False}
        verify_host(nonce, device.radio)
        EVIDENCE.mkdir(mode=0o700)
        save(EVIDENCE / 'before.json', before)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-once-no-retry', 'completed': [],
                  'data_enabled': False, 'partitions_written': False, 'owner_reloaded': False}

        def step(name, action):
            device.policy()
            save(EVIDENCE / (name + '-attempt.json'), {'action': name, 'retry': False})
            action()
            save(EVIDENCE / (name + '-done.json'), {'action': name})
            result['completed'].append(name)

        try:
            contract.stop_release(source, device, step, 'handoff', allow_fault=False)
            released = verify_released(source, contract, device)
            save(EVIDENCE / 'released-generation5.json', released)
            step('prepare-RTC-fastboot-marker', lambda: device.command(['insmod', str(HANDOFF), 'prepare=1']))
            parameters = Path('/sys/module/pecm30_fastboot_handoff/parameters')
            result['handoff'] = {name: (parameters / name).read_text().strip()
                                 for name in ('scp_stopped', 'marked', 'pdn1_before', 'pdn1_after')}
            if (result['handoff']['scp_stopped'] != 'Y' or result['handoff']['marked'] != 'Y' or
                    int(result['handoff']['pdn1_after']) != int(result['handoff']['pdn1_before']) | 0x2000):
                raise ValueError('RTC fastboot marker and both SCP reset acknowledgments are unproved')
            verify_released(source, contract, device)
            verify_host(nonce, device.radio)
            observer = type('ReleasedObserver', (), {
                'snapshot': staticmethod(device.registers),
                'verify_off': staticmethod(lambda registers: verify_released(source, contract, device))})()
            result['state'] = 'generation5-cold-released-RTC-ready-before-one-reset'
            commit.commit_reset(device.radio, observer, marker, result)
            return result
        except BaseException as error:
            result.update(state='failed-no-reset-or-source-retry', error=str(error))
            raise
        finally:
            if not (EVIDENCE / 'result.json').exists():
                save(EVIDENCE / 'result.json', result)
            elif result['state'] == 'failed-no-reset-or-source-retry':
                save(EVIDENCE / 'failure.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--host-nonce')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'reset_sent': False}))
        return
    if arguments.expect_boot_id != BOOT_ID or arguments.execute and not arguments.host_nonce:
        parser.error('the exact predecessor boot and an executing host watcher nonce are required')
    print(json.dumps(run(arguments.execute, arguments.host_nonce), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
