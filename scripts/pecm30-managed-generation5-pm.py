#!/usr/bin/env python3
"""Four PM debug stages and one RTC-guarded short sleep on the actual managed-source generation."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
TOOLS = BASE / 'managed-PM-tools-v1'
EVIDENCE = BASE / ('managed-PM-generation5-v1-' + BOOT_ID)
FACTORY = BASE / 'managed-online-tools-v1/pecm30-managed-generation5-state.py'
FACTORY_HASH = 'cd08beffc2c1dd02e114bef6032e3c5e2a2886d92ed5ab87b12f8eff5fe2de81'
LTE = BASE / ('managed-LTE-generation5-v1-' + BOOT_ID)
LTE_RECORDS = {'generation5-result.json': 'abc2e1769c6d1d20d09e679812fdb169e179dc4ce1a899a93e12bac8fc453df8',
               'generation5-before.json': '14dc367518523058697de78f534f1986290f7cb0d2dbdb8e5c2046f69938e58b',
               'generation5-after.json': 'fa0af3b5f14b4e3342dab855d6aa0bbdf2afbb562775fbd5311b6a7491ce1d78',
               'registration/lte-modem.json': '842cbfecce2fa94fe1345996d8d614dad39c0ed1409df4e5b2cd84540b9ef032',
               'registration/restored-modem.json': 'b56ffd818ee1750a69a45425c873970c46dc05a2939877124f3ee93ad6bacc8c'}
DEEP = Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-deep-test.py')
DEEP_HASH = 'bf215f63de559f0a3377db2afbd109f75a3e96dfaf1abcd22d1b3c634121b250'
MD = Path('/sys/module/pecm30_md_loader/parameters')


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('actual managed PM dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def owner_identity(owner):
    return {name: value for name, value in owner.items() if name not in ('source_requests_on', 'source_requests_off')}


def continuous(pm, before, after):
    if (after['invariants'] != before['invariants'] or after['stats'] != before['stats'] or
            any(after['parameters'][name] != before['parameters'][name] for name in pm.COUNTERS)):
        raise ValueError('unrecorded PM, native process or owner change between managed stages')


def hardware():
    factory = load('managed_PM_actual_factory', FACTORY, FACTORY_HASH)
    core, device, pm, original_reader = factory.hardware()
    for path in (TOOLS / 'pins.json', TOOLS / 'pecm30-managed-generation5-pm.py', DEEP):
        device.radio.protected(path)
    pins = json.loads((TOOLS / 'pins.json').read_text())
    if (set(pins) != {'pecm30-managed-generation5-pm.py'} or
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != pins['pecm30-managed-generation5-pm.py']):
        raise ValueError('protected generation-5 PM controller changed')
    for name, expected in LTE_RECORDS.items():
        device.radio.protected(LTE / name)
        if hashlib.sha256((LTE / name).read_bytes()).hexdigest() != expected:
            raise ValueError('actual managed-source LTE predecessor changed')
    baseline = json.loads((LTE / 'generation5-after.json').read_text())
    deep = load('managed_PM_actual_deep', DEEP, DEEP_HASH)
    deep.BOOT_ID = BOOT_ID
    pm.BASE = EVIDENCE / 'debug'

    class ManagedPMHardware(pm.Hardware):
        def guard(self):
            original_reader.guard()
            super().guard()
            if self.read(MD / 'resource_generation') != '5' or self.read(MD / 'md_src_lock_en') != '1':
                raise ValueError('actual managed PM transport generation changed')
            for name in ('md_src_error', 'md_exceptions', 'svc_irq_fault', 'svc_pm_fault', 'at_rx_dump'):
                if self.read(MD / name) != '0':
                    raise ValueError('actual managed PM transport or trace is unhealthy')
            if self.read('/sys/module/n_gsm/parameters/debug') != '0':
                raise ValueError('another native MUX trace owner exists')

        def snapshot(self):
            result = super().snapshot()
            owner = device.stable_owner()
            if owner_identity(owner) != owner_identity(baseline['owner']):
                raise ValueError('managed PM changed actual resource ownership or fault history')
            result['invariants']['persistent_owner'] = owner_identity(owner)
            result['source_owner'] = owner
            result['native_progress'] = device.progress()
            result['managed_generation'] = 5
            result['source_enabled'] = True
            return result

        def idle(self):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                parameters = self.parameters()
                for name, expected in pm.EXPECTED.items():
                    if name != 'md_src_held' and parameters[name] != expected:
                        raise ValueError('actual managed MD health changed before PM')
                if (parameters['md_src_held'] == '0' and parameters['svc_pm_worker_idle'] == 'Y' and
                        parameters['at_tty_tx_pending'] == '0' and device.owner()['source_pending'] == 'N'):
                    return parameters
                if parameters['md_src_held'] not in ('0', '1'):
                    raise ValueError('unknown managed source holder state')
                time.sleep(0.05)
            raise TimeoutError('managed worker and source owner did not become idle')

    return core, device, pm, deep, ManagedPMHardware()


def preflight(device, pm, deep, reader):
    before = reader.snapshot()
    deep.idle_policy(reader, pm)
    if EVIDENCE.exists():
        raise FileExistsError('managed generation-5 PM campaign was already attempted')
    if (before['stats']['success'] != '17' or before['stats']['fail'] != '0' or
            any(before['parameters'][name] != '0' for name in pm.COUNTERS)):
        raise ValueError('actual generation-5 initial PM epoch is no longer zero')
    for unit in ('pecm30-managed-LTE-v1-5521', 'pecm30-managed-LTE-restore-v1-5521.timer'):
        if device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
            raise ValueError('managed LTE controller or restore timer remains live')
    return before


def run(core, device, pm, deep, reader, execute=False):
    with device.lock():
        before = preflight(device, pm, deep, reader)
        if not execute:
            return {'state': 'managed-generation5-debug-and-RTC-preflight-passed', 'sleep_requested': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        result = {'boot_id': BOOT_ID, 'generation': 5, 'state': 'attempted-once-no-retry',
                  'completed': [], 'owner_reloaded': False, 'MD_reset': False,
                  'data_enabled': False, 'SMS_sent': False, 'calls_placed': False}
        failure = None
        try:
            for stage in pm.STAGES:
                continuous(pm, before, reader.snapshot())
                pm.run(stage, BOOT_ID, hardware=reader, base=pm.BASE)
                before = json.loads((pm.BASE / BOOT_ID / stage / 'after.json').read_text())
                result['completed'].append('pm_test=' + stage)
            continuous(pm, before, reader.snapshot())
            result['deep'] = deep.run(BOOT_ID, hardware=reader, pm=pm, base=EVIDENCE, execute=True)
            result['completed'].append('real-RTC-15s')
            after = reader.snapshot()
            initial = dict(after['native_progress'])
            deadline = time.monotonic() + 45
            while True:
                progress = device.progress()
                if (progress['at_rx_bytes'] > initial['at_rx_bytes'] and
                        progress['at_tty_tx_sent_bytes'] > initial['at_tty_tx_sent_bytes']):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('fresh post-resume native MM TX and RX are unproved')
                time.sleep(1)
            core.save(EVIDENCE / 'post-resume-native-progress.json', {'before': initial, 'after': progress})
            core.save(EVIDENCE / 'after.json', reader.snapshot())
            result['state'] = 'managed-generation5-four-debug-real-RTC-and-native-progress-verified'
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            try:
                core.save(EVIDENCE / 'final-health.json', reader.snapshot())
                (EVIDENCE / 'dmesg-final.log').write_text(device.command(['dmesg', '--color=never']) + '\n')
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-final-observation-no-retry', final_observation_error=str(error))
            core.save(EVIDENCE / 'result.json', result)
        if failure is not None:
            raise failure
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'sleep_requested': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual generation-5 managed boot')
    print(json.dumps(run(*hardware(), execute=arguments.execute), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError('managed PM controller terminated')))
    main()
