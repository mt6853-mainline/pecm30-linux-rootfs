#!/usr/bin/env python3
"""Deploy only the process-wide recovery budget, preserving actual cold-boot providers and PM7."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
from types import SimpleNamespace
import subprocess
import time


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
OLD_HASH = 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8'
OLD_PLUGIN = '99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b'
PLUGIN_HASH = '8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100'
PROFILE = {'registration_recovery_budget': 'three-per-MM-process-cross-object-backoff-v1'}
FACTORY = Path('/var/lib/pecm30-source-coldboot-20261210/logind-long-observe-v1/pecm30-cold-long-state.py')
FACTORY_HASH = '5c637d5c17b733111e55de1728a047202ce66855efc383a59deae0ace02ffde9'
UTILITY_HASH = '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051'
NATIVE_HASH = 'f70c946757b3f640391927d7d786875f81f975fce52853a534f0604e932d5497'
LEASE_HASH = '747f1d0dd6641fb49be72726aec7465ccac49dd2c798a93f144de203519c3fd6'
BACKEND = Path('/var/lib/pecm30-creg-state-20261210/logind-tools-v16/pecm30-logind-radio-test.py')
BACKEND_HASH = 'b07c1f382babc239780e975de125bf2f8ca67d3b45e10571adef02a40f7e72ab'
EVIDENCE = SOURCE / ('upgrade-' + BOOT_ID)
TIMER = 'pecm30-budget-rollback-v1-86fd'
MASK = Path('/run/systemd/system/ModemManager.service')
LEASE = Path('/run/pecm30-ereg/lease')
TARGET = Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')
DYNAMIC_SOURCE = {'source_requests_on', 'source_requests_off', 'source_users', 'source_pending', 'source_awake'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('reviewed recovery-budget deployment dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def validate_delta(original, candidate):
    expected = json.loads(json.dumps(original))
    expected.update(PROFILE)
    expected['installed_files'][str(TARGET)] = PLUGIN_HASH
    if original['installed_files'][str(TARGET)] != OLD_PLUGIN or candidate != expected:
        raise ValueError('only the actual reviewed recovery plugin and budget metadata may change')


def convert(arguments):
    old_timer = 'pecm30-plugin-update-rollback-' + BOOT_ID[:8]
    converted = []
    for argument in arguments:
        if argument == '--unit=' + old_timer:
            argument = '--unit=' + TIMER
        elif argument == old_timer + '.timer':
            argument = TIMER + '.timer'
        elif argument == '--on-active=240s':
            argument = '--on-active=420s'
        elif '--rollback' in arguments and argument == str(SOURCE / 'upgrade-pecm30-radio-plugin.py'):
            argument = str(SOURCE / 'upgrade-pecm30-recovery-budget.py')
        converted.append(argument)
    return converted


def mask_identity():
    metadata = MASK.lstat()
    if metadata.st_uid or not MASK.is_symlink() or os.readlink(MASK) != '/dev/null':
        raise ValueError('MM runtime mask is not the protected transaction symlink')
    return {'device': metadata.st_dev, 'inode': metadata.st_ino, 'target': os.readlink(MASK)}


def require_no_live_lease(command):
    if command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0' or LEASE.exists():
        raise ValueError('MM or its native EREG lease still owns the plugin; replacement forbidden')
    proofs = list(EVIDENCE.glob('MM-stop-restoration-*.json'))
    if not proofs:
        raise ValueError('absent MM is not proof of native EREG restoration')
    for path in proofs:
        proof = json.loads(path.read_text())
        if proof['lease_requested'] and not proof['native_original_mode_restored']:
            raise ValueError('a native EREG restoration was not verified')


def mask_record():
    return EVIDENCE / ('mask-ownership-rollback.json' if (EVIDENCE / 'rollback-attempt').exists()
                       else 'mask-ownership-initial.json')


def unchanged(before, current):
    expected = {**before['invariants'], 'owners': {'pecm30-gsm-mux': before['invariants']['owners']['pecm30-gsm-mux']}}
    if (current['invariants'] != expected or current['stats'] != before['stats'] or
            current['PM'] != {name: before['parameters'][name] for name in current['PM']} or
            int(current['source']['owner']['source_requests_on']) < int(before['source']['owner']['source_requests_on'])):
        raise ValueError('actual provider, resources, PM or original cold records changed during MM-only deployment')


def native_state(device, pm, before):
    radio = device.radio
    if radio.identity() != BOOT_ID:
        raise ValueError('wrong actual recovery-budget target boot')
    radio.data_guard()
    source = radio.load_startup().SOURCE_POLICY.observe('online-idle')
    modules = {name: (Path('/sys/module') / name).stat().st_ino for name in before['invariants']['modules']}
    records = {name: digest(BASE / name) for name in before['invariants']['records']}
    mux_pid, mux_start = before['invariants']['owners']['pecm30-gsm-mux']
    for name, expected in (('MainPID', mux_pid), ('NRestarts', '0'), ('ActiveState', 'active')):
        if device.command(['systemctl', 'show', 'pecm30-gsm-mux', '-p', name, '--value']) != expected:
            raise ValueError('original native MUX process changed')
    if Path('/proc', mux_pid, 'stat').read_text().rpartition(')')[2].split()[19] != mux_start:
        raise ValueError('original native MUX process starttime changed')
    invariants = {'owners': {'pecm30-gsm-mux': [mux_pid, mux_start]}, 'modules': modules, 'records': records,
                  'resources': {name: value for name, value in source['owner'].items() if name not in DYNAMIC_SOURCE}}
    current = {'invariants': invariants, 'source': source,
               'PM': {name: device.read(pm.PARAMETERS / name) for name in pm.COUNTERS},
               'stats': {path.name: device.read(path) for path in Path('/sys/power/suspend_stats').iterdir()}}
    unchanged(before, current)
    for path, expected in (('/sys/devices/system/cpu/online', '0-7'), ('/sys/module/n_gsm/parameters/debug', '0'),
                            ('/sys/module/pecm30_md_loader/parameters/at_rx_dump', '0')):
        if device.read(path) != expected:
            raise ValueError('another CPU or trace owner exists')
    if '[none]' not in device.read(pm.PM_TEST) or device.read(pm.ALARM) not in ('', '0'):
        raise ValueError('another PM or RTC owner exists')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if device.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep protection changed')
    routes = json.loads(device.command(['ip', '-j', 'route', 'show', 'default']))
    if not routes or any(route.get('dev') != 'wlan0' for route in routes):
        raise ValueError('WLAN must remain the only default route')
    return current


def run(execute=False, rollback=False):
    factory = load('budget_actual_PM7_factory', FACTORY, FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    radio = device.radio
    utility = load('budget_frozen_plugin_transaction', SOURCE / 'upgrade-pecm30-radio-plugin.py', UTILITY_HASH)
    native = load('budget_native_EREG_journal', SOURCE / 'upgrade-pecm30-ereg-filter.py', NATIVE_HASH)
    lease = load('budget_native_EREG_lock', SOURCE / 'upgrade-pecm30-ereg-lease.py', LEASE_HASH)
    backend = load('budget_native_modem_discovery', BACKEND, BACKEND_HASH)
    native.BOOT_ID = lease.BOOT_ID = BOOT_ID
    if digest(SOURCE / 'accepted-bundle.json') != OLD_HASH:
        raise ValueError('actual accepted recovery-budget baseline changed')
    original = json.loads((SOURCE / 'accepted-bundle.json').read_text())
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_delta(original, candidate)
    new_hash = digest(SOURCE / 'bundle/bundle.json')
    original_command, original_copy = utility.command, utility.atomic_copy
    baseline_path = SOURCE / 'baseline-PM7.json'
    with device.lock():
        if rollback:
            radio.protected(baseline_path)
            before = json.loads(baseline_path.read_text())
        else:
            before = reader.snapshot()
            if digest(BASE / 'bundle.json') != OLD_HASH or digest(TARGET) != OLD_PLUGIN:
                raise ValueError('only the actual PM7 deployment may prepare the recovery-budget update')
            if baseline_path.exists() or EVIDENCE.exists():
                raise FileExistsError('this recovery-budget deployment was already prepared; no replay')
            for path in (MASK, Path('/etc/systemd/system.control/ModemManager.service'),
                         Path('/run/systemd/system.control/ModemManager.service')):
                if path.exists() or path.is_symlink():
                    raise ValueError('another MM mask owner exists')
            if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
                raise ValueError('insufficient rollback/evidence headroom')
            lease_device = SimpleNamespace(owner=lambda: radio.load_startup().SOURCE_POLICY.observe('online-idle')['owner'])
            lease.require_durable_lease(lease_device, before['invariants']['owners']['ModemManager'][0])
            if not execute:
                return {'state': 'actual-PM7-budget-deployment-preflight-passed', 'hardware_changed': False}
            core.save(baseline_path, before)

        def guard(current_radio, boot_id):
            if boot_id != BOOT_ID or digest(BASE / 'bundle.json') not in (OLD_HASH, new_hash) or digest(TARGET) not in (OLD_PLUGIN, PLUGIN_HASH):
                raise ValueError('unrecognized recovery-budget deployment or partial copy')
            return native_state(device, pm, before)

        def command(arguments, timeout=30):
            converted = convert(arguments)
            stopping = converted == ['systemctl', 'stop', 'ModemManager']
            pid = original_command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) if stopping else None
            had_lease = LEASE.exists() if stopping else False
            if converted == ['systemctl', 'unmask', '--runtime', 'ModemManager']:
                if mask_identity() != json.loads(mask_record().read_text()):
                    raise ValueError('MM mask now belongs to another owner; not removed')
            result = original_command(converted, timeout=timeout)
            if converted == ['systemctl', 'mask', '--runtime', 'ModemManager']:
                observation = mask_identity()
                path = mask_record()
                if path.exists():
                    if json.loads(path.read_text()) != observation:
                        raise ValueError('MM mask ownership changed')
                else:
                    core.save(path, observation)
                if original_command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked':
                    raise ValueError('MM runtime mask is not effective')
            if stopping:
                if pid != '0':
                    native.require_native_restoration(core, original_command, pid, SOURCE)
                    if had_lease and not json.loads((EVIDENCE / ('MM-stop-restoration-' + pid + '.json')).read_text())['native_original_mode_restored']:
                        raise ValueError('the actually held native EREG lease was not restored')
                require_no_live_lease(original_command)
            return result

        def atomic_copy(source, target):
            guard(radio, BOOT_ID)
            require_no_live_lease(original_command)
            if mask_identity() != json.loads(mask_record().read_text()):
                raise ValueError('MM must remain under this transaction mask during replacement')
            original_copy(source, target)
            descriptor = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

        def wait_registered():
            deadline = time.monotonic() + 110
            while True:
                radio.data_guard()
                try:
                    modem = backend.modem_snapshot(device)
                    quality = modem['generic']['signal-quality']
                    if quality['recent'] != 'yes' or int(quality['value']) <= 0:
                        raise ValueError('fresh positive signal is absent')
                    break
                except InterruptedError:
                    raise
                except (ValueError, OSError, subprocess.SubprocessError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(1)
            if digest(TARGET) == PLUGIN_HASH:
                native.require_policy_readback(core, SimpleNamespace(PLUGIN_HASH=PLUGIN_HASH), utility, SOURCE)
                pid = original_command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
                lease_device = SimpleNamespace(owner=lambda: radio.load_startup().SOURCE_POLICY.observe('online-idle')['owner'])
                held = lease.require_durable_lease(lease_device, pid)
                maps = Path('/proc', pid, 'maps').read_text().splitlines()
                if not any(line.split()[-1] == str(TARGET) and int(line.split()[4]) == TARGET.stat().st_ino for line in maps):
                    raise ValueError('actual MM does not map the new installed plugin inode')
                path = EVIDENCE / 'new-native-owner.json'
                if not path.exists():
                    core.save(path, {'lease': held, 'MM_PID': pid,
                                     'starttime': Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19],
                                     'plugin_inode': TARGET.stat().st_ino, 'plugin_sha256': digest(TARGET),
                                     'native': guard(radio, BOOT_ID)})
            return modem

        utility.guard, utility.command, utility.atomic_copy = guard, command, atomic_copy
        utility.load_radio = lambda: radio
        utility.validate_change = validate_delta
        utility.wait_registered = wait_registered
        try:
            if rollback:
                utility.rollback(radio, BOOT_ID)
                return {'state': 'budget-plugin-rollback-finished-no-MD-reset'}
            return utility.upgrade(BOOT_ID, execute=True)
        finally:
            if (EVIDENCE / 'rolled-back.json').is_file():
                radio.verify_bundle()
                guard(radio, BOOT_ID)
                original_command(['systemctl', 'stop', TIMER + '.timer'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.rollback)):
        print(json.dumps({'hardware_access': False, 'data_enabled': False, 'reset_sent': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual cold PM7 target')
    print(json.dumps(run(arguments.execute, arguments.rollback), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    def interrupted(signum, frame):
        raise InterruptedError('recovery-budget deployment interrupted: ' + str(signum))
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    main()
