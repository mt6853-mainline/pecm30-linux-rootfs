#!/usr/bin/env python3
"""Read the sealed real source-clock success without replaying the probe or changing old PM17 observers."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210/source-request-v1')
EVIDENCE = BASE / ('request-' + BOOT_ID)
CONTROLLER_HASH = '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e'
RECORDS = {'before.json': '32245efe2c26606eaaa06d98d25235e0b653b35088009fab885019d69b317e70',
           'probe-result.json': '8e5064f3727aab70c1ce33153ab6eba53e5b834510e8202db1668374cf7485e0',
           'after.json': '6007da47bde06c112ca0f8a2d836f245b3a04f853af6944933b9935f1623b1b2',
           'result.json': 'dcb15c734c678ac34e852a26d4c27c47d8b606c84c1755ec124020319478f72b',
           'fresh-native-progress.json': '35002df8b578cda98266b28c3a7cfcc046ec7819a5fda1b99c33c854f5f3a5d9'}


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed real source-clock dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def classify(source, read):
    documents = {}
    for name, expected in RECORDS.items():
        content = read(name)
        if hashlib.sha256(content.encode()).hexdigest() != expected:
            raise ValueError('actual source-clock record changed: ' + name)
        documents[name] = json.loads(content)
    before, after = documents['before.json'], documents['after.json']
    probe, outcome, progress = documents['probe-result.json'], documents['result.json'], documents['fresh-native-progress.json']
    if (source.verify_probe(probe['probe'], probe['owner'], before['invariants']['persistent_owner']) != 'complete' or
            outcome['state'] != 'real-source-REQ-ACK-release-and-original-native-owners-verified' or
            outcome['completed'] != ['drop-successful-balanced-probe'] or outcome['source_outcome'] != 'complete' or
            any(outcome[name] for name in ('owner_reloaded', 'system_rebooted', 'data_enabled', 'SMS_sent', 'calls_placed'))):
        raise ValueError('actual once-only source roundtrip without cold recovery is unproved')
    expected = json.loads(json.dumps(before['invariants']))
    expected['persistent_owner'].update(source_requests_on='1', source_requests_off='1')
    if (after['invariants'] != expected or after['stats'] != before['stats'] or
            after['parameters'] != {**before['parameters'], 'at_tty_tx_sent_bytes': after['parameters']['at_tty_tx_sent_bytes']}):
        raise ValueError('source roundtrip changed native ownership, PM history or fault state')
    source.verify_source_idle(after['registers'])
    if (after['source']['source_raw_on'] != str((1 << 64) - 16) or
            after['source']['source_raw_off'] != str((1 << 64) - 16) or
            after['source']['source_raw_ack'] != str((1 << 64) - 16) or
            after['source']['source_raw_settle'] != '3' or
            progress['commands_sent'] is not False or
            progress['after']['at_tty_tx_sent_bytes'] <= progress['before']['at_tty_tx_sent_bytes'] or
            progress['after']['at_rx_pkts'] <= progress['before']['at_rx_pkts']):
        raise ValueError('original negative SMC contract or new native traffic is unproved')
    return {'state': 'one-real-source-REQ-ACK-release-and-fresh-native-traffic-verified',
            'hardware_SMC_sent': True, 'source_requests_on': 1, 'source_requests_off': 1,
            'SPM_before': int(probe['probe']['source_before']), 'SPM_held': int(probe['probe']['source_held']),
            'SPM_after': int(probe['probe']['source_after']), 'raw_on_off_ACK_each_signed': -16,
            'native_TX_after_release_delta': progress['after']['at_tty_tx_sent_bytes'] - progress['before']['at_tty_tx_sent_bytes'],
            'native_RX_after_release_delta': progress['after']['at_rx_bytes'] - progress['before']['at_rx_bytes'],
            'new_sleep_requested': False, 'fault_recovery_executed': False, 'lowest_power_or_battery_drain_verified': False}


def hardware():
    source = load('actual_source_clock_controller', BASE / 'pecm30-source-clock-once.py', CONTROLLER_HASH)
    device = source.hardware()
    source.validate_assets(device)
    for name in RECORDS:
        device.radio.protected(EVIDENCE / name)
    accepted = classify(source, lambda name: (EVIDENCE / name).read_text())
    original = json.loads((EVIDENCE / 'before.json').read_text())
    baseline = json.loads((EVIDENCE / 'after.json').read_text())
    core = source.load('source_success_recovery_core', BASE.parent / 'package-v1/pecm30-md-recovery-once.py',
                       'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029')
    pm = source.load('source_success_PM', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
                     '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    pm.BOOT_ID, pm.MANIFEST_HASH = BOOT_ID, source.MANIFEST_HASH
    pm.RADIO_HASH = '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d'

    class SourceSuccessHardware(pm.Hardware):
        def guard(self):
            super().guard()
            if source.PROBE.exists() or device.status() != baseline['source']:
                raise ValueError('source probe remains loaded or the exact accepted request state changed')
            for unit in ('pecm30-source-clock-v1-5521', source.TIMER + '.timer'):
                if device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
                    raise ValueError('source controller or independent recovery is still active or failed')

        def snapshot(self):
            self.guard()
            result = device.online(original)
            if result['invariants'] != baseline['invariants']:
                raise ValueError('source-request success no longer has the same native/resource owners')
            result['source_request_acceptance'] = accepted
            return result

    return core, device, pm, SourceSuccessHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_source_request': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the real source-clock success boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
