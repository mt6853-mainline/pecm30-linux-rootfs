#!/usr/bin/env python3
"""Capture full native MUX traffic once without opening AT ports or requesting sleep."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SERIAL = 'PECM30TEST000001'
BASE = Path('/var/lib/pecm30-creg-state-20261210')
EVIDENCE = BASE / ('passive-full-MUX-v1-' + BOOT_ID)
FACTORY = BASE / 'logind-tools-v16/pecm30-logind-long-state.py'
FACTORY_HASH = '02eb43e19dc1fd0e95071cf0b3164a1ef2a227330253326d753fd5a36cb3d5a6'
MODULE = Path('/var/lib/pecm30-radio-startup/n_gsm.ko')
MODULE_HASH = '6d45a1d46d341e4adec3d47169cce236e3981a45eaa35070320cfe916b78e94c'
PARAMETER = Path('/sys/module/n_gsm/parameters/debug')
MD = Path('/sys/module/pecm30_md_loader/parameters')
TIMER = 'pecm30-full-MUX-restore-v1-5521'
DURATION = 180


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protected(path, directory=False):
    metadata = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if metadata.st_uid or metadata.st_mode & 0o022 or not expected(metadata.st_mode):
        raise ValueError('untrusted passive capture path: ' + str(path))
    for parent in path.parents:
        metadata = parent.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError('untrusted passive capture parent')


def identity():
    if (os.geteuid() or Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT_ID or
            'androidboot.serialno=' + SERIAL not in Path('/proc/cmdline').read_text().split() or
            (MD / 'resource_generation').read_text().strip() != '2' or
            Path('/sys/module/n_gsm/initstate').read_text().strip() != 'live'):
        raise ValueError('passive capture target, boot, generation or native MUX changed')
    protected(MODULE)
    if digest(MODULE) != MODULE_HASH:
        raise ValueError('reviewed native MUX module changed')


def command(arguments):
    return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=30).strip()


def save(path, value):
    with path.open('x') as destination:
        destination.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        destination.flush()
        os.fsync(destination.fileno())


def ownership():
    return {'boot_id': BOOT_ID, 'serial': SERIAL, 'generation': 2, 'parameter': str(PARAMETER),
            'original': '0', 'temporary': '4', 'controller_sha256': digest(Path(__file__).resolve())}


def restore():
    identity()
    protected(EVIDENCE, directory=True)
    lease = EVIDENCE / 'ownership.json'
    protected(lease)
    if json.loads(lease.read_text()) != ownership():
        raise ValueError('passive capture restoration ownership changed')
    current = PARAMETER.read_text().strip()
    if current not in ('0', '4'):
        raise ValueError('native MUX debug now belongs to another owner; not changed')
    if current == '4':
        PARAMETER.write_text('0\n')
    if PARAMETER.read_text().strip() != '0':
        raise ValueError('passive capture debug restoration failed')
    marker = EVIDENCE / 'restored.json'
    if not marker.exists():
        save(marker, {'debug': '0', 'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME)})


def physical():
    names = ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events', 'md_exceptions')
    return {name: int((MD / name).read_text().strip()) for name in names}


def clock():
    return {'boottime_ns': time.clock_gettime_ns(time.CLOCK_BOOTTIME),
            'monotonic_ns': time.monotonic_ns()}


def factory():
    protected(FACTORY)
    if digest(FACTORY) != FACTORY_HASH:
        raise ValueError('sealed PM17/modem7 observer changed')
    specification = importlib.util.spec_from_file_location('passive_full_mux_current', FACTORY)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module.hardware()


def interrupted(number, frame):
    raise RuntimeError('passive capture interrupted: ' + str(number))


def run(execute=False):
    identity()
    core, device, pm, reader = factory()
    with device.lock():
        before = reader.snapshot()
        if PARAMETER.read_text().strip() != '0' or (MD / 'at_rx_dump').read_text().strip() != '0':
            raise ValueError('another native MUX or physical trace owner exists')
        if EVIDENCE.exists():
            raise ValueError('this once-only passive capture was already attempted')
        if not execute:
            return {'state': 'full-MUX-passive-preflight-passed', 'hardware_changed': False}
        protected(BASE, directory=True)
        EVIDENCE.mkdir(mode=0o700)
        save(EVIDENCE / 'before.json', before)
        save(EVIDENCE / 'ownership.json', ownership())
        result = {'state': 'attempted-once-no-retry', 'commands_sent': False, 'raw_TTY_opened': False,
                  'sleep_requested': False, 'data_enabled': False, 'duration_seconds': DURATION}
        failure = None
        armed = False
        try:
            for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(number, interrupted)
            command(['systemd-run', '--unit=' + TIMER, '--on-active=240s', '--timer-property=AccuracySec=1s',
                     '/usr/bin/python', str(Path(__file__).resolve()), '--restore', '--expect-boot-id', BOOT_ID])
            armed = True
            save(EVIDENCE / 'start.json', {'clock': clock(), 'physical': physical()})
            (EVIDENCE / 'enable-attempt').touch(exist_ok=False)
            PARAMETER.write_text('4\n')
            if PARAMETER.read_text().strip() != '4':
                raise ValueError('native MUX data-only debug was not enabled')
            time.sleep(DURATION)
        except BaseException as error:
            failure = error
            result.update(state='failed-no-retry', error=str(error))
        finally:
            try:
                restore()
                save(EVIDENCE / 'end.json', {'clock': clock(), 'physical': physical()})
                if armed:
                    command(['systemctl', 'stop', TIMER + '.timer'])
                (EVIDENCE / 'dmesg.log').write_text(command(['dmesg', '--color=never']) + '\n')
                after = reader.snapshot()
                save(EVIDENCE / 'after.json', after)
                if after['invariants'] != before['invariants']:
                    raise ValueError('passive capture changed original native or resource owners')
                if failure is None:
                    result['state'] = 'full-MUX-passive-window-and-restoration-verified'
            except BaseException as error:
                failure = failure or error
                result.update(state='failed-cleanup-no-retry', cleanup_error=str(error))
            save(EVIDENCE / 'result.json', result)
        if failure is not None:
            raise failure
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--restore', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only or arguments.restore):
        print(json.dumps({'hardware_access': False, 'commands_sent': False, 'sleep_requested': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed PM17 boot')
    if arguments.restore:
        restore()
    else:
        print(json.dumps(run(arguments.execute), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    main()
