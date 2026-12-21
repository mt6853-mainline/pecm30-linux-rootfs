#!/usr/bin/env python3
"""Observe the completed long-window chain without converting a physical MD wake into an RTC300 pass."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
SOURCE = BASE / 'logind-tools-v16'
SERIES_HASH = '26cbf488371ae0c1c7c4240b2b02ab88ac17986cf125c7bedffb9084a642b2ac'
EVIDENCE = BASE / ('long-RTC-and-MD-wake-witness-v16-' + BOOT_ID)


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed long-window dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def classify(series, backend, pm, journal_helper, read):
    value = lambda path: json.loads(read(path))
    group = value('result.json')
    short, early = value('rtc-120s/result.json'), value('rtc-300s/result.json')
    if (group['state'] != 'failed-no-retry-no-later-stage' or group['completed'] != ['rtc-120s'] or
            short['RTC_full_window_verified'] is not True or early['RTC_full_window_verified'] is not False or
            early.get('hardware_and_native_resume_verified') is not True or
            early['error'] != 'real RTC window ended too early; stop without retry or full-window credit'):
        raise ValueError('actual long-window outcome differs from the preserved partial-acceptance lineage')
    snapshots = {}
    for stage in ('rtc-120s', 'rtc-300s'):
        before, after = value(stage + '/before.json'), value(stage + '/after.json')
        PM_stage = series.context(stage)
        series.verify_resume(pm, backend, before, after, PM_stage, read(stage + '/new-MM.log'))
        journal_helper.invocation_from_journal(read(stage + '/systemd-sleep.jsonl'))
        if value(stage + '/PM-ownership.json') != {'original': 'none', 'stage': 'none'}:
            raise ValueError('actual long windows were not selected with debug none')
        snapshots[stage] = (before, after)
    series.continuous(pm, snapshots['rtc-120s'][1], snapshots['rtc-300s'][0])
    observation = value('rtc-120s/returned-observation.json')
    sleep120 = series.verify_returned_sleep(observation)
    observation = value('rtc-300s/returned-observation.json')
    sleep300 = ((observation['after']['boottime_ns'] - observation['before']['boottime_ns']) -
                (observation['after']['monotonic_ns'] - observation['before']['monotonic_ns']))
    if (sleep300 < 5_000_000_000 or observation['wake_irq_observation']['irq'] != 223 or
            observation['RTC_child_IRQ_after'] != observation['RTC_child_IRQ_before'] or
            observation['alarm_after'] != str(value('rtc-300s/alarm-ownership.json')['epoch'])):
        raise ValueError('physical non-RTC wake at the actual return was not established')
    before, after = observation['physical_transport_before'], observation['physical_transport_after']
    if (after['at_rx_pkts'] <= before['at_rx_pkts'] or after['at_rx_bytes'] <= before['at_rx_bytes'] or
            after['svc_irq_events'] <= before['svc_irq_events'] or
            after['at_tty_tx_sent_bytes'] != before['at_tty_tx_sent_bytes']):
        raise ValueError('independent physical MD RX/IRQ without native TX at the return is absent')
    return {'state': 'standard-RTC120-and-physical-MD-wake-recovery-verified-RTC300-incomplete',
            'RTC120_observed_suspended_ns': sleep120, 'RTC300_observed_suspended_ns': sleep300,
            'RTC120_full_window_verified': True, 'RTC300_full_window_verified': False,
            'genuine_suspend_and_physical_MD_wake_recovery_verified': True,
            'wake_IRQ': 223, 'physical_RX_packets_delta': after['at_rx_pkts'] - before['at_rx_pkts'],
            'physical_RX_bytes_delta': after['at_rx_bytes'] - before['at_rx_bytes'],
            'exact_wake_payload_identified': False, 'new_sleep_requested': False, 'data_enabled': False}


def hardware():
    series = load('long_window_actual_series', SOURCE / 'pecm30-logind-radio-series.py', SERIES_HASH)
    series.configure_campaign('v16')
    factory = series.load('long_window_hardware_factory', series.FACTORY, series.FACTORY_HASH)
    backend = series.load('long_window_backend', SOURCE / 'pecm30-logind-radio-test.py', series.BACKEND_HASH)
    journal_helper = series.load('long_window_journal', SOURCE / 'pecm30-logind-radio-journal.py', series.JOURNAL_HASH)
    core, device, pm, reader = factory.hardware()
    if (backend.property_value('pecm30-logind-series-v16-5521', 'MainPID') != '0' or
            backend.property_value('pecm30-logind-series-v16-5521', 'ActiveState') != 'failed'):
        raise ValueError('original long-window task is not terminal')
    classification = classify(series, backend, pm, journal_helper, lambda name: (series.EVIDENCE / name).read_text())
    accepted = json.loads((series.EVIDENCE / 'rtc-300s/after.json').read_text())
    if accepted['stats']['success'] != '17' or accepted['parameters']['svc_pm_noirq_count'] != '14':
        raise ValueError('sealed PM17/noirq14 long-window baseline changed')

    class LongWindowHardware(type(reader)):
        def snapshot(self):
            result = backend.capture(core, device, pm, self, accepted)
            series.continuous(pm, accepted, result)
            if result['modem']['dbus-path'] != '/org/freedesktop/ModemManager1/Modem/7':
                raise ValueError('original physical-wake recovery modem object changed')
            result['long_window_acceptance'] = classification
            return result

    return core, device, pm, LongWindowHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--seal', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.seal):
        print(json.dumps({'hardware_access': False, 'new_sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual long-window boot')
    core, device, pm, reader = hardware()
    with device.lock():
        current = reader.snapshot()
        if arguments.seal:
            EVIDENCE.mkdir(mode=0o700)
            core.save(EVIDENCE / 'health.json', current)
            core.save(EVIDENCE / 'result.json', current['long_window_acceptance'])
        print(json.dumps(current if arguments.execute else current['long_window_acceptance'], indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
