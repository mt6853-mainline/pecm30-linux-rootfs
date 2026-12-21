#!/usr/bin/env python3
"""Bind the unregistered HS2 prefix failure and publish only the reviewed shell-argument repair."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil


BOOT_ID = '98ca5fc6-a2ef-49a0-aa3f-12762c77bfba'
ROOT = Path('/var/lib/pecm30-source-coldboot-20261210')
TOOLS = ROOT / 'tools-v2'
BASE = Path('/var/lib/pecm30-radio-startup')
FIXED = Path('/var/lib/pecm30-source-startup-20261210/staging-v4-fixed-argv')
EVIDENCE = ROOT / ('prefix-repair-' + BOOT_ID)
OLD_HASH = '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331'
NEW_HASH = 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8'
RADIO_HASH = 'ebb3cf5dbacbc995f31226e0bea42f92a0074d55d2de06f23aa91dc5d3e25719'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def radio_module():
    if digest(BASE / 'pecm30-radio-boot.py') != RADIO_HASH:
        raise ValueError('reviewed source-aware boot verifier changed')
    radio = load('cold_prefix_current_radio', BASE / 'pecm30-radio-boot.py')
    if radio.identity() != BOOT_ID:
        raise ValueError('wrong failed-prefix boot')
    radio.verify_bundle()
    radio.data_guard()
    return radio


def assets():
    radio = radio_module()
    if digest(BASE / 'bundle.json') != NEW_HASH:
        raise ValueError('shell-argument correction is not yet installed')
    policy = radio.load_startup().SOURCE_POLICY
    return radio, radio, None, policy


@contextmanager
def power_lock(radio):
    directory = Path('/var/lib/pecm30-radio-pm-test-20261210') / BOOT_ID
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    radio.protected(directory)
    descriptor = os.open(directory / 'test.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(descriptor, 'r+b') as output:
        fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def native_state(old, radio, policy):
    if digest(BASE / 'bundle.json') not in (OLD_HASH, NEW_HASH) or radio.identity() != BOOT_ID:
        raise ValueError('unrecognized failed-prefix software or boot')
    radio.verify_bundle()
    radio.data_guard()
    kernel = BASE / 'runs' / BOOT_ID / 'kernel.json'
    runtime = BASE / 'assets/runs' / BOOT_ID / 'runtime.log'
    failure = json.loads(kernel.read_text())
    if (failure['state'] != 'failed-no-automatic-retry' or 'exit status 2' not in failure['error'] or
            'unrecognized arguments: +' not in runtime.read_text() or
            (runtime.parent / 'runtime/at.log').exists() or (BASE / 'runs' / BOOT_ID / 'registered.json').exists()):
        raise ValueError('the exact before-AT shell argument failure is unproved')
    for name in ('n_gsm', 'pecm30_dpmaif', 'pecm30_scp_probe'):
        if (Path('/sys/module') / name).exists():
            raise ValueError('a native or data transport was started after the failed prefix')
    if Path('/run/pecm30-ereg/lease').exists() or Path('/run/pecm30-gsm-mux/ready.json').exists():
        raise ValueError('an EREG or native transport owner exists')
    services = {}
    for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'pecm30-gsm-mux', 'ModemManager'):
        fields = dict(line.split('=', 1) for line in radio.command(
            ['systemctl', 'show', unit, '-p', 'MainPID', '-p', 'LoadState']).splitlines())
        if fields != {'LoadState': 'masked', 'MainPID': '0'}:
            raise ValueError('failed-prefix service retry suppression is absent')
        services[unit] = fields
    observed = policy.observe('online-idle')
    if observed['owner']['generation'] != '1' or observed['owner']['released_generation'] != '0':
        raise ValueError('failed prefix is no longer the first actual resource generation')
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    counters = {name: (parameters / name).read_text().strip() for name in
                ('svc_pm_attempts', 'svc_pm_refused', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count')}
    if any(value != '0' for value in counters.values()) or (parameters / 'ccism_hs2_seen').read_text().strip() != 'Y':
        raise ValueError('actual failed-prefix HS2 or fresh PM epoch changed')
    modules = {name: (Path('/sys/module') / name).stat().st_ino for name in
               ('pecm30_md_resource_owner', 'pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event')}
    owner = {name: value for name, value in observed['owner'].items() if name not in ('source_requests_on', 'source_requests_off')}
    stats = {path.name: path.read_text().strip() for path in Path('/sys/power/suspend_stats').iterdir()}
    if stats['success'] != '0' or stats['fail'] != '0':
        raise ValueError('another PM owner changed the fresh failed boot')
    return {'native': {'owner': owner, 'services': services, 'modules': modules, 'PM': counters, 'stats': stats,
                       'records': {'kernel': digest(kernel), 'runtime_failure': digest(runtime)}},
            'source': observed, 'manifest_sha256': digest(BASE / 'bundle.json')}


def require_continuity(after, before):
    if after['native'] != before['native'] or int(after['source']['owner']['source_requests_on']) < int(before['source']['owner']['source_requests_on']):
        raise ValueError('failed-prefix physical ownership, PM or preserved failure evidence changed')


def save(path, value):
    with path.open('x') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        output.flush()
        os.fsync(output.fileno())


def install_fixed():
    radio = radio_module()
    policy = radio.load_startup().SOURCE_POLICY
    if digest(BASE / 'bundle.json') != OLD_HASH or digest(FIXED / 'bundle/bundle.json') != NEW_HASH:
        raise ValueError('exact rejected and corrected bundles are required')
    radio.verify_bundle(FIXED / 'bundle', installed_root=FIXED / 'install')
    current, candidate = (json.loads(path.read_text()) for path in (BASE / 'bundle.json', FIXED / 'bundle/bundle.json'))
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'].get(name)}
    expected = {**current, 'files': candidate['files']}
    if candidate != expected or changed != {'assets/pecm30-md-runtime-test', 'assets/pins.json'}:
        raise ValueError('only the shell argument and its asset pin may change')
    exchange_path = FIXED / 'upgrade-pecm30-radio-boundaries.py'
    radio.protected(exchange_path)
    if digest(exchange_path) != 'e6a536a92c63da9c9b591a2f8d6c7e3b07c3d2f36559568b971cf7feeacae8a9':
        raise ValueError('reviewed atomic exchange primitive changed')
    exchange = load('cold_prefix_atomic_exchange', exchange_path)
    with power_lock(radio):
        before = native_state(radio, radio, policy)
        EVIDENCE.mkdir(mode=0o700)
        previous = EVIDENCE / 'previous-bundle'
        shutil.copytree(BASE, previous)
        for name in changed | {'bundle.json'}:
            shutil.copyfile(FIXED / 'bundle' / name, previous / name)
        radio.verify_bundle(previous)
        save(EVIDENCE / 'before.json', before)
        os.sync()
        exchange.exchange(BASE, previous)
        after = native_state(radio, radio, policy)
        require_continuity(after, before)
        save(EVIDENCE / 'after.json', after)
        save(EVIDENCE / 'result.json', {'state': 'shell-argv-only-repair-published-failed-HS2-prefix-retained',
              'kernel_restarted': False, 'MD_restarted': False, 'ordinary_AT_started': False,
              'new_boot_verified': False, 'data_enabled': False})
        (EVIDENCE / 'accepted').touch(exist_ok=False)
        os.sync()
        print(json.dumps({'state': 'argv-repair-installed-on-unchanged-failed-prefix', 'manifest_sha256': NEW_HASH}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'assets_changed': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the rejected before-AT prefix')
    install_fixed()


if __name__ == '__main__':
    os.umask(0o077)
    main()
