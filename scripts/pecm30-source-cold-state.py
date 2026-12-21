#!/usr/bin/env python3
"""Observe the actual corrected cold boot with fresh generation1, native owners and PM0."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-radio-startup')
TOOLS = Path('/var/lib/pecm30-source-coldboot-20261210/observe-v1')
MANIFEST_HASH = 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8'
RADIO_HASH = 'ebb3cf5dbacbc995f31226e0bea42f92a0074d55d2de06f23aa91dc5d3e25719'
RECEIPT_HASH = '2e22500fa3cc4bb430309791abd1464449684cb8beae76971b0b6473f7ff4131'
OWNERS = {'ModemManager': ('2896', '4297'), 'pecm30-gsm-mux': ('2867', '4212')}
MODULES = {'pecm30_md_resource_owner': 43663, 'pecm30_md_loader': 44372, 'scp_pwr2': 44041,
           'pecm30_scp_logger': 44253, 'pecm30_scp_sensor_event': 44323, 'n_gsm': 44832}
RECORDS = {'runs/' + BOOT_ID + '/kernel.json': '4ac464c06d63c9c9a71d45855e54fb1803244349fbb77d99f387e5795deca4ab',
           'runs/' + BOOT_ID + '/registered.json': '79a12d2457216ce80e435c01308a53d03bbe24b52e7bae949972bb0a1f55583c',
           'assets/runs/' + BOOT_ID + '/brom.json': 'fce20a44a696a0be25ceb9fb5215f7830b26cc0642ee7d3b88e8af74e91301c5'}
MD = Path('/sys/module/pecm30_md_loader/parameters')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('actual corrected cold-boot dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def save(path, value):
    with path.open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def hardware():
    radio = load('corrected_cold_radio', BASE / 'pecm30-radio-boot.py', RADIO_HASH)
    radio.protected(TOOLS / 'new-boot-accepted.json')
    if digest(TOOLS / 'new-boot-accepted.json') != RECEIPT_HASH:
        raise ValueError('actual host cold-boot witness changed')
    proof = json.loads((TOOLS / 'new-boot-accepted.json').read_text())
    if proof['boot_id'] != BOOT_ID or proof['manifest_sha256'] != MANIFEST_HASH or proof['stats']['success'] != '0':
        raise ValueError('actual corrected cold boot and fresh PM epoch are unproved')
    pm = load('corrected_cold_PM_library', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
              '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    pm.BOOT_ID, pm.MANIFEST_HASH, pm.RADIO_HASH = BOOT_ID, MANIFEST_HASH, RADIO_HASH

    class Device:
        def __init__(self):
            self.radio = radio

        def read(self, path):
            return Path(path).read_text().strip()

        def command(self, arguments, timeout=30):
            return radio.command(arguments, timeout=timeout)

        @contextmanager
        def lock(self):
            directory = Path('/var/lib/pecm30-radio-pm-test-20261210') / BOOT_ID
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            radio.protected(directory)
            descriptor = os.open(directory / 'test.lock', os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'r+b') as output:
                fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield

    device = Device()

    class Reader:
        def guard(self):
            if radio.identity() != BOOT_ID or digest(BASE / 'bundle.json') != MANIFEST_HASH:
                raise ValueError('corrected cold-boot identity changed')
            radio.verify_bundle()
            radio.data_guard()
            for name, expected in RECORDS.items():
                if digest(BASE / name) != expected:
                    raise ValueError('actual corrected cold startup records changed')
            for name, expected in MODULES.items():
                if (Path('/sys/module') / name).stat().st_ino != expected:
                    raise ValueError('actual corrected cold provider incarnation changed')
            for unit, (pid, start) in OWNERS.items():
                for name, expected in (('MainPID', pid), ('NRestarts', '0'), ('ActiveState', 'active')):
                    if device.command(['systemctl', 'show', unit, '-p', name, '--value']) != expected:
                        raise ValueError('actual corrected cold native process changed')
                if Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19] != start:
                    raise ValueError('actual corrected cold process starttime changed')
            for name in pm.COUNTERS:
                if device.read(MD / name) != '0':
                    raise ValueError('unrecorded PM activity after the corrected cold boot')
            if {path.name: device.read(path) for path in Path('/sys/power/suspend_stats').iterdir()} != proof['stats']:
                raise ValueError('actual corrected cold kernel PM epoch changed')
            if (device.read('/sys/devices/system/cpu/online') != '0-7' or
                    '[none]' not in device.read('/sys/power/pm_test') or device.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0') or
                    device.read(MD / 'at_rx_dump') != '0' or device.read('/sys/module/n_gsm/parameters/debug') != '0'):
                raise ValueError('another CPU, PM, RTC or trace owner exists')
            for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
                if device.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
                    raise ValueError('automatic sleep policy changed')
            source = radio.load_startup().SOURCE_POLICY.observe('online-idle')
            if source['owner']['generation'] != '1' or int(source['owner']['source_requests_on']) < 7035:
                raise ValueError('actual corrected cold managed source history changed')
            routes = json.loads(device.command(['ip', '-j', 'route', 'show', 'default']))
            if not routes or any(route.get('dev') != 'wlan0' for route in routes):
                raise ValueError('WLAN must remain the only default route')

        def snapshot(self):
            self.guard()
            source = radio.load_startup().SOURCE_POLICY.observe('online-idle')
            modem = json.loads(device.command(['mmcli', '-m', '0', '-J']))['modem']
            generic, network = modem['generic'], modem['3gpp']
            if (generic['state'] != 'registered' or generic['bearers'] or
                    generic['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
                    generic['signal-quality']['recent'] != 'yes' or int(generic['signal-quality']['value']) <= 0 or
                    not set(generic['access-technologies']) & {'lte', '5gnr'} or
                    network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
                raise ValueError('actual corrected cold automatic registration is absent')
            return {'owner': source['owner'], 'source': source, 'modem': modem,
                    'owners': {unit: {'MainPID': device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']),
                                     'starttime': Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19],
                                     'NRestarts': device.command(['systemctl', 'show', unit, '-p', 'NRestarts', '--value'])}
                               for unit, (pid, start) in OWNERS.items()},
                    'stats': {path.name: device.read(path) for path in Path('/sys/power/suspend_stats').iterdir()},
                    'records': {name: digest(BASE / name) for name in RECORDS},
                    'modules': {name: (Path('/sys/module') / name).stat().st_ino for name in MODULES},
                    'native_progress': {name: int(device.read(MD / name)) for name in ('at_rx_bytes', 'at_tty_tx_sent_bytes')},
                    'actual_new_cold_boot_verified': True, 'new_sleep_requested': False}

    return SimpleNamespace(save=save, digest=digest), device, pm, Reader()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual corrected cold boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
