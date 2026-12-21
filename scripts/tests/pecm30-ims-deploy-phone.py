#!/usr/bin/env python3
"""Exercise the cold file transaction only on a tmpfs copy in a networkless user namespace."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import stat
import subprocess
import sys
import time


ROOT = Path('/run/model')
CLIENT = Path('/run/pecm30-ims-admission.py')
MASKED_FIXTURE = '11111111-2222-4333-8444-555555555555'
INVENTORY = '3bcef2bedb3ea906bf6e49a5ca4373f557dfaf236f3b94bf47b45a5a3ef21b1f'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sandbox():
    root = next(row.split() for row in Path('/proc/self/mounts').read_text().splitlines() if row.split()[1] == '/')
    require(os.getcwd() == '/run' and root[2] == 'tmpfs' and ROOT.stat().st_dev == Path('/').stat().st_dev and
            Path('/proc/self/uid_map').read_text().split()[:3] == ['0', '1000', '1'] and
            socket.if_nameindex() == [(1, 'lo')] and not Path('/sys').exists() and not Path('/run/dbus').exists() and
            not list(Path('/dev').glob('gsmtty*')), 'not the private phone fixture')


def verify(stage):
    hashes = {}
    for entry in (stage, *stage.rglob('*')):
        info = entry.lstat()
        directory = stat.S_ISDIR(info.st_mode)
        require(info.st_uid == info.st_gid == 0 and (directory or stat.S_ISREG(info.st_mode) and info.st_nlink == 1) and
                stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600), 'wrong stage metadata')
        if not directory:
            hashes[str(entry.relative_to(stage))] = hashlib.sha256(entry.read_bytes()).hexdigest()
    content = (json.dumps(hashes, indent=2, sort_keys=True) + '\n').encode()
    require(len(hashes) == 35 and hashlib.sha256(content).hexdigest() == INVENTORY, 'wrong package')


def prestage():
    sandbox()
    receiver = Path('/run/pecm30-ims-prestage.py')
    api = runpy.run_path(str(receiver))
    base = Path('/run/stage-v1')
    packed = api['encode']({str(path.relative_to(base)): path.read_bytes() for path in base.rglob('*') if path.is_file()},
                           {CLIENT.name: CLIENT.read_bytes()})

    def transfer(raw, error=None):
        result = subprocess.run([sys.executable, '-IB', receiver, '--receive'], capture_output=True, input=raw, timeout=10)
        if error is None:
            require(not result.returncode, 'fixture package refused: ' + result.stderr.decode().splitlines()[-1][:120]
                    if result.stderr else 'fixture package refused')
            return json.loads(result.stdout)['added']
        require(result.returncode == 1 and error in result.stderr, 'missing refusal: ' + error.decode())

    transfer(packed[:-1], b'JSONDecodeError:')
    transfer(packed.replace(b'"delta-v1/candidate/plugin"', b'"../not-a-plugin"'), b'ValueError: unrecognized IMS package')
    require(not list(Path('/var/lib').iterdir()), 'rejected transfer left output')
    require(transfer(packed) == [True, True] and transfer(packed) == [False, False], 'not idempotent')
    entry = api['TOOL'] / CLIENT.name
    entry.chmod(0o640)
    transfer(packed, b'ValueError: unsafe staged file')
    require(stat.S_IMODE(entry.stat().st_mode) == 0o640, 'occupied client replaced')
    entry.chmod(0o600)
    subprocess.run([sys.executable, '-IB', receiver, '--verify'], check=True, timeout=5)
    print('fixture: truncated, foreign name and changed client rejected; identical transfer unchanged')


def service_fixture(files):
    for name in files.manifest['service_inputs']:
        target = files.target(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(name, target)
    for name, attributes in files.manifest['runtime_directories'].items():
        directory = files.target(name)
        directory.mkdir(parents=True)
        if attributes['group'] == 'audio':
            lock = directory / ('route.lock' if name.startswith('/run/') else 'owner.lock')
            lock.touch()
            os.chown(directory, 0, 995)
            os.chown(lock, 0, 995)
            lock.chmod(0o640)
        directory.chmod(int(attributes['mode'], 8))


def load_plugin(plugin):
    address = 'unix:path=/run/isolated'
    environment = dict(os.environ, DBUS_SESSION_BUS_ADDRESS=address, DBUS_SYSTEM_BUS_ADDRESS=address, LD_BIND_NOW='1')
    config = Path('/run/bus.conf')
    config.write_text(f'<busconfig><type>session</type><listen>{address}</listen><policy context="default">'
                      '<allow own="*"/><allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')
    with subprocess.Popen(['dbus-daemon', '--config-file=' + str(config), '--nofork', '--nopidfile']) as bus:
        try:
            wait_for(bus, lambda: Path('/run/isolated').is_socket())
            log = Path('/run/mm.log')
            with log.open('xb') as stream, subprocess.Popen(['ModemManager', '--test-session', '--test-enable',
                    '--test-no-udev', '--test-no-suspend-resume', '--test-no-qrtr', '--no-auto-scan',
                    '--test-plugin-dir=' + str(plugin.parent), '--log-level=DEBUG'], env=environment,
                    stdout=stream, stderr=stream) as manager:
                try:
                    wait_for(manager, lambda: 'successfully loaded 1 plugins' in log.read_text())
                    require("loaded plugin 'PECM30'" in log.read_text(), 'wrong plugin')
                    maps = Path('/proc', str(manager.pid), 'maps').read_text().splitlines()
                    require(any(row.endswith(' ' + str(plugin)) and int(row.split()[4]) == plugin.stat().st_ino and
                                'x' in row.split()[1] for row in maps), 'not the exchanged plugin')
                    result = subprocess.check_output(['gdbus', 'call', '--session', '--dest', 'org.freedesktop.ModemManager1',
                        '--object-path', '/org/freedesktop/ModemManager1', '--method',
                        'org.freedesktop.DBus.ObjectManager.GetManagedObjects'], env=environment, timeout=4)
                    require(b'{}' in result and b'/Modem/' not in result, 'unexpected cellular object')
                finally:
                    manager.terminate()
            require(manager.returncode == 0 and 'CRITICAL' not in log.read_text(), 'MM shutdown failed')
        finally:
            bus.terminate()


def wait_for(process, ready):
    deadline = time.monotonic() + 5
    while not ready():
        require(process.poll() is None and time.monotonic() < deadline, 'isolated startup failed')
        time.sleep(0.05)


def exchange():
    sandbox()
    client = runpy.run_path(str(CLIENT))
    stage = client['STAGE']
    verify(stage)
    reader = client['load_reader']()
    api = reader['pinned'](stage / 'pecm30-ims-park-isolated.py', reader['INSTALLER'])
    original, reference = api['archived'](stage)
    attempts = subprocess.run([sys.executable, '-IB', CLIENT, '--boot', api['SOURCE_BOOT'], '--installed-from', MASKED_FIXTURE],
                              capture_output=True, timeout=5)
    require(attempts.returncode == 1 and attempts.stderr.rstrip().endswith(b'ValueError: expected NV-protected #305'),
            'wrong rejection at read-only entry')
    print('stage 35/35; private archive and reader verified; #304 refused at kernel check', flush=True)
    evidence = dict(boot=MASKED_FIXTURE, serial=reader['SERIAL'], original_nv_readonly=True, media_quiescent=True,
                    user_managers_masked=True, previous_loader_absent=True, old_leases_preserved=True,
                    rsra_delta=reader['DELTA'], verified_source_boot=api['SOURCE_BOOT'], isolated_install=True,
                    nv_hashes_checked=True, previous_dma_absent=True, physical_off_verified=True)

    def operation(checkpoint=None):
        return api['FILES'].RsraFiles(stage / 'delta-v1', MASKED_FIXTURE, lambda: evidence,
                                      root=ROOT, checkpoint=checkpoint, early=True)

    files = operation()
    files.parent.chmod(0o700)
    service_fixture(files)
    files.verify_tree()
    files.speech_quiet()
    before = files.inventory()
    require(len(before) == 74 and len(reference['nv_original']) == 5, 'missing source records')
    child = os.fork()
    if not child:
        operation(lambda key: os._exit(42) if key == 'plugin' else None).run()
        os._exit(1)
    require(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 42 and operation().position() == (3, False),
            'interruption not detected')
    require(operation().run() == files.manifest['candidate'], 'resume failed')
    _, _, published = reader['published'](stage, MASKED_FIXTURE, root=ROOT)
    reader['pinned'](client['HELPER'], published['files']['isolated/pecm30-ims-private.py'])
    print('tmpfs: 74 anchors; stopped after swap 3/7, resumed; publication and helper verified', flush=True)
    load_plugin(files.target(files.targets['plugin']))
    require(operation().run(rollback=True) == original and operation().inventory() == before and not files.head.exists(),
            'rollback mismatch')
    verify(stage)
    print('ARM64 MM: private bus, exchanged plugin mapped, no modems; 74/74 source inodes restored')


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['--prestage']:
        prestage()
    else:
        exchange()
