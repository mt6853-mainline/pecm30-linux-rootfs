#!/usr/bin/env python3
"""Upgrade only the MM plugin and its bundle pin, preserving MUX and a once-only rollback."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time


SOURCE = Path(__file__).resolve().parent
BASE = Path('/var/lib/pecm30-radio-startup')
TARGET = Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(arguments, timeout=30):
    return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def load_radio():
    specification = importlib.util.spec_from_file_location('radio_boot', BASE / 'pecm30-radio-boot.py')
    radio = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(radio)
    return radio


def guard(radio, boot_id):
    if radio.identity() != boot_id:
        raise ValueError('target boot changed')
    radio.data_guard()
    if Path('/sys/module/pecm30_md_loader/parameters/md_exceptions').read_text().strip() != '0':
        raise ValueError('MD exception exists')


def validate_change(current, candidate):
    for name in ('version', 'serial', 'kernel_release', 'files'):
        if current[name] != candidate[name]:
            raise ValueError('this update may change only the plugin and its pin')
    changed = {name for name in current['installed_files']
               if current['installed_files'][name] != candidate['installed_files'].get(name)}
    if set(current['installed_files']) != set(candidate['installed_files']) or changed != {str(TARGET)}:
        raise ValueError('unexpected installed file change')


def atomic_copy(source, target):
    descriptor, name = tempfile.mkstemp(prefix='.' + target.name + '.', dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as destination:
            destination.write(source.read_bytes())
            destination.flush()
            os.fsync(destination.fileno())
        temporary.chmod(0o644)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def wait_registered():
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        try:
            modem = json.loads(command(['mmcli', '-m', '0', '-J']))['modem']
        except subprocess.CalledProcessError:
            time.sleep(2)
            continue
        generic, network = modem['generic'], modem['3gpp']
        if generic['bearers']:
            raise ValueError('unexpected bearer')
        if (generic['state'] == 'registered' and network['registration-state'] == 'home' and
                network['packet-service-state'] == 'attached' and network['operator-code'] == '46000'):
            return modem
        time.sleep(2)
    raise TimeoutError('registered home/attached not observed')


@contextmanager
def transaction_lock(evidence):
    descriptor = os.open(evidence / 'transaction.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def rollback(radio, boot_id):
    evidence = SOURCE / ('upgrade-' + boot_id)
    if not evidence.exists():
        return
    with transaction_lock(evidence):
        if (evidence / 'accepted').exists():
            return
        rollback_locked(radio, boot_id, evidence)


def rollback_locked(radio, boot_id, evidence):
    guard(radio, boot_id)
    radio.protected(evidence)
    radio.protected(TARGET)
    radio.protected(BASE / 'bundle.json')
    metadata = json.loads((evidence / 'before.json').read_text())
    old_plugin = evidence / 'original-plugin.so'
    old_manifest = evidence / 'original-bundle.json'
    if digest(old_plugin) != metadata['old_plugin'] or digest(old_manifest) != metadata['old_manifest']:
        raise ValueError('rollback backup changed')
    if (digest(TARGET) not in (metadata['old_plugin'], metadata['new_plugin']) or
            digest(BASE / 'bundle.json') not in (metadata['old_manifest'], metadata['new_manifest'])):
        raise ValueError('refusing to overwrite an unrecognized deployment')
    (evidence / 'rollback-attempt').mkdir(mode=0o700)
    command(['systemctl', 'mask', '--runtime', 'ModemManager'])
    command(['systemctl', 'stop', 'ModemManager'])
    atomic_copy(old_plugin, TARGET)
    atomic_copy(old_manifest, BASE / 'bundle.json')
    radio.verify_bundle()
    command(['systemctl', 'unmask', '--runtime', 'ModemManager'])
    command(['systemctl', 'start', 'ModemManager'])
    modem = wait_registered()
    (evidence / 'rolled-back.json').write_text(json.dumps(modem, indent=2) + '\n')


def upgrade(boot_id, execute=False):
    radio = load_radio()
    guard(radio, boot_id)
    current = radio.verify_bundle()
    candidate = radio.verify_bundle(SOURCE / 'bundle', installed_root=SOURCE / 'install')
    validate_change(current, candidate)
    mux_pid = command(['systemctl', 'show', 'pecm30-gsm-mux', '-p', 'MainPID', '--value'])
    if mux_pid == '0' or command(['systemctl', 'is-active', 'ModemManager']) != 'active':
        raise ValueError('native MM/MUX baseline required')
    before = wait_registered()
    result = {'boot_id': boot_id, 'state': 'plugin-update-preflight-passed',
              'data_enabled': False, 'reset_sent': False, 'MUX_stopped': False}
    if not execute:
        return result
    evidence = SOURCE / ('upgrade-' + boot_id)
    evidence.mkdir(mode=0o700)
    radio.protected(evidence)
    shutil.copyfile(TARGET, evidence / 'original-plugin.so')
    shutil.copyfile(BASE / 'bundle.json', evidence / 'original-bundle.json')
    metadata = {'boot_id': boot_id, 'old_plugin': digest(TARGET), 'old_manifest': digest(BASE / 'bundle.json'),
                'new_plugin': candidate['installed_files'][str(TARGET)],
                'new_manifest': digest(SOURCE / 'bundle/bundle.json'), 'modem': before, 'mux_pid': mux_pid}
    (evidence / 'before.json').write_text(json.dumps(metadata, indent=2) + '\n')
    timer = 'pecm30-plugin-update-rollback-' + boot_id[:8]
    try:
        command(['systemd-run', '--unit=' + timer, '--on-active=240s', '--timer-property=AccuracySec=1s',
                 '/usr/bin/python3', str(SOURCE / 'upgrade-pecm30-radio-plugin.py'),
                 '--rollback', '--expect-boot-id', boot_id])
        command(['systemctl', 'mask', '--runtime', 'ModemManager'])
        command(['systemctl', 'stop', 'ModemManager'])
        if command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0':
            raise ValueError('ModemManager still owns the old plugin')
        atomic_copy(SOURCE / 'install' / str(TARGET).lstrip('/'), TARGET)
        atomic_copy(SOURCE / 'bundle/bundle.json', BASE / 'bundle.json')
        radio.verify_bundle()
        command(['systemctl', 'unmask', '--runtime', 'ModemManager'])
        command(['systemctl', 'start', 'ModemManager'])
        modem = wait_registered()
        guard(radio, boot_id)
        radio.verify_bundle()
        if command(['systemctl', 'show', 'pecm30-gsm-mux', '-p', 'MainPID', '--value']) != mux_pid:
            raise ValueError('native MUX changed during plugin-only update')
        if modem['generic']['current-modes'] != before['generic']['current-modes']:
            raise ValueError('radio preference changed during plugin update')
        pid = command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
        owned = set()
        for descriptor in Path('/proc', pid, 'fd').iterdir():
            try:
                owned.add(str(descriptor.readlink()))
            except FileNotFoundError:
                pass
        if not {'/dev/gsmtty3', '/dev/gsmtty59'}.issubset(owned):
            raise ValueError('updated MM does not own both native radio control ports')
        command(['systemctl', 'start', 'pecm30-radio-ready.service'], timeout=155)
        with transaction_lock(evidence):
            if ((evidence / 'rollback-attempt').exists() or digest(TARGET) != metadata['new_plugin'] or
                    digest(BASE / 'bundle.json') != metadata['new_manifest']):
                raise ValueError('deployment changed before final acceptance')
            guard(radio, boot_id)
            radio.verify_bundle()
            result.update(state='plugin-and-bundle-pin-updated-registered-no-data',
                          plugin_sha256=digest(TARGET), access=modem['generic']['access-technologies'])
            (evidence / 'after.json').write_text(json.dumps(modem, indent=2) + '\n')
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
            (evidence / 'accepted').touch(exist_ok=False)
        try:
            command(['systemctl', 'stop', timer + '.timer'])
        except subprocess.SubprocessError as error:
            result['timer_cleanup_error'] = str(error)
            (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        os.sync()
        return result
    except BaseException as error:
        result.update(state='plugin-update-failed', error=str(error))
        (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        raise
    finally:
        rollback(radio, boot_id)


def main():
    def interrupted(signum, frame):
        raise InterruptedError(f'plugin update interrupted by signal {signum}')

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.rollback)):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'MUX_stopped': False}))
        return
    if not arguments.expect_boot_id:
        parser.error('--expect-boot-id is required')
    if arguments.rollback:
        rollback(load_radio(), arguments.expect_boot_id)
    else:
        print(json.dumps(upgrade(arguments.expect_boot_id, arguments.execute), indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    main()
