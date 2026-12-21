#!/usr/bin/env python3
"""Prepare the own-device SCP template only on the captured failed, MD-off boot."""

import argparse
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import shutil
import struct


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
BOOT_ID = 'b7a7dd4e-3242-46fa-8a20-82f684144234'
BASELINE_HASH = '2df9c97901827e9beaf676489f72211b45ddc111a136ab319a0a16838d524d3c'
MODULE_HASH = 'a064a13f179ed4c3acf63662ef4cdae2a3d88d69d117f82d68f3e66489ef7589'
WRAPPER_HASH = 'dd87931a48de2bbf2450562ef6362dcf23f53a598f6c59f18d886a7e2260ea5e'
TEMPLATE_HASH = 'bfa285e62558eaad1b8ed8a21870de1581b66583d090e02c5f09538f6f3183ed'
RADIO_HASH = '8e44f83036b304765f0f54ba408037476b07da9a644d7e30bd408c4e78f2552b'
SNAPSHOT = Path('/var/lib/pecm30-scp-latency-20261209/controlled-handoff-once.py')
SNAPSHOT_HASH = '16e56c82746b2d6b1d5038a3733138a5c335a29190d3b29c9f3fc12298a1847e'
CHANGED = {'assets/scp-pwr2.ko', 'assets/pecm30-md-runtime-test', 'assets/pins.json'}
UTILITIES = {'upgrade-pecm30-radio-plugin.py': '19c53b64c71c9a3647f9df00135e0c050ce7f47bd1f982ec8358f9abe1128051',
             'upgrade-pecm30-radio-boundaries.py': 'e6a536a92c63da9c9b591a2f8d6c7e3b07c3d2f36559568b971cf7feeacae8a9'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def load_radio():
    if digest(BASE / 'pecm30-radio-boot.py') != RADIO_HASH:
        raise ValueError('accepted radio verifier changed')
    return load('template_radio', BASE / 'pecm30-radio-boot.py')


def utilities(radio):
    for name, expected in UTILITIES.items():
        radio.protected(SOURCE / name)
        if digest(SOURCE / name) != expected:
            raise ValueError('accepted transaction utility changed')
    return (load('template_lock', SOURCE / 'upgrade-pecm30-radio-plugin.py'),
            load('template_exchange', SOURCE / 'upgrade-pecm30-radio-boundaries.py'))


def guard(radio, boot_id):
    if boot_id != BOOT_ID or radio.identity() != boot_id:
        raise ValueError('only the captured failed SCP boot may be prepared')
    radio.data_guard()
    for name in ('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_probe', 'pecm30_scp_logger', 'pecm30_scp_sensor_event', 'n_gsm'):
        if (Path('/sys/module') / name).exists():
            raise ValueError('radio owner exists: ' + name)
    for unit in ('pecm30-radio-start', 'pecm30-radio-ready', 'ModemManager', 'pecm30-gsm-mux'):
        if radio.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != '0':
            raise ValueError('native startup or transport owner remains')
    if radio.command(['systemctl', 'show', 'pecm30-radio-start', '-p', 'ActiveState', '--value']) != 'failed':
        raise ValueError('the original failed startup is no longer authoritative')
    kernel = json.loads((BASE / 'runs' / boot_id / 'kernel.json').read_text())
    attempt = json.loads((BASE / 'assets/runs' / boot_id / 'result.json').read_text())
    if (kernel['boot_id'] != boot_id or kernel['state'] != 'failed-no-automatic-retry' or
            attempt['state'] != 'failed-no-automatic-retry' or attempt['modem_start_authorized'] is not False):
        raise ValueError('MD must not have been released on the failed boot')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if radio.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('automatic sleep policy changed')
    if (Path('/sys/power/freeze_filesystems').read_text().strip() != '0' or
            '[none]' not in Path('/sys/power/pm_test').read_text().split() or
            Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip() not in ('', '0')):
        raise ValueError('unreviewed PM or RTC state')
    radio.protected(SNAPSHOT)
    if digest(SNAPSHOT) != SNAPSHOT_HASH:
        raise ValueError('accepted off-state observer changed')
    snapshot = load('template_off_snapshot', SNAPSHOT)
    snapshot.verify_off(snapshot.snapshot())
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with mmap.mmap(descriptor.fileno(), 4096, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ, offset=0x10730000) as mapping:
            if struct.unpack_from('<I', mapping, 0)[0] & 1:
                raise ValueError('SCP is not held under reset')


def validate_change(current, candidate):
    if set(candidate) != set(current) | {'scp_sensor_template'} or candidate['scp_sensor_template'] != TEMPLATE_HASH:
        raise ValueError('unexpected sensor-template metadata')
    if any(current[name] != candidate[name] for name in set(current) - {'files'}):
        raise ValueError('original ownership, firmware policy or installed software changed')
    if set(current['files']) != set(candidate['files']):
        raise ValueError('asset inventory changed')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'][name]}
    if (changed != CHANGED or candidate['files']['assets/scp-pwr2.ko'] != MODULE_HASH or
            candidate['files']['assets/pecm30-md-runtime-test'] != WRAPPER_HASH):
        raise ValueError('only the reviewed SCP module, wrapper and pins may change')


def rollback(boot_id):
    evidence = SOURCE / ('template-' + boot_id)
    if not evidence.exists():
        return
    radio = load_radio()
    utility, exchange = utilities(radio)
    with utility.transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        guard(radio, boot_id)
        before = json.loads((evidence / 'before.json').read_text())
        previous = evidence / 'previous-bundle'
        current = digest(BASE / 'bundle.json')
        if before['old_manifest_hash'] != BASELINE_HASH:
            raise ValueError('rollback baseline changed')
        if current == before['new_manifest_hash'] and digest(previous / 'bundle.json') == BASELINE_HASH:
            exchange.exchange(BASE, previous)
        elif current != BASELINE_HASH:
            raise ValueError('unrecognized deployment; refusing rollback')
        radio.verify_bundle()
        (evidence / 'rolled-back').touch(exist_ok=True)


def upgrade(boot_id, execute=False):
    radio = load_radio()
    guard(radio, boot_id)
    if digest(BASE / 'bundle.json') != BASELINE_HASH:
        raise ValueError('the q6-only failed baseline changed')
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    pins = json.loads((BASE / 'assets/pins.json').read_text())
    pins.update({'scp-pwr2.ko': MODULE_HASH, 'pecm30-md-runtime-test': WRAPPER_HASH})
    if json.loads((SOURCE / 'bundle/assets/pins.json').read_text()) != pins:
        raise ValueError('unrelated startup pins changed')
    utility, exchange = utilities(radio)
    result = {'boot_id': boot_id, 'state': 'template-preflight-passed-MD-off-not-loaded',
              'reset_sent': False, 'data_enabled': False, 'IMU_owner_changed': False}
    if not execute:
        return result
    evidence = SOURCE / ('template-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    previous = evidence / 'previous-bundle'
    shutil.copytree(BASE, previous)
    for name in CHANGED | {'bundle.json'}:
        utility.atomic_copy(SOURCE / 'bundle' / name, previous / name)
    radio.verify_bundle(previous)
    before = {'boot_id': boot_id, 'old_manifest_hash': BASELINE_HASH,
              'new_manifest_hash': digest(previous / 'bundle.json')}
    (evidence / 'before.json').write_text(json.dumps(before, indent=2) + '\n')
    os.sync()
    timer = 'pecm30-sensor-template-rollback-' + boot_id[:8]
    try:
        radio.command(['systemd-run', '--unit=' + timer, '--on-active=240s', '--timer-property=AccuracySec=1s',
                       '/usr/bin/python3', str(Path(__file__).resolve()), '--rollback', '--expect-boot-id', boot_id])
        with utility.transaction_lock(evidence):
            guard(radio, boot_id)
            if digest(BASE / 'bundle.json') != BASELINE_HASH:
                raise ValueError('baseline changed before exchange')
            exchange.exchange(BASE, previous)
            radio.verify_bundle()
            guard(radio, boot_id)
            if digest(BASE / 'bundle.json') != before['new_manifest_hash']:
                raise ValueError('baseline changed during exchange')
            result.update(state='template-assets-prepared-not-loaded', previous_bundle=str(previous))
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
        radio.command(['systemctl', 'stop', timer + '.timer'])
        return result
    finally:
        rollback(boot_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only or arguments.rollback):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'data_enabled': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the captured failed boot')
    if arguments.rollback:
        rollback(arguments.expect_boot_id)
    else:
        print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
