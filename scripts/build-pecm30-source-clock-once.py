#!/usr/bin/env python3
"""Package a single source probe with an independently gated generation-3 recovery runtime."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / 'out/pecm30-md-voltage-sync-20261210/repeat-tools-v1/pecm30-md-generation2-start'
ORIGINAL_HASH = '7201ac8a07381d6b2cedbdf71d0377fcf4c0b9029cbef54a740db2ac519ccbad'
DESTINATION = Path('/var/lib/pecm30-creg-state-20261210/source-request-v1')
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'


def runtime_text(original):
    start = original.index('owner_parameters=/sys/module/pecm30_md_resource_owner/parameters\n')
    end = original.index('if [ "$cold_scp" = --cold-scp ]; then\n', start)
    expected = '''owner_parameters=/sys/module/pecm30_md_resource_owner/parameters
test "$(cat "$owner_parameters/available")" = Y
test "$(cat "$owner_parameters/generation")" = 1
test "$(cat "$owner_parameters/released_generation")" = 1
test "$(cat /sys/module/pecm30_md_resource_owner/refcnt)" = 0
for parameter in stage clock_enables rail_enables source_touched fault_events last_error source_users source_error source_requests_on source_requests_off; do
	test "$(cat "$owner_parameters/$parameter")" = 0
done
for parameter in pinned client_ready source_pending source_awake release_attempted; do
	test "$(cat "$owner_parameters/$parameter")" = N
done
'''
    if original[start:end] != expected:
        raise ValueError('original generation-2 resource-release gate differs')
    guard = (f'/usr/bin/python {DESTINATION}/pecm30-source-clock-once.py --verify-released '
             f'--expect-boot-id {BOOT_ID}\n')
    source = original[:start] + guard + original[end:]
    before = 'test "$(cat "$parameters/resource_generation")" = 2\n'
    if source.count(before) != 1:
        raise ValueError('original actual HS2 generation check changed')
    return source.replace(before, 'test "$(cat "$parameters/resource_generation")" = 3\n')


def build(destination):
    if hashlib.sha256(ORIGINAL.read_bytes()).hexdigest() != ORIGINAL_HASH:
        raise ValueError('frozen generation-2 runtime source changed')
    destination.mkdir(mode=0o700)
    sources = {'pecm30-source-clock-once.py': ROOT / 'scripts/pecm30-source-clock-once.py',
               'pecm30-md-source-probe.ko': ROOT / 'artifacts/pecm30-md-source-probe-20261210/module/pecm30-md-source-probe.ko',
               'pecm30-scp-stop.ko': ROOT / 'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.ko'}
    for name, path in sources.items():
        shutil.copyfile(path, destination / name)
        (destination / name).chmod(0o600)
    (destination / 'pecm30-md-generation3-start').write_text(runtime_text(ORIGINAL.read_text()))
    pins = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in destination.iterdir()}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    return pins


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    print(json.dumps(build(parser.parse_args().destination), indent=2, sort_keys=True))
