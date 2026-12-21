#!/usr/bin/env python3
"""One read-only source probe load/unload, with execute=0 fixed and no firmware clock request."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210/source-inspect-v1')
EVIDENCE = BASE / ('inspect-' + BOOT_ID)
MODULE = BASE / 'pecm30-md-source-probe.ko'
MODULE_HASH = '9b074202dd8cf5d63895fe3a18c231383daae738e6d3a9e278efeb304e04cca3'
FACTORY = Path('/var/lib/pecm30-creg-state-20261210/logind-tools-v16/pecm30-logind-long-state.py')
FACTORY_HASH = '02eb43e19dc1fd0e95071cf0b3164a1ef2a227330253326d753fd5a36cb3d5a6'
PROBE = Path('/sys/module/pecm30_md_source_probe')


def load_factory():
    if hashlib.sha256(FACTORY.read_bytes()).hexdigest() != FACTORY_HASH:
        raise ValueError('sealed physical-wake observer changed')
    specification = importlib.util.spec_from_file_location('source_inspect_current', FACTORY)
    factory = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(factory)
    return factory


def without_reference(owner):
    return {name: value for name, value in owner.items() if name != 'refcnt'}


def run(execute=False):
    core, device, pm, reader = load_factory().hardware()
    with device.lock():
        before = reader.snapshot()
        device.radio.protected(MODULE)
        if core.digest(MODULE) != MODULE_HASH or PROBE.exists():
            raise ValueError('candidate changed or another source probe is already loaded')
        if device.command(['modinfo', '-F', 'vermagic', str(MODULE)]).split()[0] != os.uname().release:
            raise ValueError('source probe kernel does not match')
        if device.command(['modinfo', '-F', 'depends', str(MODULE)]) != 'pecm30-md-resource-owner':
            raise ValueError('source probe has an unexpected dependency')
        owner = device.owner()
        if any(owner[name] != '0' for name in ('source_requests_on', 'source_requests_off', 'source_users', 'source_error')):
            raise ValueError('original no-request source baseline changed')
        if not execute:
            return {'state': 'readonly-source-probe-preflight-passed', 'hardware_SMC_sent': False}
        EVIDENCE.mkdir(mode=0o700)
        core.save(EVIDENCE / 'before.json', before)
        result = {'state': 'attempted-once-no-retry', 'hardware_SMC_sent': False, 'module_execute': False,
                  'MD_reset': False, 'data_enabled': False}
        loaded = False
        failure = None
        try:
            (EVIDENCE / 'load-attempt').touch(exist_ok=False)
            device.command(['insmod', str(MODULE), 'execute=0', 'generation=2'])
            loaded = True
            parameters = {path.name: path.read_text().strip() for path in (PROBE / 'parameters').iterdir()}
            current = device.owner()
            core.save(EVIDENCE / 'loaded.json', {'probe': parameters, 'owner': current})
            if (parameters['execute'] != 'N' or parameters['attempted'] != 'N' or parameters['inspected'] != 'Y' or
                    parameters['operation_error'] != '0' or parameters['completed'] != 'N' or
                    without_reference(current) != without_reference(owner) or
                    int(current['refcnt']) != int(owner['refcnt']) + 1):
                raise ValueError('read-only source probe or unchanged hardware ownership is unproved')
            result['actual_source_register_before'] = int(parameters['source_before'])
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            if loaded:
                try:
                    if (device.read(PROBE / 'parameters/execute') != 'N' or device.read(PROBE / 'parameters/attempted') != 'N'):
                        raise ValueError('probe made a source request; leave its state intact, do not unload')
                    device.command(['rmmod', 'pecm30_md_source_probe'])
                    after = reader.snapshot()
                    if after['invariants'] != before['invariants']:
                        raise ValueError('source probe did not return the original hardware references')
                    core.save(EVIDENCE / 'after.json', after)
                    if failure is None:
                        result['state'] = 'readonly-source-register-and-reference-roundtrip-verified-no-SMC'
                except BaseException as error:
                    failure = failure or error
                    result.update(state='failed-cleanup-no-retry', cleanup_error=str(error))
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
        print(json.dumps({'hardware_access': False, 'hardware_SMC_sent': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed PM17 boot')
    print(json.dumps(run(arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
