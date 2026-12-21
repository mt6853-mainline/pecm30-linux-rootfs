#!/usr/bin/env python3
"""Seal the actually accepted budget-plugin cold boot with its fresh native owners, providers and PM0."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BOOT_ID = 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'
BASE = '/var/lib/pecm30-recovery-budget-20261210/cold-observe-v1'
RECEIPT = ROOT / 'artifacts/pecm30-md-recovery-20261210/budget-coldboot-host-v1/new-boot-accepted.json'
RECEIPT_HASH = '9ccdd8b01dc8c6b433eb76e0240683ab878859554fb19580f3c9818a883f46cb'
PLUGIN_HASH = '8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100'
MODULES = {'pecm30_md_resource_owner': 43669, 'pecm30_md_loader': 44378, 'scp_pwr2': 44047,
           'pecm30_scp_logger': 44259, 'pecm30_scp_sensor_event': 44329, 'n_gsm': 44838}
OWNERS = {'ModemManager': ('2924', '4133'), 'pecm30-gsm-mux': ('2877', '4050')}
RECORDS = {'runs/' + BOOT_ID + '/kernel.json': '6b9e9812f246746a74a77ef790835fa0db95b1d53a23dd9ae915f90b9cce5fb8',
           'runs/' + BOOT_ID + '/registered.json': '149017dea1a35bd93108af7283783de5efd4534c626a657ebd9a2041101ea73d',
           'assets/runs/' + BOOT_ID + '/brom.json': 'e88d6a6efc62760f2ce95163b9bb46baa2751bffa10afc014913a9aeed3386e2'}
NATIVE_GUARD = '''            plugin = Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')
            native = proof['budget_plugin']
            if digest(plugin) != 'PLUGIN_HASH_VALUE' or plugin.stat().st_ino != native['inode']:
                raise ValueError('actual cold budget plugin changed')
            mappings = Path('/proc', native['MM_PID'], 'maps').read_text().splitlines()
            if not any(line.split()[-1] == str(plugin) and int(line.split()[4]) == native['inode'] for line in mappings):
                raise ValueError('actual cold MM no longer maps the witnessed budget plugin')
            source = radio.load_startup().SOURCE_POLICY.observe('online-idle')
            current_lease = lease.require_durable_lease(SimpleNamespace(owner=lambda: source['owner']), native['MM_PID'])
            if current_lease != native['lease']:
                raise ValueError('actual cold native EREG lease changed')
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('actual cold observer specialization site changed')
    return source.replace(before, after)


def assignment(source, name, next_name, value):
    start, end = source.index(name + ' = '), source.index('\n' + next_name + ' = ')
    return source[:start] + name + ' = ' + repr(value) + source[end:]


def build(destination):
    original = ROOT / 'scripts/pecm30-source-cold-state.py'
    if digest(original) != '58880a975d1980c66ebfb5b9e69b6cff9084bea9ed4ae3ec66d04f04afe1b185' or digest(RECEIPT) != RECEIPT_HASH:
        raise ValueError('actual cold receipt or frozen observer changed')
    proof = json.loads(RECEIPT.read_text())
    if (proof['boot_id'] != BOOT_ID or proof['stats']['success'] != '0' or
            proof['budget_plugin']['sha256'] != PLUGIN_HASH or not proof['budget_plugin']['mapped'] or
            not proof['budget_plugin']['native_EREG5'] or proof['budget_plugin']['MM_PID'] != OWNERS['ModemManager'][0]):
        raise ValueError('actual complete new-plugin cold boot is unproved')
    source = original.read_text()
    source = replace(source, '86fddef6-2174-497c-8e7f-bdc8b8f74797', BOOT_ID)
    source = replace(source, '/var/lib/pecm30-source-coldboot-20261210/observe-v1', BASE)
    source = replace(source, 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8', proof['manifest_sha256'])
    source = replace(source, '2e22500fa3cc4bb430309791abd1464449684cb8beae76971b0b6473f7ff4131', RECEIPT_HASH)
    source = assignment(source, 'OWNERS', 'MODULES', OWNERS)
    source = assignment(source, 'MODULES', 'RECORDS', MODULES)
    source = assignment(source, 'RECORDS', 'MD', RECORDS)
    source = replace(source, "    pm.BOOT_ID, pm.MANIFEST_HASH, pm.RADIO_HASH = BOOT_ID, MANIFEST_HASH, RADIO_HASH",
                     "    pm.BOOT_ID, pm.MANIFEST_HASH, pm.RADIO_HASH = BOOT_ID, MANIFEST_HASH, RADIO_HASH\n"
                     "    lease_path = Path('/var/lib/pecm30-recovery-budget-20261210/deploy-v1/upgrade-pecm30-ereg-lease.py')\n"
                     "    radio.protected(lease_path)\n"
                     "    lease = load('budget_cold_verified_native_lease', lease_path,\n"
                     "                 '747f1d0dd6641fb49be72726aec7465ccac49dd2c798a93f144de203519c3fd6')\n"
                     "    lease.BOOT_ID = BOOT_ID")
    source = replace(source, '            for name in pm.COUNTERS:\n', NATIVE_GUARD.replace('PLUGIN_HASH_VALUE', PLUGIN_HASH) + '            for name in pm.COUNTERS:\n')
    source = replace(source, "int(source['owner']['source_requests_on']) < 7035", "int(source['owner']['source_requests_on']) < " + proof['source']['owner']['source_requests_on'])
    compile(source, 'pecm30-budget-cold-state.py', 'exec')
    destination.resolve().relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700)
    path = destination / 'pecm30-budget-cold-state.py'
    path.write_text(source)
    shutil.copyfile(RECEIPT, destination / 'new-boot-accepted.json')
    pins = {entry.name: digest(entry) for entry in destination.iterdir()}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    for entry in destination.iterdir():
        entry.chmod(0o600)
    return pins


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
