#!/usr/bin/env python3
"""Read the sealed PM15 standard-logind RTC baseline, retaining the actual dynamic modem object."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path('/var/lib/pecm30-creg-state-20261210/logind-tools-v15')
SERIES_HASH = 'f3971dc902c61d244bdc9b2c907409033b4db15398f7fe49114e6fca96f93021'


def hardware():
    path = SOURCE / 'pecm30-logind-radio-series.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != SERIES_HASH:
        raise ValueError('sealed actual standard-sleep controller changed')
    specification = importlib.util.spec_from_file_location('post_standard_sleep_series', path)
    series = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(series)
    series.configure_campaign('v15')
    proof = json.loads((series.EVIDENCE / 'result.json').read_text())
    rtc = json.loads((series.EVIDENCE / 'rtc-30s/result.json').read_text())
    if (proof['state'] != 'standard-logind-debug-chain-and-one-real-RTC-deep-verified' or
            proof['completed'] != list(series.PLAN) or rtc['real_sleep_verified'] is not True or
            rtc['RTC_full_window_verified'] is not True or rtc['native_EREG_post_resume_readback'] != 5):
        raise ValueError('actual standard RTC and fresh native recovery acceptance absent')
    factory = series.load('post_standard_sleep_factory', series.FACTORY, series.FACTORY_HASH)
    backend = series.load('post_standard_sleep_backend', SOURCE / 'pecm30-logind-radio-test.py', series.BACKEND_HASH)
    core, device, pm, reader = factory.hardware()
    accepted = json.loads((series.EVIDENCE / 'after.json').read_text())
    if accepted['stats']['success'] != '15' or accepted['parameters']['svc_pm_noirq_count'] != '12':
        raise ValueError('sealed PM15/noirq12 acceptance changed')

    class PostStandardSleepHardware(type(reader)):
        def snapshot(self):
            result = backend.capture(core, device, pm, self, accepted)
            series.continuous(pm, accepted, result)
            return result

    return core, device, pm, PostStandardSleepHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the accepted standard-RTC boot')
    core, device, pm, reader = hardware()
    print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
