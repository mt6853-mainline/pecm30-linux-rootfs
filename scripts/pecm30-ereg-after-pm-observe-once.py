#!/usr/bin/env python3
"""Read the current second lease, stock runtime and SCP log without consuming cursors or sending AT."""

import argparse
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import re
import struct


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
FACTORY = BASE / 'observe-tools-v11/pecm30-ereg-filter-live.py'
FACTORY_HASH = '850394957a1fda76c2e3317b7701953474f07a705743faa7907f7e6024d3f229'
DECODER_HASH = '804f8379b6b26e50a56cf2a0a385ac3e6194b464298845cf1fc1a9899264c373'


def load(name, path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('accepted observer dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def logger_payload(control, mapping):
    if (len(control) != 8 or control[:2] != (0x504c5402, 24) or control[2] not in (0, 1) or
            control[3:6] != (24, 32, 0x100000) or
            control[6] >= 0x100000 or control[7] >= 0x100000):
        raise ValueError('invalid fixed SCP log control')
    available = (control[7] + 0x100000 - control[6]) % 0x100000
    if not available or len(mapping) < 32 + 0x100000:
        raise ValueError('empty or incomplete logger mapping')
    first = min(available, 0x100000 - control[6])
    return mapping[32 + control[6]:32 + control[6] + first] + mapping[32:32 + available - first]


def capture():
    factory = load('ereg_observe_live', FACTORY, FACTORY_HASH)
    core, device, pm, hardware = factory.hardware()
    series = load('ereg_observe_progress', BASE / 'pm-tools-v11b/pecm30-radio-sleep-series.py',
                  'b0d1e79e25892f0100ed9b239a7ae5c6410ab26defdd2ad7549b1231a4dabb92')
    device.startup.validate_reserved_memory()
    decoder_path = Path(__file__).resolve().with_name('capture-runtime-feature-once.py')
    device.radio.protected(decoder_path)
    decoder = load('second_lease_runtime_decoder', decoder_path, DECODER_HASH)
    if device.command(['systemctl', 'show', 'pecm30-ereg-PM-b-5521', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('PM controller is still live')
    with device.lock():
        before = hardware.snapshot()
        previous = BASE / ('EREG-PM-v11b-' + BOOT_ID)
        result = json.loads((previous / 'result.json').read_text())
        if (result['state'] != 'EREG5-new-debug-chain-real-RTC-and-native-progress-verified' or
                not result['deep']['real_sleep_verified'] or before['stats']['success'] != '10' or before['stats']['fail'] != '0' or
                before['invariants'] != json.loads((previous / 'final-health.json').read_text())['invariants']):
            raise ValueError('verified EREG5 RTC window or original owners changed')
        destination = BASE / ('observed-EREG-after-PM-v11-' + BOOT_ID)
        destination.mkdir(mode=0o700)
        pm.save(destination / 'before.json', before)
        result = {'boot_id': BOOT_ID, 'state': 'attempted-read-only', 'owner_instance': 'voltage-sync-v1-' + BOOT_ID,
                  'generation': 2, 'memory_written': False, 'AT_sent': False, 'data_enabled': False}
        try:
            with open('/dev/mem', 'rb', buffering=0) as descriptor:
                with mmap.mmap(descriptor.fileno(), 4096, flags=mmap.MAP_SHARED,
                               prot=mmap.PROT_READ, offset=0x8e0bb000) as mapping:
                    runtime = mapping[0x800:0x1000]
                    if mapping[0x800:0x1000] != runtime:
                        raise ValueError('runtime changed while reading')
                with mmap.mmap(descriptor.fileno(), 0x180000, flags=mmap.MAP_SHARED,
                               prot=mmap.PROT_READ, offset=0x8f100000) as mapping:
                    control = struct.unpack_from('<8I', mapping)
                    payload = logger_payload(control, mapping)
                    if struct.unpack_from('<8I', mapping) != control:
                        raise ValueError('SCP logger producer changed while reading; no cursor modification or retry')
            result['runtime'] = decoder.decode(runtime)
            result['logger'] = {'control': list(control), 'bytes': len(payload),
                                'CCISM_zero_length_errors': [line for line in payload.decode(errors='replace').splitlines()
                                                             if re.search(r'length\(0\)|ret\(-258\)', line)]}
            (destination / 'AP-runtime.bin').write_bytes(runtime)
            (destination / 'SCP-log.bin').write_bytes(payload)
            result['native_progress'] = series.native_progress(hardware, pm, destination)
            after = hardware.snapshot()
            if after['invariants'] != before['invariants']:
                raise ValueError('resource instance or native owners changed during observation')
            pm.save(destination / 'after.json', after)
            result['state'] = 'EREG5-after-RTC-readonly-runtime-logger-and-native-progress-captured'
            return result
        except BaseException as error:
            result.update(state='failed-readonly-observation-no-retry', error=str(error))
            raise
        finally:
            pm.save(destination / 'result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'memory_written': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the current second lease')
    result = capture()
    print(json.dumps({'state': result['state'], 'runtime_bytes': result['runtime']['bytes_used'],
                      'feature14': result['runtime']['features'][14], 'logger': result['logger']}, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
