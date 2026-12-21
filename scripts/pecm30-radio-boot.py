#!/usr/bin/env python3
"""Ordered PECM30 radio boot orchestration; default never accesses hardware."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import time
import uuid


SERIAL = 'PECM30TEST000001'
BASE = Path('/var/lib/pecm30-radio-startup')
ASSET_NAMES = (
    'pecm30-md-loader.ko', 'pecm30-scp-probe.ko', 'pecm30-modem-brom-live.ko', 'scp-pwr2.ko',
    'pecm30-scp-logger.ko', 'pecm30-scp-sensor-event.ko', 'scp-tcm-good.bin', 'scp-dram-full.bin',
    'pecm30-md-runtime-test', 'pecm30-scp-wait.py', 'pecm30-md-stage-start.py',
    'pecm30-modem-lk-stage-status.py', 'pecm30-modem-brom-probe.py',
    'pecm30-modem-lk-read.py', 'pecm30-modem-bootinfo.py', 'pins.json')
INSTALLED_NAMES = (
    '/etc/systemd/system/pecm30-radio-start.service',
    '/etc/systemd/system/pecm30-radio-ready.service',
    '/etc/systemd/system/pecm30-gsm-mux.service',
    '/etc/systemd/system/pecm30-gsm-mux.service.d/20-radio-start.conf',
    '/etc/systemd/system/ModemManager.service.d/20-radio-start.conf',
    '/etc/systemd/system/pecm30-autotest.service',
    '/usr/lib/ModemManager/libmm-plugin-pecm30.so',
    '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py')


def command(arguments, timeout=25):
    return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def identity():
    serials = {token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))}
    if os.geteuid() or serials != {SERIAL}:
        raise ValueError('root on the fixed target is required')
    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError('invalid boot ID')
    return boot_id


def protected(path):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError(f'unprotected radio asset: {component}')


def verify_bundle(base=BASE, installed_root=Path('/')):
    protected(base / 'bundle.json')
    manifest = json.loads((base / 'bundle.json').read_text())
    expected = {'pecm30-radio-boot.py', 'n_gsm.ko', *[f'assets/{name}' for name in ASSET_NAMES]}
    if (manifest.get('version') != 1 or manifest.get('serial') != SERIAL or
            manifest.get('kernel_release') != os.uname().release or
            set(manifest['files']) != expected or set(manifest['installed_files']) != set(INSTALLED_NAMES)):
        raise ValueError('radio bundle identity or inventory changed')
    for names, parent in ((manifest['files'], base), (manifest['installed_files'], installed_root)):
        for name, digest in names.items():
            path = parent / name.lstrip('/')
            protected(path)
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f'radio asset SHA256 mismatch: {name}')
    for name in ('n_gsm.ko', *[f'assets/{name}' for name in ASSET_NAMES if name.endswith('.ko')]):
        if command(['modinfo', '-F', 'vermagic', str(base / name)]).split()[0] != os.uname().release:
            raise ValueError(f'radio module kernel mismatch: {name}')
    return manifest


def data_guard():
    if Path('/sys/module/pecm30_dpmaif').exists() or Path('/sys/class/net/ccmni0').exists():
        raise ValueError('cellular data owner exists')
    profiles = command(['nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show']).splitlines()
    if any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles):
        raise ValueError('a cellular profile can autoconnect')


def boot_policy():
    policies = [token for token in Path('/proc/cmdline').read_text().split()
                if token.startswith('pecm30.radio=')]
    if policies != ['pecm30.radio=1']:
        raise ValueError('radio startup is not enabled in this kernel command line')


def load_startup(base=BASE):
    specification = importlib.util.spec_from_file_location('radio_kernel_start', base / 'assets/pecm30-md-stage-start.py')
    startup = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(startup)
    return startup


def start(boot_id, base=BASE):
    boot_policy()
    verify_bundle(base)
    data_guard()
    startup = load_startup(base)
    startup.boot_service_quiescent()
    startup.preflight(boot_id, base / 'assets')
    if Path('/sys/module/n_gsm').exists():
        raise ValueError('native mux module already exists before ordered startup')
    runs = base / 'runs'
    runs.mkdir(mode=0o700, exist_ok=True)
    protected(runs)
    evidence = runs / boot_id
    evidence.mkdir(mode=0o700)
    result = {'boot_id': boot_id, 'state': 'attempted-no-automatic-retry', 'data_enabled': False}
    try:
        kernel = startup.start(boot_id, base / 'assets', ap_owned_imu=True, scp_logger=True,
                               scp_sensor_events=True, boot_service=True)
        if kernel['state'] != 'HS2-and-AT-verified-not-registered':
            raise ValueError('kernel startup did not pass')
        data_guard()
        if identity() != boot_id:
            raise ValueError('boot changed during startup')
        subprocess.run(['insmod', str(base / 'n_gsm.ko')], check=True, timeout=20)
        if not Path('/sys/module/n_gsm').exists():
            raise ValueError('native mux module did not load')
        result.update(state='kernel-and-native-module-ready-not-registered', kernel=kernel)
        return result
    except BaseException as error:
        result.update(state='failed-no-automatic-retry', error=str(error))
        raise
    finally:
        (evidence / 'kernel.json').write_text(json.dumps(result, indent=2) + '\n')


def verify_registration(boot_id, base=BASE):
    boot_policy()
    verify_bundle(base)
    evidence = base / 'runs' / boot_id
    protected(evidence)
    kernel = json.loads((evidence / 'kernel.json').read_text())
    if kernel['state'] != 'kernel-and-native-module-ready-not-registered' or kernel['boot_id'] != boot_id:
        raise ValueError('ordered kernel startup has not passed')
    observation = evidence / 'registered.json'
    if observation.exists():
        observation = evidence / f'registered-{time.monotonic_ns()}.json'
    deadline = time.monotonic() + 120
    result = {'boot_id': boot_id, 'state': 'attempted-registration-observation', 'data_enabled': False}
    try:
        while time.monotonic() < deadline:
            data_guard()
            try:
                modem = json.loads(command(['mmcli', '-m', '0', '-J']))['modem']
            except subprocess.CalledProcessError:
                time.sleep(2)
                continue
            generic, network = modem['generic'], modem['3gpp']
            if generic['bearers']:
                raise ValueError('unexpected bearer during automatic startup')
            if (generic['state'] == 'registered' and network['registration-state'] == 'home' and
                    network['packet-service-state'] == 'attached' and network['operator-code'] == '46000'):
                break
            time.sleep(2)
        else:
            raise TimeoutError('native automatic registration not observed')
        if identity() != boot_id:
            raise ValueError('boot changed during registration')
        if Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0':
            raise ValueError('MD exception during registration')
        routes = json.loads(command(['ip', '-j', 'route', 'show', 'default']))
        if any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('unexpected default route')
        (evidence / 'modem.json').write_text(json.dumps(modem, indent=2) + '\n')
        result.update(state='automatic-boot-registered-no-data', operator=network['operator-code'],
                      access=generic['access-technologies'], signal=generic['signal-quality'],
                      bearers=generic['bearers'], md_exceptions=0, routes=routes)
        return result
    except BaseException as error:
        result.update(state='registration-not-verified-no-retry', error=str(error))
        raise
    finally:
        with observation.open('x') as destination:
            destination.write(json.dumps(result, indent=2) + '\n')


def main():
    def interrupted(signum, frame):
        raise InterruptedError(f'radio startup interrupted by signal {signum}')

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--check-assets', action='store_true')
    action.add_argument('--verify-registration', action='store_true')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.check_assets, arguments.verify_registration)):
        print(json.dumps({'hardware_access': False, 'ordered_boot': True,
                          'cellular_data': False, 'SMS': False, 'calls': False}))
        return
    boot_id = identity()
    if arguments.check_assets:
        verify_bundle()
        print(json.dumps({'boot_id': boot_id, 'assets': 'verified', 'BROM_sent': False}))
    elif arguments.verify_registration:
        print(json.dumps(verify_registration(boot_id), indent=2))
    else:
        print(json.dumps(start(boot_id), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
