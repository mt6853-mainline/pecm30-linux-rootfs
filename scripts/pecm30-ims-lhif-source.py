#!/usr/bin/env python3
"""Inspect the fixed #304 v11 fault and target inventory. No execute or reset entry point."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


SOURCE = Path(__file__).absolute().parent
REFERENCE = '92aaf2245b3c06dd8b2a1898a9bb5f9343764fe21971219920b40197b19707a8'
MAINTENANCE = '2a078faeb4bf187d1a7ab4acc8068a2cc47a93e2ad1db5b6af5974400967c941'
DELTA = 'b460fa21aedd7a7b8d557164f415890f089d2f7aa435ee3c09a2181d25155f4d'
KERNEL = '#304 SMP PREEMPT Sat Dec 12 18:45:52 CST 2026'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private(path, expected):
    for item in (path, *path.parents):
        metadata = item.lstat()
        require(not metadata.st_uid and not metadata.st_mode & 0o022 and not stat.S_ISLNK(metadata.st_mode),
                'unsafe physical proof input')
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode) and stat.S_IMODE(metadata.st_mode) == 0o600 and
            metadata.st_nlink == 1 and metadata.st_size < 8 * 1024 * 1024, 'unprotected evidence')
    content = path.read_bytes()
    require(hashlib.sha256(content).hexdigest() == expected, 'changed physical proof input')
    return content


def check_lock(directory, descriptor, reference):
    metadata = directory.lstat()
    lock = directory / 'lock'
    opened = os.fstat(descriptor)
    require(stat.S_ISDIR(metadata.st_mode) and not metadata.st_uid and not metadata.st_gid and
            stat.S_IMODE(metadata.st_mode) == 0o700 and metadata.st_ino == reference['apn_directory_inode'] and
            {item.name for item in directory.iterdir()} == {'lock'} and
            stat.S_ISREG(opened.st_mode) and not opened.st_uid and not opened.st_gid and
            stat.S_IMODE(opened.st_mode) == 0o600 and opened.st_nlink == 1 and opened.st_size == 0 and
            opened.st_ino == reference['apn_lock_inode'] and os.path.samestat(opened, lock.lstat()),
            'APN intent present or lock changed')


@contextmanager
def quiet_apn(reference, directory=Path('/run/pecm30-apn')):
    descriptor = os.open(directory / 'lock', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        check_lock(directory, descriptor, reference)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_lock(directory, descriptor, reference)
        yield lambda: check_lock(directory, descriptor, reference)
        check_lock(directory, descriptor, reference)
    finally:
        os.close(descriptor)


def inventory(directory, reference):
    manifest = json.loads(private(directory / 'delta.json', DELTA))
    require(reference['bundle'] == manifest['source'] and reference['boot'] == manifest['source_boot'] and
            reference['serial'] == manifest['serial'], 'source and delta differ')
    require(stat.S_IMODE(directory.stat().st_mode) == 0o700 and
            {str(item.relative_to(directory)) for item in directory.rglob('*')} ==
            set(manifest['files']) | {'candidate', 'rollback', 'isolated', 'evidence', 'delta.json'},
            'unexpected delta inventory')
    for name, expected in manifest['files'].items():
        private(directory / name, expected)
    records = json.loads(private(directory / 'evidence/live.json', manifest['files']['evidence/live.json']))
    for name, record in records.items():
        path = Path(name)
        for component in (path, *path.parents):
            info = component.lstat()
            require(not info.st_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode), 'unsafe source')
        info = path.lstat()
        require(not info.st_gid and info.st_nlink == 1 and stat.S_ISREG(info.st_mode) and
                stat.S_IMODE(info.st_mode) == int(record['mode'], 8) and info.st_size == record['bytes'] and
                hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256'], 'source anchor changed')
    return len(records)


def command(*parts):
    return subprocess.check_output(parts, text=True, timeout=15).strip()


def owners(reference):
    for unit, key in (('ModemManager', 'MM'), ('pecm30-gsm-mux', 'MUX')):
        expected = reference[key]
        pid = str(expected['pid'])
        status = dict(row.split('=', 1) for row in command('systemctl', 'show', unit, '-p', 'MainPID',
                      '-p', 'ActiveState', '-p', 'NRestarts').splitlines())
        require(status == dict(ActiveState='active', NRestarts='0', MainPID=pid) and
                int(Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19]) == expected['starttime'],
                'userspace generation changed')
    for name, inode in reference['module_inodes'].items():
        require(Path('/sys/module', name).lstat().st_ino == inode, 'provider replaced')
    for name, suffix in (('configuration', 'ims-control'), ('notification', 'ims-notification'), ('EREG', 'ereg')):
        directory = Path('/run/pecm30-' + suffix)
        require({item.name for item in directory.iterdir()} == {'lease', 'lock'} and
                stat.S_IMODE(directory.lstat().st_mode) == 0o700, 'unexpected lease directory')
        private(directory / 'lease', hashlib.sha256(reference['intents'][name].encode()).hexdigest())
    loader = Path('/sys/module/pecm30_md_loader/parameters')
    for name, value in dict(md_exceptions='0', md_src_error='0', svc_irq_fault='0', svc_pm_fault='0', at_tty_tx_fault='0',
                            fs_write_inplace='0', rpc_lhif_requests='2', rpc_lhif_netif='0', rpc_lhif_queue='3',
                            rpc_lhif_result='-95', speech_port='N', ccism_hs2_seen='Y').items():
        require((loader / name).read_text().strip() == value, 'modem condition changed')
    require(Path('/sys/module/pecm30_md_resource_owner/parameters/generation').read_text().strip() == '1' and
            not any(os.path.lexists(path) for path in ('/sys/module/pecm30_dpmaif', '/run/pecm30-ims-private',
                    '/var/lib/pecm30-ims-cold-upgrades/lhif-active.json')) and not list(Path('/sys/class/net').glob('ccmni*')),
            'unexpected provider or another activation')
    service = 'org.freedesktop.ModemManager1'
    path = '/org/freedesktop/ModemManager1/Modem/0'
    status = json.loads(command('busctl', '--json=short', 'call', service, path,
                                service + '.Modem.Pecm30.Ims', 'GetStatus'))['data'][0]
    control, apn = (status[name]['data'] for name in ('configuration-control', 'apn-preparation'))
    require(control['mode']['data'] == 'faulted' and status['registered']['data'] is False and
            status['sms-submit-quiet']['data'] is True and not status['shutdown-requested']['data'] and
            all(control[key.replace('_', '-')]['data'] is value for key, value in reference['IMS_cached_control'].items()) and
            all(apn[key]['data'] is False for key in ('pending', 'durable-intent')), 'MM state no longer matches')
    for interface, prop in (('.Modem', 'Bearers'), ('.Modem.Voice', 'Calls')):
        require(json.loads(command('busctl', '--json=short', 'get-property', service, path, service + interface, prop))['data'] == [],
                'voice or data in use')
    profiles = command('nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show').splitlines()
    routes = json.loads(command('ip', '-j', 'route', 'show', 'default'))
    require(not any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles) and routes and
            all(route['dev'] == 'wlan0' for route in routes), 'ordinary data no longer excluded')


def main():
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and os.uname().version == KERNEL,
            'requires isolated execution on #304')
    reference = json.loads(private(SOURCE / 'handoff.json', REFERENCE))
    dependency = SOURCE / 'pecm30-ims-apn-maintenance.py'
    maintenance = {'__file__': str(dependency), '__name__': 'pinned_nv_guard'}
    exec(compile(private(dependency, MAINTENANCE), str(dependency), 'exec'), maintenance)
    maintenance['identity'](reference['boot'], reference['kernel'])
    with quiet_apn(reference) as check:
        owners(reference)
        count = inventory(SOURCE / 'delta-v1', reference)
        nv = maintenance['NvPolicy'](reference)
        check()
        owners(reference)
        nv.check()
    print(json.dumps(dict(verified_anchors=count, nv_full_hashes=len(nv.baseline), lease_count=3,
                          apn_idle=True, source=REFERENCE, delta=DELTA, reset=False, installed=False)))


if __name__ == '__main__':
    main()
