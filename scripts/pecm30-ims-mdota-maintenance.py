#!/usr/bin/env python3
"""Boot-bound MDOTA maintenance, reusing the pinned physical shutdown controller."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess


SOURCE = Path(__file__).resolve().parent
REFERENCE_HASH = 'ea744a9bc2e1e1e1a433f3473ec7508f4c2c0c489f920f77195a4c341f1077a6'
CONTROLLER_HASH = 'c22f250bbc6ef47784b581b40baccadd6a22eff91ed4e703ee7ce44905febb80'
OLD_BUNDLE = 'c6b65b40ef0854ac94e70971459b93ea88f52eb056a1df264e95c19cd5d5521b'
NEW_BUNDLE = '70c0ab7f110c27165cd0f550e03b7819690e36b93212b0dcd2de020aed26f2f3'
BASE = Path('/var/lib/pecm30-ims-mdota-maintenance-20261211')


def protected(path):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or component.is_symlink():
            raise ValueError('unprotected maintenance input: ' + str(component))


def controller():
    path = SOURCE / 'pecm30-ims-maintenance-reboot.py'
    protected(path)
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != CONTROLLER_HASH:
        raise ValueError('physical shutdown controller changed before import')
    specification = importlib.util.spec_from_file_location('ims_mdota_physical_shutdown', path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    module.BASE = BASE
    module.REFERENCE = SOURCE / 'handoff.json'
    module.REFERENCE_HASH = REFERENCE_HASH
    module.prepare_normal_stop = prepare_stop
    module.graceful_stop = stop_control
    return module


def prepare_stop(device, previous):
    mask = Path('/run/systemd/system/ModemManager.service')
    dropin = Path('/run/systemd/system/ModemManager.service.d/98-ims-maintenance-no-kill.conf')
    if mask.exists() or mask.is_symlink() or dropin.exists() or dropin.is_symlink():
        raise ValueError('fresh maintenance requires no prior stop policy or mask')
    dropin.parent.mkdir(mode=0o755, exist_ok=True, parents=True)
    with dropin.open('x') as stream:
        stream.write('[Service]\nSendSIGKILL=no\nTimeoutStopSec=35s\n')
        stream.flush()
        os.fsync(stream.fileno())
    device.command(['systemctl', 'daemon-reload'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'SendSIGKILL', '--value']) != 'no' or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'loaded':
        raise ValueError('normal no-SIGKILL policy not loaded before masking')


def stop_control(device, reference, evidence):
    pid = str(reference['MM']['pid'])
    cursor = json.loads(device.command(['journalctl', '-b', '_PID=' + pid, '-n', '1', '-o', 'json']))['__CURSOR']
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'SendSIGKILL', '--value']) != 'no':
        raise ValueError('normal stop lost its no-SIGKILL policy')
    result = subprocess.run(['systemctl', 'stop', 'ModemManager'], capture_output=True, text=True, timeout=45)
    journal = device.command(['journalctl', '-b', '_PID=' + pid, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
    record = {'returncode': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr,
              'journal': journal, 'IMS_quiet_proven': False}
    with (evidence / 'normal-MM-stop.json').open('x') as stream:
        json.dump(record, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    if result.returncode or 'shutdown complete' not in journal or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0' or \
            Path('/proc', pid).exists():
        raise ValueError('normal MM exit not proven; no forced kill or physical teardown')
    for name, directory in (('configuration', 'pecm30-ims-control'), ('notification', 'pecm30-ims-notification')):
        if Path('/run', directory, 'lease').read_text() != reference['intents'][name]:
            raise ValueError('faulted IMS ownership changed during normal exit')
    ereg = Path('/run/pecm30-ereg/lease')
    if ereg.exists():
        binding = reference['intents']['configuration'].splitlines()[1]
        expected = '\n'.join(('PECM30-EREG1', binding, pid, str(reference['MM']['starttime']), '0', '5', ''))
        if ereg.read_text() != expected or 'durable intent retained' not in journal:
            raise ValueError('EREG ownership is not the exact retained faulted source transaction')
        record['EREG'] = 'retained-unknown-requires-physical-off'
    elif 'native EREG original mode 0 restored on network DLCI3' in journal:
        record['EREG'] = 'restored'
    else:
        raise ValueError('neither exact retained ownership nor fresh EREG restoration was witnessed')
    with (evidence / 'retained-control-boundary.json').open('x') as stream:
        json.dump(record, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    device.command(['systemctl', 'daemon-reload'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked' or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('MM is not held stopped and masked')
    device.command(['systemctl', 'stop', 'pecm30-gsm-mux'])
    device.quiescent()


def run(boot, bundle, execute=False, isolated=False):
    module = controller()
    module.identity(boot)
    if bundle != (NEW_BUNDLE if isolated else OLD_BUNDLE):
        raise ValueError('incorrect bundle for this maintenance phase')
    if not isolated:
        protected(module.REFERENCE)
        if module.digest(module.REFERENCE) != REFERENCE_HASH:
            raise ValueError('source handoff changed')
        reference = json.loads(module.REFERENCE.read_bytes())
        for name, path in (('plugin', '/usr/lib/ModemManager/libmm-plugin-pecm30.so'),
                           ('mux', '/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py'),
                           ('worker', '/usr/local/lib/pecm30-cellular-mm/pecm30-cellular-mm-worker.py')):
            protected(Path(path))
            if module.digest(Path(path)) != reference[name]:
                raise ValueError('source software identity changed')
        if Path('/sys/class/net/ccmni0').exists():
            raise ValueError('ordinary data interface exists')
        for name in ('md_exceptions', 'md_src_error', 'svc_irq_fault', 'svc_pm_fault'):
            if Path('/sys/module/pecm30_md_loader/parameters', name).read_text().strip() != '0':
                raise ValueError('modem fault prevents maintenance')
    return module.run(boot, bundle, execute=execute, isolated=isolated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--isolated', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--expect-bundle-sha256')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'reset_sent': False}))
        return
    if not arguments.expect_boot_id or not arguments.expect_bundle_sha256:
        parser.error('explicit boot and phase bundle required')
    print(json.dumps(run(arguments.expect_boot_id, arguments.expect_bundle_sha256,
                         arguments.execute, arguments.isolated)))


if __name__ == '__main__':
    os.umask(0o077)
    main()
