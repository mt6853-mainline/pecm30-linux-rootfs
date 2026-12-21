#!/usr/bin/env python3
"""Observe the exact managed-source PM5/noirq4 and kernel22 checkpoint without another sleep."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
FACTORY = BASE / 'managed-PM-tools-v1/pecm30-managed-generation5-pm.py'
FACTORY_HASH = 'e7929a1a0b60eb70a8265326211025a6aa8e193f339b2791e008af5996b9a1ab'
EVIDENCE = BASE / ('managed-PM-generation5-v1-' + BOOT_ID)
CHAIN_HASH = '90ca8e006f4e2b831bdd0389f47612204263d752e893d70d98d7d01505196e1d'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('actual managed-source PM dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def chain_names():
    names = ['result.json', 'before.json', 'after.json', 'final-health.json', 'post-resume-native-progress.json']
    names += ['debug/' + BOOT_ID + '/' + stage + '/' + name + '.json'
              for stage in ('devices', 'platform', 'processors', 'core') for name in ('before', 'after', 'result')]
    names += ['deep-rtc-15s-' + BOOT_ID + '/' + name + '.json' for name in ('before', 'after', 'result', 'armed')]
    return names


def classify(factory, pm, read):
    digest, documents = hashlib.sha256(), {}
    for name in chain_names():
        content = read(name)
        digest.update(name.encode() + b'\0' + content.encode() + b'\0')
        documents[name] = json.loads(content)
    if digest.hexdigest() != CHAIN_HASH:
        raise ValueError('actual managed PM chain changed')
    result, previous = documents['result.json'], documents['before.json']
    if (result['state'] != 'managed-generation5-four-debug-real-RTC-and-native-progress-verified' or
            result['completed'] != ['pm_test=' + stage for stage in pm.STAGES] + ['real-RTC-15s'] or
            any(result[name] for name in ('owner_reloaded', 'MD_reset', 'data_enabled', 'SMS_sent', 'calls_placed')) or
            previous['stats']['success'] != '17' or any(previous['parameters'][name] != '0' for name in pm.COUNTERS)):
        raise ValueError('managed-source PM predecessor or terminal acceptance is unproved')
    for stage in pm.STAGES:
        prefix = 'debug/' + BOOT_ID + '/' + stage + '/'
        before, after, outcome = (documents[prefix + name + '.json'] for name in ('before', 'after', 'result'))
        factory.continuous(pm, previous, before)
        pm.verify(before, after, stage)
        if outcome['state'] != 'pm-test-' + stage + '-verified-not-real-sleep' or outcome['real_sleep'] is not False:
            raise ValueError('debug stage cannot be reclassified as real sleep')
        previous = after
    prefix = 'deep-rtc-15s-' + BOOT_ID + '/'
    before, after, deep, armed = (documents[prefix + name + '.json'] for name in ('before', 'after', 'result', 'armed'))
    factory.continuous(pm, previous, before)
    pm.verify(before, after, 'core')
    if (result['deep'] != deep or deep['real_sleep_verified'] is not True or
            deep['observed_suspended_ns'] != 13312105539 or
            deep['observed_suspended_ns'] < max(5, armed['remaining_seconds'] - 2) * 1_000_000_000 or
            (deep['RTC_child_IRQ_before'], deep['RTC_child_IRQ_after']) != (7, 8) or deep['alarm_after'] != ''):
        raise ValueError('actual short real sleep and RTC child delivery are unproved')
    final = documents['final-health.json']
    factory.continuous(pm, after, final)
    if (final['parameters']['svc_pm_attempts'] != '5' or final['parameters']['svc_pm_noirq_count'] != '4' or
            final['stats']['success'] != '22' or final['stats']['fail'] != '0' or
            final['source_owner']['generation'] != '5' or final['source_owner']['source_requests_on'] != '8687' or
            final['source_owner']['source_requests_off'] != '8687'):
        raise ValueError('actual final managed-source PM5/noirq4/kernel22 checkpoint changed')
    progress = documents['post-resume-native-progress.json']
    if any(progress['after'][name] <= progress['before'][name] for name in ('at_rx_bytes', 'at_tty_tx_sent_bytes')):
        raise ValueError('fresh native MM traffic after resume is unproved')
    return final


def hardware():
    factory = load('actual_managed_PM_controller', FACTORY, FACTORY_HASH)
    core, device, pm, deep, original = factory.hardware()
    for name in chain_names():
        device.radio.protected(EVIDENCE / name)
    baseline = classify(factory, pm, lambda name: (EVIDENCE / name).read_text())

    class CheckpointReader(type(original)):
        def guard(self):
            super().guard()
            if device.command(['systemctl', 'show', 'pecm30-managed-PM-v1-5521', '-p', 'ActiveState', '--value']) != 'inactive':
                raise ValueError('managed PM controller is still live')
            if any(self.read(factory.MD / name) != baseline['parameters'][name] for name in pm.COUNTERS):
                raise ValueError('unrecorded managed PM epoch after the accepted checkpoint')

        def snapshot(self):
            after = super().snapshot()
            factory.continuous(pm, baseline, after)
            if int(after['source_owner']['source_requests_on']) < 8687:
                raise ValueError('actual managed source history regressed')
            after['managed_source_PM_acceptance'] = {'generation': 5, 'source_enabled': True,
                'driver_PM_cycles': 5, 'driver_noirq_cycles': 4, 'new_debug_cycles': 4,
                'new_real_sleep_cycles': 1, 'new_real_suspended_ns': 13312105539,
                'kernel_PM_success': 22, 'new_sleep_requested': False,
                'minimum_power_state_verified': False, 'long_sleep_verified': False}
            return after

    return core, device, pm, CheckpointReader()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual managed PM checkpoint boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
