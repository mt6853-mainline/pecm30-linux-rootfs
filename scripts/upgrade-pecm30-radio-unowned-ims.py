#!/usr/bin/env python3
"""Prepare the q6 receiver using the accepted atomic transaction, without reloading live owners."""

import hashlib
import importlib.util
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
BOOT_ID = '3c8a063c-4e88-4127-b4d5-886813917efe'
BASELINE_HASH = '71be2f0a7c08efcc0c886ffc9111135b555eea8f411050da4dc88bb9812d62ee'
MODULE_HASH = '5b15498898e7e6d4ee95565159d219114491a8c603df3087f0cc1461336c40bc'
WRAPPER_HASH = 'bf0c3f62938e2faca168f762312c5ef1ad028966639c86251af00a4d0d9e6958'
TRANSACTION_HASH = 'cbadbc56590be50eef32ffa33e1464ae6cc827319b240c53ef2b0d8d0e4bf4c8'
CHANGED = {'assets/pecm30-md-loader.ko', 'assets/pins.json'}
POLICY = 'stock-unopened-drop-only'


def validate_change(current, candidate):
    if set(candidate) != set(current) | {'unowned_ims_rx'} or candidate['unowned_ims_rx'] != POLICY:
        raise ValueError('only the explicit unopened IMS policy may be added')
    for name in set(current) - {'files'}:
        if current[name] != candidate[name] or type(current[name]) is not type(candidate[name]):
            raise ValueError('existing metadata or installed software changed: ' + name)
    if set(current['files']) != set(candidate['files']):
        raise ValueError('asset inventory changed')
    changed = {name for name in current['files'] if current['files'][name] != candidate['files'][name]}
    if (changed != CHANGED or candidate['files']['assets/pecm30-md-loader.ko'] != MODULE_HASH or
            candidate['files']['assets/pecm30-md-runtime-test'] != WRAPPER_HASH):
        raise ValueError('only the reviewed q6 module and its pins may change')


def guard(radio, boot_id):
    if boot_id != BOOT_ID or radio.identity() != boot_id:
        raise ValueError('only the accepted async-TTY boot may be prepared')
    radio.data_guard()
    parameters = Path('/sys/module/pecm30_md_loader/parameters')
    expected = {'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_irq_fault': '0', 'svc_pm_fault': '0',
                'svc_pm_preparing': 'N', 'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N',
                'at_tty_tx_fault': '0', 'at_tty_tx_cancelled_bytes': '0', 'md_exceptions': '0',
                'md_src_held': '0', 'ccism_hs2_seen': 'Y', 'ccism_scp_supported': 'N',
                'ccism_done': '0', 'runtime_bytes': '848'}
    if any((parameters / name).read_text().strip() != value for name, value in expected.items()):
        raise ValueError('live async-TTY, stock runtime or PM state changed')
    if ((parameters / 'ims_rx_unowned_frames').exists() or Path('/sys/module/pecm30_scp_probe').exists() or
            int((parameters / 'at_tty_tx_sent_bytes').read_text()) <= 0):
        raise ValueError('unexpected module owner or missing native TTY traffic')
    for target in ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target'):
        if radio.command(['systemctl', 'show', target, '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('sleep must remain masked')
    if (Path('/sys/power/freeze_filesystems').read_text().strip() != '0' or
            '[none]' not in Path('/sys/power/pm_test').read_text().split() or
            Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip() not in ('', '0')):
        raise ValueError('filesystem freeze, PM debug or RTC owner changed')


def transaction():
    path = SOURCE / 'upgrade-pecm30-radio-async-tx.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != TRANSACTION_HASH:
        raise ValueError('accepted atomic transaction changed')
    specification = importlib.util.spec_from_file_location('ims_atomic_transaction', path)
    shared = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(shared)
    shared.SOURCE = SOURCE
    shared.__file__ = __file__
    shared.BASELINE_HASH = BASELINE_HASH
    shared.MODULE_HASH = MODULE_HASH
    shared.WRAPPER_HASH = WRAPPER_HASH
    shared.CHANGED = CHANGED
    shared.guard = guard
    shared.validate_change = validate_change
    return shared


def load_radio():
    return transaction().load_radio()


def utilities(radio):
    return transaction().utilities(radio)


if __name__ == '__main__':
    import os

    os.umask(0o077)
    transaction().main()
