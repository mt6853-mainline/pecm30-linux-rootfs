#!/usr/bin/python3
"""Offline checks for the boot-time automatic IMS registration gate and NV baseline rotation."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


SPEC = importlib.util.spec_from_file_location('boot_register', Path(__file__).with_name('pecm30-ims-boot-register.py'))
M = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = M
SPEC.loader.exec_module(M)
M.OWNER = os.geteuid()

PARAMETERS = {'md_exceptions': '0', 'svc_irq_fault': '0', 'svc_pm_fault': '0', 'at_tty_tx_fault': '0',
              'fs_write_inplace': '0', 'ims_stop_stage': '0', 'ims_stop_error': '0', 'rpc_lhif_requests': '0',
              'ccism_hs2_seen': 'Y', 'svc_irq_active': 'Y', 'speech_port': 'Y', 'ims_speech_state': 'claimed-idle'}
STATUS = {'configuration-control': {'mode': 'passive'},
          'speech-audio': {'cold-platform': {'state': 'claimed-idle'}}}
PROPERTIES = {('', 'State'): 8, ('', 'AccessTechnologies'): 16384, ('.Modem3gpp', 'RegistrationState'): 1,
              ('.Modem3gpp', 'PacketServiceState'): 2, ('', 'Bearers'): [], ('.Voice', 'Calls'): []}
CHECKS = []


def check(name, condition):
    CHECKS.append(name)
    if not condition:
        raise AssertionError(name)


class Result:
    def __init__(self, stdout, returncode=0, stderr=''):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


def fake_run(state=None, properties=None, fail=None):
    state = dict(STATUS) if state is None else state
    properties = dict(PROPERTIES) if properties is None else properties

    def run(argv, **kwargs):
        if fail:
            return Result(json.dumps(fail(argv)))
        if '-p' in argv or 'get-property' in argv:
            if 'show' in argv:
                return Result('')
            index = argv.index('get-property')
            suffix, name = argv[index + 3][len('org.freedesktop.ModemManager1.Modem'):], argv[index + 4]
            return Result(json.dumps({'type': 'x', 'data': properties[(suffix, name)]}))
        return Result(json.dumps({'type': 'a{sv}', 'data': [state]}))
    return run


def tree(root):
    (root / 'proc/sys/kernel/random').mkdir(parents=True)
    (root / 'proc/sys/kernel/random/boot_id').write_text('11111111-2222-3333-4444-555555555555\n')
    (root / 'proc/cmdline').write_text('androidboot.serialno=PECM30TEST000001 pecm30.radio=1 console=tty0\n')
    for name, value in PARAMETERS.items():
        path = root / 'sys/module/pecm30_md_loader/parameters' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + '\n')
    (root / 'sys/class/net').mkdir(parents=True)
    (root / 'var/lib').mkdir(parents=True)
    (root / 'run').mkdir()
    for group in ('ims-notification', 'ims-control', 'apn'):
        (root / 'run' / ('pecm30-' + group)).mkdir()


def mutate(root, name, value):
    (root / 'sys/module/pecm30_md_loader/parameters' / name).write_text(value + '\n')


def main():
    base = Path(tempfile.mkdtemp(prefix='pecm30-boot-register-'))
    try:
        root = base / 'root'
        tree(root)
        ready = M.readiness(root, fake_run())
        check('ready-access', ready == {'access': 16384})

        for name, value in (('rpc_lhif_requests', '1'), ('ims_speech_state', 'unconfirmed'), ('ims_stop_stage', '2')):
            mutate(root, name, value)
            try:
                M.readiness(root, fake_run())
                check('gate-' + name, False)
            except ValueError:
                check('gate-' + name, True)
            mutate(root, name, PARAMETERS[name])
        (root / 'sys/class/net/ccmni0').write_text('')
        try:
            M.readiness(root, fake_run())
            check('gate-ccmni', False)
        except ValueError:
            check('gate-ccmni', True)
        (root / 'sys/class/net/ccmni0').unlink()
        (root / 'run/pecm30-apn/lease').write_text('')
        try:
            M.readiness(root, fake_run())
            check('gate-lease', False)
        except ValueError:
            check('gate-lease', True)
        (root / 'run/pecm30-apn/lease').unlink()
        for suffix, name, bad in (('.Modem3gpp', 'RegistrationState', 2), ('.Modem3gpp', 'PacketServiceState', 1),
                                  ('', 'AccessTechnologies', 1024), ('', 'State', 4)):
            properties = dict(PROPERTIES)
            properties[(suffix, name)] = bad
            try:
                M.readiness(root, fake_run(properties=properties))
                check('gate-' + name, False)
            except ValueError:
                check('gate-' + name, True)
        try:
            M.readiness(root, fake_run(state={'configuration-control': {'mode': 'registered'},
                                              'speech-audio': {'cold-platform': {'state': 'claimed-idle'}}}))
            check('gate-control', False)
        except ValueError:
            check('gate-control', True)
        try:
            M.readiness(root, fake_run(state={'configuration-control': {'mode': 'passive'},
                                              'speech-audio': {'cold-platform': {'state': 'unconfirmed'}}}))
            check('gate-speech', False)
        except ValueError:
            check('gate-speech', True)

        devices = {}
        for name in M.DEVICES:
            path = base / ('block-' + name)
            path.write_bytes(name.encode() * 4096)
            devices[name] = str(path)
            block = root / 'sys/class/block' / Path(devices[name]).name
            block.mkdir(parents=True)
            (block / 'ro').write_text('1\n')
        boot = '11111111-2222-3333-4444-555555555555'
        target = root / M.BASELINE.relative_to('/')
        first = M.record_baseline(root, boot, 'test', devices)
        check('baseline-created', not first['reused'] and target.exists())
        check('baseline-mode', stat.S_IMODE(target.stat().st_mode) == 0o600)
        record = json.loads(target.read_text())
        check('baseline-schema', record['schema'] == 'pecm30-ims-native-nv-baseline-v1' and
              record['boot'] == boot and record['serial'] == 'PECM30TEST000001' and record['boot_automatic'] is True)
        reused = M.record_baseline(root, boot, 'test', devices)
        check('baseline-reused', reused['reused'] is True)
        (base / 'block-nvdata').write_bytes(b'changed data')
        try:
            M.record_baseline(root, boot, 'test', devices)
            check('baseline-drift', False)
        except ValueError:
            check('baseline-drift', True)
        second = M.record_baseline(root, '99999999-2222-3333-4444-555555555555', 'test', devices)
        check('baseline-rotated', second['rotated'] is True and second['changed'] == ['nvdata'])
        check('baseline-previous', target.with_name(target.name + '.previous').exists())
        (root / 'sys/class/block' / Path(devices['nvcfg']).name / 'ro').write_text('0\n')
        try:
            M.record_baseline(root, '88888888-2222-3333-4444-555555555555', 'test', devices)
            check('baseline-readonly', False)
        except ValueError:
            check('baseline-readonly', True)

        mutate(root, 'rpc_lhif_requests', '1')
        ticks = iter([0, 1, 2, 3, 4, 5, 6])
        try:
            M.wait_ready(root, 1, fake_run(), clock=lambda: next(ticks), sleep=lambda _: None)
            check('wait-deadline', False)
        except ValueError:
            check('wait-deadline', True)
    finally:
        shutil.rmtree(base)
    print(json.dumps(dict(checks=len(CHECKS), passed=len(CHECKS)), sort_keys=True))


if __name__ == '__main__':
    main()
