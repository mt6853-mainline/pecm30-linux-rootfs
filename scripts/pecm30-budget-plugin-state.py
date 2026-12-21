#!/usr/bin/env python3
"""Observe the actually deployed recovery-budget plugin with the original providers and PM7 intact."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-recovery-budget-20261210')
PACKAGE = BASE / 'deploy-v1'
EVIDENCE = PACKAGE / ('upgrade-' + BOOT_ID)
CONTROLLER_HASH = 'cbd452cfa8cea333f6f176fbd23a3a5bbc3ed97fcdb35013323f72a1f506c9ea'
MANIFEST_HASH = '33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5'
RECORDS = {'baseline-PM7.json': '59822d8ed217b29a842fbbf872965370a27adb108d9235d1afbcb365819b4404',
           'accepted-bundle.json': 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8',
           'bundle/bundle.json': MANIFEST_HASH,
           'new-native-owner.json': '993a015ef2a836cf1f52515ed169a7e75410142c01ac53e37767576d5b24bf24',
           'MM-stop-restoration-2896.json': 'dd1753381229afd40ec93abe02fa3ea838d17b3f4c756c4597fc4516d10e38db',
           'EREG-policy-observed.json': '24ffb196a06759ae34692eb3cb92f22798af0a5c1b73ae50f7c33152dcc59b0c',
           'result.json': 'e047a2dca1fec685a0f4fee8af23fd9e10cf9a4fe76f53327964ddf7d967c76d',
           'before.json': '38e4de546cb2e91917572b7a2b68dc65f9b456bfb2a857fdacca8c5ec096a1d4',
           'after.json': '6d154047ba4a855b50b32b022b733fe38e3ce37faafff025ec8bc8087b13b294'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('actual budget-plugin observer dependency changed')
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def hardware():
    control = load('actual_budget_plugin_deployment', PACKAGE / 'upgrade-pecm30-recovery-budget.py', CONTROLLER_HASH)
    factory = control.load('budget_plugin_historical_PM7', control.FACTORY, control.FACTORY_HASH)
    core, device, pm, historical_reader = factory.hardware()
    for name, expected in RECORDS.items():
        path = PACKAGE / name if name in ('baseline-PM7.json', 'accepted-bundle.json', 'bundle/bundle.json') else EVIDENCE / name
        device.radio.protected(path)
        if digest(path) != expected:
            raise ValueError('actual budget-plugin deployment evidence changed: ' + name)
    device.radio.protected(EVIDENCE / 'accepted')
    if (EVIDENCE / 'accepted').read_bytes() or (EVIDENCE / 'rollback-attempt').exists() or (EVIDENCE / 'rolled-back.json').exists():
        raise ValueError('actual new plugin was not accepted without rollback')
    baseline = json.loads((PACKAGE / 'baseline-PM7.json').read_text())
    witness = json.loads((EVIDENCE / 'new-native-owner.json').read_text())
    native = control.load('budget_plugin_EREG_lease', PACKAGE / 'upgrade-pecm30-ereg-lease.py', control.LEASE_HASH)
    native.BOOT_ID = BOOT_ID
    backend = control.load('budget_plugin_modem_discovery', control.BACKEND, control.BACKEND_HASH)

    class Reader:
        def guard(self):
            radio = device.radio
            if digest(control.BASE / 'bundle.json') != MANIFEST_HASH or digest(control.TARGET) != control.PLUGIN_HASH:
                raise ValueError('actual deployed budget plugin or software identity changed')
            radio.verify_bundle()
            state = control.native_state(device, pm, baseline)
            for name, expected in (('MainPID', witness['MM_PID']), ('NRestarts', '0'), ('ActiveState', 'active')):
                if device.command(['systemctl', 'show', 'ModemManager', '-p', name, '--value']) != expected:
                    raise ValueError('actual new budget-plugin MM process changed')
            if Path('/proc', witness['MM_PID'], 'stat').read_text().rpartition(')')[2].split()[19] != witness['starttime']:
                raise ValueError('actual new budget-plugin MM starttime changed')
            if control.TARGET.stat().st_ino != witness['plugin_inode']:
                raise ValueError('actual installed plugin inode changed')
            maps = Path('/proc', witness['MM_PID'], 'maps').read_text().splitlines()
            if not any(line.split()[-1] == str(control.TARGET) and int(line.split()[4]) == witness['plugin_inode'] for line in maps):
                raise ValueError('actual MM no longer maps its witnessed plugin inode')
            owner_device = SimpleNamespace(owner=lambda: state['source']['owner'])
            if native.require_durable_lease(owner_device, witness['MM_PID']) != witness['lease']:
                raise ValueError('actual new native EREG lease changed')
            if control.MASK.exists() or control.MASK.is_symlink():
                raise ValueError('MM still has a runtime deployment mask')
            for unit in ('pecm30-budget-deploy-v1-86fd', control.TIMER + '.timer'):
                if device.command(['systemctl', 'show', unit, '-p', 'ActiveState', '--value']) != 'inactive':
                    raise ValueError('budget deployment or its rollback timer is still live')
            for name, expected in pm.EXPECTED.items():
                if device.read(pm.PARAMETERS / name) != expected:
                    raise ValueError('native transport or PM cleanup changed')
            return state

        def snapshot(self):
            state = self.guard()
            modem = backend.modem_snapshot(device)
            quality = modem['generic']['signal-quality']
            if quality['recent'] != 'yes' or int(quality['value']) <= 0:
                raise ValueError('new native MM has no fresh positive signal')
            owners = {'ModemManager': {'MainPID': witness['MM_PID'], 'starttime': witness['starttime'], 'NRestarts': '0'},
                      'pecm30-gsm-mux': {'MainPID': '2867', 'starttime': '4212', 'NRestarts': '0'}}
            parameters = {name: device.read(pm.PARAMETERS / name) for name in
                          (*pm.EXPECTED, *pm.COUNTERS, 'at_tty_tx_sent_bytes', 'at_rx_bytes')}
            return {'owner': state['source']['owner'], 'source': state['source'], 'owners': owners,
                    'records': state['invariants']['records'], 'invariants': state['invariants'],
                    'parameters': parameters, 'stats': state['stats'], 'modem': modem,
                    'plugin_sha256': control.PLUGIN_HASH, 'manifest_sha256': MANIFEST_HASH,
                    'native_budget_plugin_deployed': True, 'new_software_cold_boot_verified': False,
                    'new_sleep_requested': False}

    return core, device, pm, Reader()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'new_sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the actual deployed budget-plugin boot')
    core, device, pm, reader = hardware()
    with device.lock():
        print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
