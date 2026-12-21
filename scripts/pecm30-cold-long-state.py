#!/usr/bin/env python3
"""Observe the sealed PM7 continuation after the actual uninterrupted 300-second RTC window."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-source-coldboot-20261210')
TOOLS = BASE / 'logind-long-observe-v1'
CONTROLLER = BASE / 'logind-long-tools-v1/pecm30-cold-logind-long.py'
CONTROLLER_HASH = '892bd31a1e6363ff357b9881838795a9f0fa078747b5a50d8cc599ec8695533b'
SEAL_HASH = '897d3739d753ec1132b1476da1491effbcb7f13321be5aacebf720eb930c6c6e'
PM6_RESULT_HASH = '96dfaf433fd071edacf8e92e59b6d5f479d1e4b3b09680f14392b3808b6899c9'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(name, path, expected):
    if digest(path.read_bytes()) != expected:
        raise ValueError('actual cold long-RTC dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def replay(control, factory, pm, backend, journal, source_policy, previous, read):
    prefix = 'logind-long-v1-' + BOOT_ID + '/'
    document = lambda name: json.loads(read(prefix + name))
    before, after = document('before.json'), document('after.json')
    control.continuous(pm, previous, before)
    if (before['stats']['success'] != '6' or before['parameters']['svc_pm_noirq_count'] != '5' or
            document('rtc-300s/before.json') != before or document('rtc-300s/after.json') != after):
        raise ValueError('actual PM6 predecessor or long-stage continuity changed')
    for snapshot in (before, after):
        source_policy.validate(snapshot['source'])
        if (snapshot['source']['owner']['generation'] != '1' or not source_policy.idle(snapshot['source']) or
                snapshot['source']['SPM_source'] & 1):
            raise ValueError('actual managed source balance, physical REQ or cold generation changed')
    current = control.context('rtc-300s')
    computed = control.verify(pm, backend, journal, before, after, current,
                              read(prefix + 'rtc-300s/native-MM.log').decode(),
                              read(prefix + 'rtc-300s/systemd-sleep.jsonl').decode(),
                              document('rtc-300s/returned.json'), document('rtc-300s/armed.json'))
    stage = document('rtc-300s/result.json')
    expected_stage = {'boot_id': BOOT_ID, 'manifest_sha256': factory.MANIFEST_HASH, 'stage': 'rtc-300s',
                      'state': 'cold-source-standard-logind-rtc-300s-verified', 'data_enabled': False,
                      'MD_reset': False, 'MM_restart': False, 'predecessor_sha256': PM6_RESULT_HASH,
                      'modem_before': before['modem']['dbus-path'], 'modem_after': after['modem']['dbus-path'], **computed}
    if stage != expected_stage:
        raise ValueError('actual long result disagrees with its native, counter or RTC inputs')
    expected_final = {'state': 'actual-cold-managed-source-standard-logind-one-long-RTC-window-verified',
                      'boot_id': BOOT_ID, 'manifest_sha256': factory.MANIFEST_HASH, 'completed': ['rtc-300s'],
                      'data_enabled': False, 'MD_reset': False, 'MM_restart': False,
                      'real_sleep_windows': ['rtc-300s'], 'final_PM_success': '7'}
    if (document('result.json') != expected_final or after['stats']['success'] != '7' or
            after['parameters']['svc_pm_noirq_count'] != '6'):
        raise ValueError('actual PM7/noirq6 long-window conclusion changed')
    trace_start, trace_end = document('rtc-300s/trace-start.json'), document('rtc-300s/trace-end.json')
    armed, returned = document('rtc-300s/armed.json'), document('rtc-300s/returned.json')
    if (trace_start['physical'] != trace_end['physical'] or armed['transport'] != returned['transport'] or
            trace_end['debug'] != '0' or document('rtc-300s/trace-ownership.json') != control.trace_lease()):
        raise ValueError('actual quiet native transport or trace restoration changed')
    for name in ('cleanup-verified', 'logind-request-attempt'):
        if read(prefix + 'rtc-300s/' + name) != b'':
            raise ValueError('original single request or cleanup marker changed')
    return after, {'observed_suspended_ns': computed['observed_suspended_ns'],
                   'RTC_child_IRQ_before': armed['RTC_child_IRQ'], 'RTC_child_IRQ_after': returned['RTC_child_IRQ'],
                   'wake_irq': returned['wake_irq'], 'quiet_transport_delta': dict.fromkeys(trace_start['physical'], 0),
                   'RTC_full_window_verified': True, 'real_sleep_verified': True}


def hardware():
    control = load('actual_cold_long_controller', CONTROLLER, CONTROLLER_HASH)
    factory, core, device, pm, old_reader, reader, backend, journal, deep = control.dependencies()
    path = TOOLS / 'accepted-long-files-v1.json'
    device.radio.protected(path)
    data = path.read_bytes()
    if digest(data) != SEAL_HASH:
        raise ValueError('actual long-RTC seal changed')
    seal = json.loads(data)
    if seal['boot_id'] != BOOT_ID or len(seal['files']) != 23:
        raise ValueError('actual long-RTC inventory changed')
    files = {}
    for name, expected in seal['files'].items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('unsafe actual long-RTC evidence path')
        path = BASE / relative
        device.radio.protected(path)
        content = path.read_bytes()
        if digest(content) != expected:
            raise ValueError('actual long-RTC file changed: ' + name)
        files[name] = content
    pm6 = BASE / ('logind-pm-v1-' + BOOT_ID)
    if digest((pm6 / 'result.json').read_bytes()) != PM6_RESULT_HASH:
        raise ValueError('actual PM6 result changed')
    previous = json.loads((pm6 / 'after.json').read_bytes())
    accepted, proof = replay(control, factory, pm, backend, journal, device.radio.load_startup().SOURCE_POLICY,
                              previous, files.__getitem__)

    class AcceptedReader:
        def snapshot(self):
            control.quiescent(pm, reader, backend)
            for path in (pm.PARAMETERS / 'at_rx_dump', control.TRACE_PARAMETER):
                if reader.read(path) != '0':
                    raise ValueError('another transport trace owner exists')
            for unit in ('pecm30-cold-logind-long-v1-86fd.service', control.context('rtc-300s')['timer'] + '.timer'):
                if backend.property_value(unit, 'ActiveState') != 'inactive':
                    raise ValueError('original long-RTC campaign or cleanup is still live')
            if backend.property_value('pecm30-cold-logind-long-v1-86fd.service', 'MainPID') != '0':
                raise ValueError('original long-RTC controller has not exited')
            current = json.loads(json.dumps(reader.snapshot()))
            control.continuous(pm, accepted, current)
            current.update(actual_new_cold_boot_verified=True, standard_logind_long_RTC=proof, new_sleep_requested=False)
            return current

    return core, device, pm, AcceptedReader()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual cold long-RTC PM7 boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
