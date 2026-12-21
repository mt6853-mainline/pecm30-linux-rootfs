#!/usr/bin/env python3
"""Replay sealed new-cold-boot logind evidence and observe its exact PM6 continuation without writes."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-source-coldboot-20261210')
TOOLS = BASE / 'logind-observe-v1'
CONTROLLER = BASE / 'logind-tools-v1/pecm30-cold-logind-pm.py'
CONTROLLER_HASH = 'c91a3d11390922cf34bcd0f5aa9310b5645c56eb2fd01025348b87e7dca97b96'
SEAL_HASH = '76946de1b3be0d96fc10776e348a9c3788b720c4d1f9c989327883d533033609'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(name, path, expected):
    if digest(path.read_bytes()) != expected:
        raise ValueError('sealed cold-logind observer dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def replay(control, factory, pm, backend, journal, source_policy, read):
    prefix = 'logind-pm-v1-' + BOOT_ID + '/'

    def record(name):
        return json.loads(read(prefix + name))

    previous = record('before.json')
    expected_invariants = {'owners': factory.OWNERS, 'modules': factory.MODULES, 'records': factory.RECORDS}
    expected_invariants = json.loads(json.dumps(expected_invariants))
    if (previous['stats']['success'] != '0' or previous['stats']['fail'] != '0' or
            any(previous['parameters'][name] != '0' for name in pm.COUNTERS) or
            any(previous['invariants'][name] != value for name, value in expected_invariants.items())):
        raise ValueError('actual fresh cold PM0 and original provider/native identity are unproved')
    predecessor = factory.RECEIPT_HASH
    windows = []
    for stage in control.PLAN:
        before, after = (record(stage + '/' + name + '.json') for name in ('before', 'after'))
        control.continuous(pm, previous, before)
        for snapshot in (before, after):
            source_policy.validate(snapshot['source'])
            if (not source_policy.idle(snapshot['source']) or snapshot['source']['SPM_source'] & 1 or
                    snapshot['source']['owner']['generation'] != '1'):
                raise ValueError('actual cold managed source generation, balance or physical REQ changed')
            modem = snapshot['modem']
            generic, network = modem['generic'], modem['3gpp']
            if (generic['physdev'] != '/sys/devices/platform/pecm30-modem' or generic['plugin'] != 'PECM30' or
                    generic['state'] != 'registered' or generic['bearers'] or
                    generic['current-modes'] != 'allowed: 2g, 3g, 4g, 5g; preferred: none' or
                    generic['signal-quality']['recent'] != 'yes' or int(generic['signal-quality']['value']) <= 0 or
                    not set(generic['access-technologies']) & {'lte', '5gnr'} or
                    network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
                raise ValueError('actual registered no-data modem or fresh signal is absent')
        current = control.context(stage)
        result = record(stage + '/result.json')
        computed = control.verify(pm, backend, journal, before, after, current,
                                  read(prefix + stage + '/native-MM.log').decode(),
                                  read(prefix + stage + '/systemd-sleep.jsonl').decode(),
                                  record(stage + '/returned.json'), record(stage + '/armed.json'))
        expected = {'boot_id': BOOT_ID, 'manifest_sha256': factory.MANIFEST_HASH, 'stage': stage,
                    'state': 'cold-source-standard-logind-' + stage + '-verified', 'data_enabled': False,
                    'MD_reset': False, 'MM_restart': False, 'predecessor_sha256': predecessor,
                    'modem_before': before['modem']['dbus-path'], 'modem_after': after['modem']['dbus-path'], **computed}
        if any(result[name] != value for name, value in expected.items()):
            raise ValueError('cold-logind result does not match its actual counter/journal/RTC inputs')
        if read(prefix + stage + '/cleanup-verified') != b'' or read(prefix + stage + '/logind-request-attempt') != b'':
            raise ValueError('one-request or verified-cleanup marker changed')
        if record(stage + '/PM-ownership.json') != {'original': 'none', 'stage': current['debug']}:
            raise ValueError('original PM selection ownership changed')
        predecessor = digest(read(prefix + stage + '/result.json'))
        previous = after
        if computed['real_sleep_verified']:
            windows.append({'stage': stage, 'observed_suspended_ns': computed['observed_suspended_ns']})
    final = record('result.json')
    expected_final = {'state': 'actual-cold-managed-source-logind-debug-and-two-RTC-windows-verified',
                      'boot_id': BOOT_ID, 'manifest_sha256': factory.MANIFEST_HASH, 'completed': list(control.PLAN),
                      'real_sleep_windows': ['rtc-30s', 'rtc-120s'], 'final_PM_success': '6',
                      'data_enabled': False, 'MD_reset': False, 'MM_restart': False}
    if final != expected_final or record('after.json') != previous:
        raise ValueError('sealed final campaign disagrees with its six actual stages')
    if previous['parameters']['svc_pm_noirq_count'] != '5' or previous['stats']['success'] != '6':
        raise ValueError('actual PM6/noirq5 epoch is absent')
    return previous, windows


def hardware():
    control = load('accepted_cold_logind_control', CONTROLLER, CONTROLLER_HASH)
    factory, core, device, pm, initial_reader, reader, backend, journal, deep = control.dependencies()
    seal_path = TOOLS / 'accepted-files-v1.json'
    device.radio.protected(seal_path)
    data = seal_path.read_bytes()
    if digest(data) != SEAL_HASH:
        raise ValueError('actual cold-logind acceptance seal changed')
    seal = json.loads(data)
    if (seal['boot_id'] != BOOT_ID or seal['manifest_sha256'] != factory.MANIFEST_HASH or len(seal['files']) != 94 or
            seal['files'].get(str(CONTROLLER.relative_to(BASE))) != CONTROLLER_HASH):
        raise ValueError('actual accepted cold-logind inventory changed')
    files = {}
    for name, expected in seal['files'].items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('unsafe accepted evidence path')
        path = BASE / relative
        device.radio.protected(path)
        content = path.read_bytes()
        if digest(content) != expected:
            raise ValueError('actual cold-logind evidence changed: ' + name)
        files[name] = content
    accepted, windows = replay(control, factory, pm, backend, journal,
                               device.radio.load_startup().SOURCE_POLICY, files.__getitem__)

    class AcceptedReader:
        def snapshot(self):
            control.quiescent(pm, reader, backend)
            for path in (pm.PARAMETERS / 'at_rx_dump', Path('/sys/module/n_gsm/parameters/debug')):
                if reader.read(path) != '0':
                    raise ValueError('another transport trace owner exists')
            for unit in ['pecm30-cold-logind-pm-v1-86fd.service'] + [control.context(stage)['timer'] + '.timer'
                                                                 for stage in control.PLAN]:
                if backend.property_value(unit, 'ActiveState') != 'inactive':
                    raise ValueError('accepted sleep campaign or cleanup timer is still live')
            if backend.property_value('pecm30-cold-logind-pm-v1-86fd.service', 'MainPID') != '0':
                raise ValueError('accepted sleep controller has not exited')
            current = json.loads(json.dumps(reader.snapshot()))
            control.continuous(pm, accepted, current)
            current.update(actual_new_cold_boot_verified=True, sealed_standard_logind_PM_verified=True,
                           actual_real_sleep_windows=windows, new_sleep_requested=False)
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
        parser.error('--expect-boot-id must name the accepted cold-logind PM6 boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
