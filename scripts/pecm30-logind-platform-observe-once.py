#!/usr/bin/env python3
"""Independently verify the completed platform cycle after optional wake-IRQ ENODATA; no new sleep."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
SOURCE = BASE / 'logind-tools-v14'
ORIGINAL_HASH = 'd8fc69bf0da6bc176ee6d8e7ece2741803cf7dc914d727af60814d81ffa467e1'
EVIDENCE = BASE / ('logind-platform-witness-v14-' + BOOT_ID)


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('sealed platform witness dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def run(execute=False):
    original = load('logind_v14_original', SOURCE / 'pecm30-logind-radio-series.py', ORIGINAL_HASH)
    factory = original.load('logind_platform_factory', original.FACTORY, original.FACTORY_HASH)
    backend = original.load('logind_platform_backend', SOURCE / 'pecm30-logind-radio-test.py', original.BACKEND_HASH)
    journal_helper = original.load('logind_platform_journal', SOURCE / 'pecm30-logind-radio-journal.py', original.JOURNAL_HASH)
    core, device, pm, reader = factory.hardware()
    current = original.context('platform')
    with device.lock():
        if (backend.property_value('pecm30-logind-series-v14-5521', 'MainPID') != '0' or
                backend.property_value('pecm30-logind-series-v14-5521', 'ActiveState') != 'failed' or
                backend.property_value(current['timer'] + '.timer', 'ActiveState') != 'inactive'):
            raise ValueError('original controller or its cleanup callback is not terminal')
        failure = json.loads((current['directory'] / 'result.json').read_text())
        parent = json.loads((original.EVIDENCE / 'result.json').read_text())
        if (failure['error'] != '[Errno 61] No data available' or failure['state'] != 'failed-no-retry' or parent['completed'] or
                not (current['directory'] / 'logind-request-attempt').is_file() or
                not (current['directory'] / 'cleanup-verified').is_file()):
            raise ValueError('original failure is not the preserved post-return optional diagnostic failure')
        before = json.loads((current['directory'] / 'before.json').read_text())
        after = backend.capture(core, device, pm, reader, before)
        if (after['parameters']['svc_pm_attempts'] != '12' or after['parameters']['svc_pm_noirq_count'] != '9' or
                after['stats']['success'] != '12' or after['modem']['dbus-path'] != '/org/freedesktop/ModemManager1/Modem/2'):
            raise ValueError('actual one-platform-cycle counter/object lineage changed')
        cursor = json.loads((current['directory'] / 'journal-cursor.json').read_text())['cursor']
        journal = backend.command(['journalctl', '-b', '_PID=68345', '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
        native = original.verify_resume(pm, backend, before, after, current, journal)
        sleep_journal = backend.command(['journalctl', '-b', '-u', 'systemd-suspend', '--after-cursor=' + cursor,
                                         '--no-pager', '-o', 'json'])
        invocation = journal_helper.invocation_from_journal(sleep_journal)
        ownership = json.loads((current['runtime'] / 'target-ownership.json').read_text())
        for name in backend.TARGETS:
            if (backend.mask_identity(Path('/etc/systemd/system') / name) != ownership['targets'][name]['mask'] or
                    backend.property_value(name, 'LoadState') != 'masked' or (backend.CONTROL / name).exists()):
                raise ValueError('persistent mask or runtime override cleanup not verified')
        if pm.selected(reader.read(pm.PM_TEST)) != 'none' or reader.read(pm.ALARM) not in ('', '0'):
            raise ValueError('PM or RTC cleanup is incomplete')
        if not execute:
            return {'state': 'completed-platform-independent-read-only-preflight-passed', 'new_sleep_requested': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        core.save(EVIDENCE / 'after.json', after)
        (EVIDENCE / 'new-MM.log').write_text(journal + '\n')
        (EVIDENCE / 'systemd-sleep.jsonl').write_text(sleep_journal + '\n')
        result = {'state': 'one-logind-platform-and-actual-resume-EREG5-independently-verified',
                  'boot_id': BOOT_ID, 'real_sleep': False, 'new_sleep_requested': False,
                  'systemd_sleep_invocation': invocation, 'original_failure_sha256': core.digest(current['directory'] / 'result.json'),
                  'MM_restart': False, 'MD_reset': False, 'SCP_reset': False, 'data_enabled': False,
                  'modem_before': before['modem']['dbus-path'], 'modem_after': after['modem']['dbus-path'], **native}
        core.save(EVIDENCE / 'result.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes_to_hardware': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the completed platform cycle')
    print(json.dumps(run(True), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
