#!/usr/bin/env python3
"""Atomically prepare the managed-source next-boot bundle without touching live modem ownership."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
EVIDENCE = SOURCE / ('install-source-boot-' + BOOT_ID)
OLD_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
NEW_HASH = '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331'
FACTORY = Path('/var/lib/pecm30-creg-state-20261210/managed-PM-observe-v1/pecm30-managed-generation5-pm-state.py')
FACTORY_HASH = '23bd56ad7f87843cf79ba9bf11d699c68fc70c47e2b2172b1ddf4ffc88a8d54c'
OLD_RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'
EXCHANGE_HASH = 'e6a536a92c63da9c9b591a2f8d6c7e3b07c3d2f36559568b971cf7feeacae8a9'
LOCK = Path('/var/lib/pecm30-radio-pm-test-20261210') / BOOT_ID / 'test.lock'
TIMER = 'pecm30-source-startup-rollback-v1-5521'
CHANGED = {'assets/pecm30-md-runtime-test', 'assets/pecm30-md-stage-start.py', 'assets/pins.json', 'pecm30-radio-boot.py'}
ADDED = {'assets/pecm30-source-policy.py'}
COUNTERS = ('svc_pm_attempts', 'svc_pm_refused', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('reviewed source-startup dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def save(path, value):
    with path.open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def assets():
    old = load('source_boot_accepted_radio', SOURCE / 'accepted-radio-boot.py', OLD_RADIO_HASH)
    if old.identity() != BOOT_ID:
        raise ValueError('wrong source-startup predecessor boot')
    old.protected(SOURCE / 'SHA256SUMS')
    if digest(SOURCE / 'bundle/bundle.json') != NEW_HASH:
        raise ValueError('reviewed managed-source boot bundle changed')
    manifest = json.loads((SOURCE / 'bundle/bundle.json').read_text())
    expected = {'bundle/' + name for name in manifest['files']}
    expected |= {'install/' + name.lstrip('/') for name in manifest['installed_files']}
    expected |= {'bundle/bundle.json', 'accepted-radio-boot.py', 'upgrade-pecm30-radio-boundaries.py',
                 'pecm30-source-startup-transaction.py'}
    sums = {}
    for line in (SOURCE / 'SHA256SUMS').read_text().splitlines():
        checksum, name = line.split('  ', 1)
        if name in sums:
            raise ValueError('duplicate source-startup package checksum')
        sums[name] = checksum
    if set(sums) != expected:
        raise ValueError('source-startup package inventory differs from its reviewed bundle')
    for name, expected_hash in sums.items():
        old.protected(SOURCE / name)
        if digest(SOURCE / name) != expected_hash:
            raise ValueError('source-startup package checksum changed')
    candidate = load('source_boot_candidate_radio', SOURCE / 'bundle/pecm30-radio-boot.py',
                     manifest['files']['pecm30-radio-boot.py'])
    candidate.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    exchange = load('source_boot_atomic_exchange', SOURCE / 'upgrade-pecm30-radio-boundaries.py', EXCHANGE_HASH)
    policy = candidate.load_startup(SOURCE / 'bundle').SOURCE_POLICY
    return old, candidate, exchange, policy


def native_state(old, candidate, policy):
    current = digest(BASE / 'bundle.json')
    if current not in (OLD_HASH, NEW_HASH):
        raise ValueError('unrecognized installed source-startup bundle')
    radio = candidate if current == NEW_HASH else old
    if radio.identity() != BOOT_ID:
        raise ValueError('source-startup target boot changed')
    radio.verify_bundle(BASE)
    radio.boot_policy()
    radio.data_guard()
    observed = policy.observe('online-idle')
    owner = {name: value for name, value in observed['owner'].items()
             if name not in ('source_requests_on', 'source_requests_off')}
    services = {}
    for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'):
        fields = dict(line.split('=', 1) for line in radio.command(
            ['systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
        if fields['ActiveState'] != 'active' or fields['NRestarts'] != '0':
            raise ValueError('source-startup live radio owner is not stable')
        pid = fields['MainPID']
        if unit in ('ModemManager', 'pecm30-gsm-mux'):
            if pid == '0':
                raise ValueError('source-startup native process is absent')
            fields['starttime'] = Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19]
        elif pid != '0':
            raise ValueError('ordered startup or readiness is still running')
        services[unit] = fields
    modem = json.loads(radio.command(['mmcli', '-m', '0', '-J']))['modem']
    generic, network = modem['generic'], modem['3gpp']
    if (generic['state'] != 'registered' or generic['bearers'] or generic['plugin'] != 'PECM30' or
            generic['physdev'] != '/sys/devices/platform/pecm30-modem' or
            generic['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
            not set(generic['access-technologies']) & {'lte', '5gnr'} or
            generic['signal-quality']['recent'] != 'yes' or int(generic['signal-quality']['value']) <= 0 or
            network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
        raise ValueError('registered automatic no-data managed-source modem is absent')
    routes = json.loads(radio.command(['ip', '-j', 'route', 'show', 'default']))
    if not routes or any(route.get('dev') != 'wlan0' for route in routes):
        raise ValueError('WLAN must remain the only default route')
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    counters = {name: (parameters / name).read_text().strip() for name in COUNTERS}
    stats = {path.name: path.read_text().strip() for path in Path('/sys/power/suspend_stats').iterdir()}
    for path, expected_value in (('/sys/devices/system/cpu/online', '0-7'),
                                 ('/sys/module/n_gsm/parameters/debug', '0'),
                                 ('/sys/module/pecm30_md_loader/parameters/at_rx_dump', '0')):
        if Path(path).read_text().strip() != expected_value:
            raise ValueError('another CPU or trace owner changed policy')
    if ('[none]' not in Path('/sys/power/pm_test').read_text().split() or
            Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip() not in ('', '0')):
        raise ValueError('another PM or RTC owner exists')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if radio.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    modules = {}
    for name in ('pecm30_md_resource_owner', 'pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger',
                 'pecm30_scp_sensor_event', 'n_gsm'):
        path = Path('/sys/module') / name
        modules[name] = {'inode': path.stat().st_ino, 'initstate': (path / 'initstate').read_text().strip()}
        if modules[name]['initstate'] != 'live':
            raise ValueError('original provider is not live')
    records = {str(path): digest(path) for path in (
        BASE / 'runs' / BOOT_ID / 'kernel.json', BASE / 'runs' / BOOT_ID / 'registered.json',
        BASE / 'assets/runs' / BOOT_ID / 'brom.json')}
    return {'native': {'owner': owner, 'services': services, 'modules': modules, 'PM': counters, 'stats': stats,
                       'records': records, 'modem': generic['physdev'], 'modes': generic['current-modes']},
            'source': observed, 'modem': modem, 'manifest_sha256': current}


@contextmanager
def power_lock(radio):
    radio.protected(LOCK)
    descriptor = os.open(LOCK, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(descriptor, 'r+b') as output:
        fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@contextmanager
def transaction_lock(radio):
    radio.protected(EVIDENCE)
    descriptor = os.open(EVIDENCE / 'transaction.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(descriptor, 'r+b') as output:
        fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def require_continuity(observed, before):
    if observed['native'] != before['native']:
        raise ValueError('actual owner incarnation, native processes, PM or original startup records changed')
    if int(observed['source']['owner']['source_requests_on']) < int(before['source']['owner']['source_requests_on']):
        raise ValueError('actual managed source history regressed')


def rollback(old, candidate, exchange, policy):
    if not EVIDENCE.exists():
        return {'state': 'source-startup-transaction-never-began-no-replay'}
    with transaction_lock(old), power_lock(old):
        before = json.loads((EVIDENCE / 'before.json').read_text())
        observed = native_state(old, candidate, policy)
        require_continuity(observed, before)
        if (EVIDENCE / 'accepted').exists():
            return {'state': 'source-startup-already-accepted-no-rollback'}
        previous = EVIDENCE / 'previous-bundle'
        if observed['manifest_sha256'] == NEW_HASH:
            if digest(previous / 'bundle.json') != OLD_HASH:
                raise ValueError('original bundle rollback copy changed')
            old.verify_bundle(previous)
            exchange.exchange(BASE, previous)
        old.verify_bundle(BASE)
        if digest(BASE / 'bundle.json') != OLD_HASH:
            raise ValueError('source-startup rollback did not restore the original software')
        (EVIDENCE / 'rolled-back').touch(exist_ok=True)
        os.sync()
        return {'state': 'source-startup-original-assets-restored-live-modem-unchanged'}


def observe(old, candidate, policy):
    old.protected(EVIDENCE / 'accepted')
    before = json.loads((EVIDENCE / 'before.json').read_text())
    with power_lock(old):
        observed = native_state(old, candidate, policy)
        require_continuity(observed, before)
        if observed['manifest_sha256'] != NEW_HASH:
            raise ValueError('accepted managed-source startup assets are no longer installed')
        return {'state': 'managed-source-startup-assets-installed-live-generation5-unchanged',
                'new_software_cold_boot_verified': False, 'new_sleep_requested': False, **observed}


def run(execute=False):
    old, candidate, exchange, policy = assets()
    if EVIDENCE.exists():
        raise FileExistsError('source-startup installation was already attempted')
    if digest(BASE / 'bundle.json') != OLD_HASH:
        raise ValueError('only the original V12 software may prepare this source-startup delta')
    factory = load('source_startup_exact_predecessor', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    before_health = reader.snapshot()
    before = native_state(old, candidate, policy)
    if (before_health['source_owner']['generation'] != '5' or before_health['parameters']['svc_pm_attempts'] != '5' or
            before_health['stats']['success'] != '22' or before['native']['owner']['generation'] != '5'):
        raise ValueError('actual managed PM5/kernel22 predecessor is unproved')
    if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
        raise ValueError('insufficient source-startup rollback headroom')
    if not execute:
        return {'state': 'source-startup-software-preflight-passed-live-modem-unchanged', 'hardware_changed': False}
    EVIDENCE.mkdir(mode=0o700)
    with power_lock(old):
        require_continuity(native_state(old, candidate, policy), before)
        previous = EVIDENCE / 'previous-bundle'
        shutil.copytree(BASE, previous)
        for name in CHANGED | ADDED | {'bundle.json'}:
            shutil.copyfile(SOURCE / 'bundle' / name, previous / name)
            (previous / name).chmod(0o600)
        candidate.verify_bundle(previous)
        save(EVIDENCE / 'before.json', before)
        save(EVIDENCE / 'before-PM-health.json', before_health)
        os.sync()
    result = {'state': 'attempted-once-no-retry', 'boot_id': BOOT_ID, 'modules_reloaded': False,
              'MM_stopped': False, 'MUX_stopped': False, 'system_rebooted': False,
              'sleep_requested': False, 'data_enabled': False, 'new_software_cold_boot_verified': False}
    try:
        old.command(['systemd-run', '--unit=' + TIMER, '--on-active=240s', '--timer-property=AccuracySec=1s',
                     '/usr/bin/python', str(SOURCE / 'pecm30-source-startup-transaction.py'), '--rollback',
                     '--expect-boot-id', BOOT_ID])
        with transaction_lock(old), power_lock(old):
            require_continuity(native_state(old, candidate, policy), before)
            if digest(BASE / 'bundle.json') != OLD_HASH:
                raise ValueError('original source-startup bundle changed before atomic publication')
            exchange.exchange(BASE, previous)
            after = native_state(old, candidate, policy)
            require_continuity(after, before)
            if after['manifest_sha256'] != NEW_HASH:
                raise ValueError('managed-source startup asset publication is unproved')
            save(EVIDENCE / 'after.json', after)
            result['state'] = 'managed-source-next-boot-assets-installed-original-native-owners-retained'
            save(EVIDENCE / 'result.json', result)
            (EVIDENCE / 'accepted').touch(exist_ok=False)
            os.sync()
        old.command(['systemctl', 'stop', TIMER + '.timer'])
        return result
    except BaseException as error:
        save(EVIDENCE / 'failure.json', {'state': 'source-startup-publication-failed-no-retry', 'error': str(error),
                                        'modules_reloaded': False, 'system_rebooted': False})
        raise
    finally:
        rollback_result = rollback(old, candidate, exchange, policy)
        save(EVIDENCE / 'rollback-observation.json', rollback_result)
        if (EVIDENCE / 'rolled-back').exists():
            old.command(['systemctl', 'stop', TIMER + '.timer'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    action.add_argument('--observe', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.rollback, arguments.observe)):
        print(json.dumps({'hardware_access': False, 'installed_bundle_changed': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual managed-source PM5 predecessor')
    if arguments.rollback or arguments.observe:
        old, candidate, exchange, policy = assets()
        result = rollback(old, candidate, exchange, policy) if arguments.rollback else observe(old, candidate, policy)
    else:
        result = run(arguments.execute)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
