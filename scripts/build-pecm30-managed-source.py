#!/usr/bin/env python3
"""Derive explicit managed/fallback profiles without modifying the frozen startup bundle."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / 'out/pecm30-md-voltage-sync-20261210/repeat-tools-v1/pecm30-md-generation2-start'
ORIGINAL_HASH = '7201ac8a07381d6b2cedbdf71d0377fcf4c0b9029cbef54a740db2ac519ccbad'
BASE = '/var/lib/pecm30-creg-state-20261210/managed-source-v1'
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
GENERATION4_BASE = '/var/lib/pecm30-creg-state-20261210/managed-source-generation5-v1'
GENERATION4_FACTORY = 'managed-fallback-tools-v1/pecm30-managed-source-fallback-state.py'
GENERATION4_FACTORY_HASH = '92300c8adc533ca96d33dc2a0712bf868d66e62df327a522528b5588ea8663d9'
GENERATION4_LTE = 'fallback-LTE-generation4-v1-' + BOOT_ID


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError('frozen runtime difference is not the exact reviewed delta')
    return text.replace(before, after)


def runtime_text(original, profile, base=BASE):
    if profile not in ('managed', 'fallback'):
        raise ValueError('unknown source-managed runtime profile')
    start = original.index('owner_parameters=/sys/module/pecm30_md_resource_owner/parameters\n')
    end = original.index('if [ "$cold_scp" = --cold-scp ]; then\n', start)
    source = original[:start] + (f'/usr/bin/python {base}/pecm30-managed-source-once.py --verify-start '
                                f'--profile {profile} --expect-boot-id {BOOT_ID}\n') + original[end:]
    source = replace_once(source, 'test "$(cat "$parameters/resource_generation")" = 2\n',
                          f'/usr/bin/python {base}/pecm30-managed-source-once.py --verify-live '
                          f'--profile {profile} --expect-boot-id {BOOT_ID}\n')
    return replace_once(source, 'at_tx_trace=0 at_rx_dump=0 fs_hdr_trace=1\n',
                        f'at_tx_trace=0 at_rx_dump=0 fs_hdr_trace=1 md_src_lock_en={int(profile == "managed")}\n')


def generation4_controller(source, evidence):
    names = ('generation4-result.json', 'generation4-before.json', 'generation4-after.json',
             'registration/result.json', 'registration/lte-modem.json', 'registration/restored-modem.json')
    documents = {name: json.loads((evidence / name).read_text()) for name in names}
    result, before, after = (documents[name] for name in names[:3])
    if (result['state'] != 'generation4-standard-MM-LTE-and-automatic-NR-roundtrip-verified' or
            result['generation'] != 4 or result['data_enabled'] or result['sleep_requested'] or result['owner_reloaded'] or
            documents['registration/result.json']['LTE_MM_mode_and_registration_verified'] is not True or
            before['owner'] != after['owner'] or before['owners'] != after['owners'] or
            before['stats'] != after['stats'] or before['records'] != after['records'] or
            after['owner']['generation'] != '4' or after['owner']['released_generation'] != '3' or
            after['owner']['fault_events'] != '0' or after['MD_source_lock_enabled'] != '0'):
        raise ValueError('actual generation-4 LTE predecessor is unproved')
    for name, technology, allowed in (('registration/lte-modem.json', 'lte', '4g'),
                                      ('registration/restored-modem.json', '5gnr', '2g, 3g, 4g, 5g')):
        modem = documents[name]
        generic, network = modem['generic'], modem['3gpp']
        if (technology not in generic['access-technologies'] or generic['state'] != 'registered' or generic['bearers'] or
                generic['current-modes'] != 'allowed: ' + allowed + '; preferred: none' or
                generic['signal-quality']['recent'] != 'yes' or int(generic['signal-quality']['value']) <= 0 or
                network['registration-state'] != 'home' or network['packet-service-state'] != 'attached'):
            raise ValueError('actual generation-4 LTE registration or NR restoration is unproved')
    records = {str(Path(BASE).parent / GENERATION4_LTE / name): hashlib.sha256((evidence / name).read_bytes()).hexdigest()
               for name in names}
    source = replace_once(source, 'INITIAL_GENERATION = 2\n', 'INITIAL_GENERATION = 4\n')
    source = replace_once(source, "BASE = Path('" + BASE + "')\n", "BASE = Path('" + GENERATION4_BASE + "')\n")
    source = replace_once(source, "FACTORY = BASE.parent / 'source-success-tools-v1/pecm30-source-clock-state.py'\n",
                          "FACTORY = BASE.parent / '" + GENERATION4_FACTORY + "'\n")
    source = replace_once(source, "FACTORY_HASH = '40a844d3cbf121331837f6fe7848375f5af4dcb469fcb32f3fd6f6a19941c172'\n",
                          "FACTORY_HASH = '" + GENERATION4_FACTORY_HASH + "'\n")
    source = replace_once(source, 'PREDECESSOR_RECORDS = {}\n', 'PREDECESSOR_RECORDS = ' + repr(records) + '\n')
    return replace_once(source, "TIMER = 'pecm30-managed-source-audit-v1-5521'\n",
                        "TIMER = 'pecm30-managed-source-generation5-audit-v1-5521'\n")


def build(destination, generation4_evidence=None):
    if hashlib.sha256(ORIGINAL.read_bytes()).hexdigest() != ORIGINAL_HASH:
        raise ValueError('frozen original runtime changed')
    controller = (ROOT / 'scripts/pecm30-managed-source-once.py').read_text()
    base = BASE
    if generation4_evidence is not None:
        controller = generation4_controller(controller, generation4_evidence)
        base = GENERATION4_BASE
    destination.mkdir(mode=0o700)
    (destination / 'pecm30-managed-source-once.py').write_text(controller)
    shutil.copyfile(ROOT / 'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.ko', destination / 'pecm30-scp-stop.ko')
    for profile in ('managed', 'fallback'):
        (destination / (profile + '-runtime')).write_text(runtime_text(ORIGINAL.read_text(), profile, base))
    pins = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in destination.iterdir()}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    for path in destination.iterdir():
        path.chmod(0o600)
    return pins


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--generation4-lte-evidence', type=Path)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.destination, arguments.generation4_lte_evidence), indent=2, sort_keys=True))
