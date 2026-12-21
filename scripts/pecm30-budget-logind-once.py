#!/usr/bin/env python3
"""One PM7-to-PM8 standard logind RTC window for the actually mapped recovery-budget plugin."""

import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
from types import SimpleNamespace


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-recovery-budget-20261210')
EVIDENCE = BASE / ('logind-budget-v1-' + BOOT_ID)
BASELINE = BASE / 'logind-tools-v1/baseline-PM7.json'
BASELINE_HASH = '2951e7ac85cf06f204f026742244e7a68125931ef63b515170cf0adeee9d6379'
OBSERVER = BASE / 'observe-v1/pecm30-budget-plugin-state.py'
OBSERVER_HASH = '5559e5331ad45364d97dbd6089eb1c495c8c84cc43d3a8c69c63ca8843a68612'
CONTROL = Path('/var/lib/pecm30-source-coldboot-20261210/logind-tools-v1/pecm30-cold-logind-pm.py')
CONTROL_HASH = 'c91a3d11390922cf34bcd0f5aa9310b5645c56eb2fd01025348b87e7dca97b96'
PLAN = ('rtc-30s',)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('frozen budget-logind dependency changed: ' + path.name)
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def epoch(pm, before, current, requested):
    delta = int(current['stats']['success']) - int(before['stats']['success'])
    if delta not in (0, 1) or (delta and not requested):
        raise ValueError('unowned PM epoch; only the single recorded transition is allowed')
    if current['invariants'] != before['invariants'] or current['owners'] != before['owners']:
        raise ValueError('actual budget plugin, providers or native owners changed')
    stats = dict(before['stats'], success=str(int(before['stats']['success']) + delta))
    if current['stats'] != stats:
        raise ValueError('kernel failure history changed')
    for name in pm.COUNTERS:
        expected = int(before['parameters'][name]) + (0 if name == 'svc_pm_refused' else delta)
        if int(current['parameters'][name]) != expected:
            raise ValueError('unrecorded budget-logind callback count: ' + name)
    for name in ('source_requests_on', 'source_requests_off'):
        if int(current['source']['owner'][name]) < int(before['source']['owner'][name]):
            raise ValueError('managed source history decreased')


def dependencies():
    observer = load('budget_logind_actual_observer', OBSERVER, OBSERVER_HASH)
    core, device, pm, initial = observer.hardware()
    device.radio.protected(BASELINE)
    if digest(BASELINE) != BASELINE_HASH:
        raise ValueError('actual new-plugin PM7 predecessor changed')
    baseline = json.loads(BASELINE.read_text())
    deployment = load('budget_logind_deployment', observer.PACKAGE / 'upgrade-pecm30-recovery-budget.py', observer.CONTROLLER_HASH)
    lease = load('budget_logind_native_lease', observer.PACKAGE / 'upgrade-pecm30-ereg-lease.py', deployment.LEASE_HASH)
    lease.BOOT_ID = BOOT_ID
    witness = json.loads((observer.EVIDENCE / 'new-native-owner.json').read_text())
    control = load('budget_logind_frozen_algorithm', CONTROL, CONTROL_HASH)
    backend = load('budget_logind_owned_targets', control.BACKEND, control.BACKEND_HASH)
    backend.BOOT_ID = BOOT_ID
    journal = load('budget_logind_native_journal', control.JOURNAL, control.JOURNAL_HASH)
    deep = load('budget_logind_RTC_delivery', control.DEEP, control.DEEP_HASH)
    factory = SimpleNamespace(MANIFEST_HASH=observer.MANIFEST_HASH,
                              OWNERS={name: (owner['MainPID'], owner['starttime']) for name, owner in baseline['owners'].items()})

    def identity(unused_factory, unused_device, native=True):
        radio = device.radio
        if radio.identity() != BOOT_ID or digest(deployment.BASE / 'bundle.json') != observer.MANIFEST_HASH:
            raise ValueError('actual target boot or budget bundle changed')
        radio.verify_bundle()
        if digest(deployment.TARGET) != deployment.PLUGIN_HASH or deployment.TARGET.stat().st_ino != witness['plugin_inode']:
            raise ValueError('actual installed budget plugin changed')
        for name, expected in baseline['invariants']['modules'].items():
            if (Path('/sys/module') / name).stat().st_ino != expected:
                raise ValueError('original provider incarnation changed')
        for name, expected in baseline['invariants']['records'].items():
            if digest(deployment.BASE / name) != expected:
                raise ValueError('original cold-start record changed')
        if not native:
            return
        radio.data_guard()
        for unit, owner in baseline['owners'].items():
            for name, expected in (('MainPID', owner['MainPID']), ('NRestarts', owner['NRestarts']), ('ActiveState', 'active')):
                if device.command(['systemctl', 'show', unit, '-p', name, '--value']) != expected:
                    raise ValueError('actual native process changed')
            if Path('/proc', owner['MainPID'], 'stat').read_text().rpartition(')')[2].split()[19] != owner['starttime']:
                raise ValueError('actual native process starttime changed')
        maps = Path('/proc', witness['MM_PID'], 'maps').read_text().splitlines()
        if not any(line.split()[-1] == str(deployment.TARGET) and int(line.split()[4]) == witness['plugin_inode'] for line in maps):
            raise ValueError('MM no longer maps the witnessed budget plugin')
        routes = json.loads(device.command(['ip', '-j', 'route', 'show', 'default']))
        if not routes or any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('WLAN must remain the only default route')

    class Reader(pm.Hardware):
        def snapshot(self):
            identity(factory, device)
            for path, expected in (('/sys/devices/system/cpu/online', '0-7'),
                                   ('/sys/module/n_gsm/parameters/debug', '0'), (pm.PARAMETERS / 'at_rx_dump', '0'),
                                   ('/sys/power/freeze_filesystems', '0'),
                                   ('/sys/bus/platform/devices/pecm30-modem/power/wakeup', 'enabled'),
                                   ('/sys/class/rtc/rtc0/device/power/wakeup', 'enabled')):
                if self.read(path) != expected:
                    raise ValueError('CPU, wake or trace policy changed')
            if pm.selected(self.read('/sys/power/mem_sleep')) != 'deep':
                raise ValueError('selected deep sleep changed')
            source = device.radio.load_startup().SOURCE_POLICY.observe('online-idle')
            invariants = copy.deepcopy(baseline['invariants'])
            invariants['resources'] = {name: value for name, value in source['owner'].items() if name not in control.DYNAMIC_SOURCE}
            held = lease.require_durable_lease(SimpleNamespace(owner=lambda: source['owner']), witness['MM_PID'])
            if held != witness['lease']:
                raise ValueError('new native EREG lease has not recovered')
            parameters = self.parameters()
            if any(parameters[name] != expected for name, expected in pm.EXPECTED.items()):
                raise ValueError('native transport health or PM cleanup changed')
            modem = backend.modem_snapshot(device)
            quality = modem['generic']['signal-quality']
            if quality['recent'] != 'yes' or int(quality['value']) <= 0:
                raise ValueError('fresh positive signal has not recovered')
            current = {'parameters': parameters, 'source': source, 'modem': modem, 'invariants': invariants,
                       'owners': baseline['owners'],
                       'stats': {path.name: self.read(path) for path in Path('/sys/power/suspend_stats').iterdir()}}
            epoch(pm, baseline, current, (EVIDENCE / PLAN[0] / 'logind-request-attempt').is_file())
            return current

    original_context = control.context

    def context(stage):
        current = original_context(stage)
        current.update(runtime=Path('/run/pecm30-budget-logind-v1-' + stage + '-' + BOOT_ID[:8]),
                       timer='pecm30-budget-logind-cleanup-v1-' + stage + '-' + BOOT_ID[:8])
        return current

    control.BASE, control.EVIDENCE, control.PLAN = BASE, EVIDENCE, PLAN
    control.identity, control.context = identity, context
    control.__file__ = str(Path(__file__).resolve())
    return control, factory, core, device, pm, initial, Reader(), backend, journal, deep


def run(components, execute=False, observe=False):
    control, factory, core, device, pm, initial, reader, backend, journal, deep = components
    with device.lock():
        control.quiescent(pm, reader, backend)
        if observe:
            result = json.loads((EVIDENCE / 'result.json').read_text())
            before = json.loads((EVIDENCE / 'before.json').read_text())
            after = json.loads((EVIDENCE / 'after.json').read_text())
            if result != {'state': 'budget-plugin-standard-logind-RTC-verified', 'boot_id': BOOT_ID,
                          'manifest_sha256': factory.MANIFEST_HASH, 'predecessor_sha256': BASELINE_HASH,
                          'data_enabled': False, 'MD_reset': False, 'MM_restart': False}:
                raise ValueError('actual new-plugin logind campaign did not pass')
            stage = EVIDENCE / PLAN[0]
            proof = control.verify(pm, backend, journal, before, after, control.context(PLAN[0]),
                                   (stage / 'native-MM.log').read_text(), (stage / 'systemd-sleep.jsonl').read_text(),
                                   json.loads((stage / 'returned.json').read_text()), json.loads((stage / 'armed.json').read_text()))
            current = reader.snapshot()
            control.continuous(pm, after, current)
            return {**current, 'standard_logind_budget_plugin': proof, 'new_sleep_requested': False,
                    'new_software_cold_boot_verified': False}
        initial.snapshot()
        before = reader.snapshot()
        if EVIDENCE.exists():
            raise FileExistsError('new-plugin logind campaign already attempted; no replay')
        if shutil.disk_usage(BASE).free < 128 * 1024 * 1024:
            raise ValueError('insufficient persistent evidence headroom')
        if not execute:
            return {'state': 'budget-plugin-logind-preflight-passed', 'sleep_requested': False, 'plan': PLAN}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        try:
            after = control.cycle(factory, core, device, pm, reader, backend, journal, deep, before, PLAN[0], BASELINE_HASH)
            core.save(EVIDENCE / 'after.json', after)
            result = {'state': 'budget-plugin-standard-logind-RTC-verified', 'boot_id': BOOT_ID,
                      'manifest_sha256': factory.MANIFEST_HASH, 'predecessor_sha256': BASELINE_HASH,
                      'data_enabled': False, 'MD_reset': False, 'MM_restart': False}
        except BaseException as error:
            core.save(EVIDENCE / 'failed.json', {'state': 'failed-stop-no-retry', 'error': str(error)})
            raise
        core.save(EVIDENCE / 'result.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--observe-only', action='store_true')
    action.add_argument('--cleanup-stage', choices=PLAN)
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.observe_only, arguments.cleanup_stage)):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual budget-plugin boot')
    components = dependencies()
    if arguments.cleanup_stage:
        control, factory, core, device, pm, initial, reader, backend, journal, deep = components
        control.cleanup(factory, device, pm, reader, backend, control.context(arguments.cleanup_stage))
        return
    print(json.dumps(run(components, execute=arguments.execute, observe=arguments.observe_only), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    def interrupted(signum, frame):
        raise InterruptedError('budget-logind controller interrupted: ' + str(signum))
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    main()
