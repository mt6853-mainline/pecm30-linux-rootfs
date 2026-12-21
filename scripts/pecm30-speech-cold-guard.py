#!/usr/bin/env python3
"""Read-only masked-boot, media quiescence and original NV guards; never stops services or repairs protection."""

import array
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess
import uuid


SERIAL = 'PECM30TEST000001'
SOURCE_BOOT = 'f28fd3ef-a2e8-4bce-9f8d-015d362c09a0'
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
VERSION = '#304 SMP PREEMPT Sat Dec 12 18:45:52 CST 2026'
UNITS = ('pecm30-radio-start.service', 'pecm30-radio-ready.service', 'pecm30-gsm-mux.service',
         'ModemManager.service', 'display-manager.service')
PROVIDERS = ('pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2', 'pecm30_scp_logger',
             'pecm30_scp_sensor_event', 'pecm30_dpmaif', 'pecm30_scp_probe', 'pecm30_modem_brom_live')
LEASES = ('pecm30-apn', 'pecm30-ims-control', 'pecm30-ims-notification', 'pecm30-ereg', 'pecm30-gsm-mux')
NV = {'nvram': 67108864, 'nvdata': 67108864, 'nvcfg': 33554432, 'protect1': 8388608, 'protect2': 8388608}
BLKROGET = 0x125e
BLKGETSIZE64 = 0x80081272
MEDIA = {'wireplumber', 'pipewire', 'pipewire-pulse', 'pecm30-audio-jack', 'pw-loopback', 'pactl', 'amixer',
         'alsactl', 'aplay', 'arecord', 'kwin_wayland', 'plasmashell', 'sddm', 'startplasma-wayland',
         'pulseaudio', 'pipewire-media-session', 'jackd', 'jackdbus', 'pw-cli', 'pw-play', 'pw-record'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(arguments):
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(('DBUS_', 'SYSTEMD_BUS_', 'SYSTEMD_HOST', 'SYSTEMD_MACHINE', 'SYSTEMD_SCOPE'))}
    environment['LC_ALL'] = 'C'
    return subprocess.check_output(arguments, text=True, env=environment, timeout=15).strip()


def processes(root):
    proc = root / 'proc'
    count = 0
    for path in proc.iterdir():
        if not path.name.isdecimal():
            continue
        try:
            start = (path / 'stat').read_text().rsplit(')', 1)[1].split()[19]
            comm = (path / 'comm').read_text().strip()
            with (path / 'cmdline').open('rb') as stream:
                raw = stream.read(65537)
            require(len(raw) <= 65536, 'unbounded process command during media quiescence inspection')
            arguments = [os.fsdecode(value) for value in raw.split(b'\0') if value]
            names = {Path(value).name for value in arguments}
            require(not names & MEDIA and comm not in MEDIA and not comm.startswith('pecm30-audio-j'),
                    'a media or graphical process is still running')
            require(not ('systemd' in names and '--user' in arguments), 'an unmanaged user systemd process is still running')
            for descriptor in (path / 'fd').iterdir():
                try:
                    metadata = descriptor.stat()
                except FileNotFoundError:
                    continue
                require(not (stat.S_ISCHR(metadata.st_mode) and os.major(metadata.st_rdev) == 116),
                        'a process still holds an ALSA character device')
            require((path / 'stat').read_text().rsplit(')', 1)[1].split()[19] == start,
                    'process identity changed during media quiescence inspection')
            count += 1
        except FileNotFoundError:
            require(not path.exists(), 'opaque live process during media quiescence inspection')
    return {'checked_processes': count, 'ALSA_open_fds': False, 'media_processes': False}


class InactiveSpeechGuard:
    def __init__(self, expected_boot, *, root=Path('/'), run=command, uname=os.uname, scan=processes):
        require(str(uuid.UUID(expected_boot)) == expected_boot and expected_boot != SOURCE_BOOT,
                'a new canonical masked diagnostic boot is required')
        self.boot, self.root, self.run, self.uname, self.scan = expected_boot, Path(root), run, uname, scan
        self.descriptors = {}
        self.identities = {}
        self.failed = False
        self.closed = False

    def close(self):
        for descriptor in self.descriptors.values():
            os.close(descriptor)
        self.descriptors.clear()
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

    def unit(self, name, masked=True):
        raw = self.run(['/usr/bin/systemctl', 'show', name, '--no-pager', '-p', 'Id', '-p', 'LoadState',
                        '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID'])
        lines = raw.splitlines()
        require(len(lines) == 5 and all(line.count('=') == 1 for line in lines), 'malformed service quiescence proof')
        values = dict(line.split('=', 1) for line in lines)
        require(values == {'Id': name, 'LoadState': 'masked' if masked else 'loaded',
                           'ActiveState': 'inactive', 'SubState': 'dead', 'MainPID': '0'},
                'a required masked service is not actually inactive: ' + name)

    def user_template_mask(self):
        found = False
        for relative in ('run/systemd/generator.early/user@.service', 'run/systemd/system/user@.service'):
            path = self.root / relative
            try:
                metadata = os.stat(path, follow_symlinks=False)
            except FileNotFoundError:
                continue
            require(stat.S_ISLNK(metadata.st_mode) and metadata.st_uid == 0 and os.readlink(path) == '/dev/null',
                    'the user-manager template is not actually masked')
            for parent in (path.parent, path.parent.parent, self.root / 'run'):
                metadata = os.stat(parent, follow_symlinks=False)
                require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0 and not metadata.st_mode & 0o022,
                        'unsafe runtime user-manager template mask')
            found = True
        require(found, 'the kernel user-manager mask has not produced a real runtime template mask')

    def scope(self):
        require(os.geteuid() == 0, 'root is required for complete media/NV inspection')
        require((self.root / 'proc/sys/kernel/random/boot_id').read_text().strip() == self.boot,
                'current masked diagnostic boot changed')
        kernel = self.uname()
        require(kernel.release == KERNEL and kernel.version == VERSION, 'speech guard requires the exact untested #304 candidate')
        tokens = (self.root / 'proc/cmdline').read_text().split()
        serials = [token.split('=', 1)[1] for token in tokens if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
        require(serials == [SERIAL], 'fixed speech target serial mismatch')
        require([token for token in tokens if token.startswith('pecm30.radio=')] == ['pecm30.radio=1'] and
                [token for token in tokens if token.startswith('init=')] == ['init=/sbin/init'], 'unexpected diagnostic boot policy')
        require(all(tokens.count('systemd.mask=' + name) == 1 for name in (*UNITS, 'user@.service')) and
                not any(token.startswith('systemd.unmask=') for token in tokens), 'all radio/display/user-manager masks are required')
        require(not any((self.root / 'sys/module' / name).exists() or (self.root / 'sys/module' / name).is_symlink() for name in PROVIDERS) and
                not (self.root / 'sys/class/net/ccmni0').exists(), 'a radio/SCP/data provider already exists')
        require(not any((self.root / 'run' / name).exists() or (self.root / 'run' / name).is_symlink() for name in LEASES),
                'existing radio ownership cannot be erased or relabeled')
        mounts = (self.root / 'proc/self/mountinfo').read_text().splitlines()
        parsed = [line.split(' - ', 1) for line in mounts]
        require(any(len(parts) == 2 and len(parts[0].split()) >= 6 and parts[0].split()[4] == '/run' and
                    parts[1].split()[0] == 'tmpfs' for parts in parsed), 'runtime is not a fresh tmpfs')
        for name in UNITS:
            self.unit(name)
        self.user_template_mask()
        listed = self.run(['/usr/bin/systemctl', 'list-units', '--all', '--type=service', '--no-legend',
                           '--plain', '--no-pager', 'user@*.service'])
        users = {'user@0.service', 'user@1000.service'}
        for line in listed.splitlines():
            fields = line.split()
            require(fields and re.fullmatch(r'user@(0|[1-9][0-9]*)\.service', fields[0]), 'unexpected user manager inventory')
            users.add(fields[0])
        runtime = self.root / 'run/user'
        if runtime.exists():
            require(runtime.is_dir() and not runtime.is_symlink(), 'unsafe user runtime directory')
            for path in runtime.iterdir():
                require(re.fullmatch(r'0|[1-9][0-9]*', path.name) and path.is_dir() and not path.is_symlink(),
                        'unexpected user runtime entry')
                users.add('user@' + path.name + '.service')
                require(not (path / 'bus').exists() and not (path / 'bus').is_symlink(), 'a user bus socket still exists')
        for name in sorted(users):
            self.unit(name)
        profiles = self.run(['/usr/bin/nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show'])
        require(not any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles.splitlines()),
                'ordinary cellular autoconnect must stay disabled')
        return self.scan(self.root), parsed

    @staticmethod
    def identity(metadata):
        return (metadata.st_dev, metadata.st_ino, metadata.st_rdev, metadata.st_uid, metadata.st_gid, metadata.st_mode)

    def nv(self, mounts):
        for name, expected_size in NV.items():
            path = self.root / 'dev/disk/by-partlabel' / name
            if name not in self.descriptors:
                self.descriptors[name] = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
            descriptor = self.descriptors[name]
            metadata = os.fstat(descriptor)
            require(stat.S_ISBLK(metadata.st_mode) and metadata.st_uid == 0 and not metadata.st_mode & 0o002 and
                    self.identity(metadata) == self.identity(path.stat()), 'original NV label or block identity changed')
            observed = self.identity(metadata)
            if name in self.identities:
                require(self.identities[name] == observed, 'original NV pinned descriptor changed')
            require(all(previous == name or value[2] != metadata.st_rdev for previous, value in self.identities.items()),
                    'original NV labels alias the same block')
            readonly = array.array('i', [0])
            size = array.array('Q', [0])
            fcntl.ioctl(descriptor, BLKROGET, readonly, True)
            fcntl.ioctl(descriptor, BLKGETSIZE64, size, True)
            require(readonly[0] == 1 and size[0] == expected_size, 'all five original NV blocks must already be read-only; guard cannot repair them')
            device = str(os.major(metadata.st_rdev)) + ':' + str(os.minor(metadata.st_rdev))
            uevent = (self.root / 'sys/dev/block' / device / 'uevent').read_text().splitlines()
            require(uevent.count('DEVTYPE=partition') == 1 and uevent.count('PARTNAME=' + name) == 1,
                    'original NV kernel partition identity mismatch')
            for first, *second in mounts:
                fields = first.split()
                if len(fields) >= 6 and fields[2] == device:
                    require(second and 'ro' in fields[5].split(',') and len(second[0].split()) >= 3 and
                            {'ro', 'norecovery'} <= set(second[0].split()[2].split(',')), 'an original NV filesystem is not mounted read-only/norecovery')
            require(self.identity(os.fstat(descriptor)) == observed == self.identity(path.stat()),
                    'original NV identity changed after read-only inspection')
            self.identities[name] = observed
        return {name: {'rdev': value[2], 'block_readonly': True, 'size': NV[name]} for name, value in self.identities.items()}

    def __call__(self):
        require(not self.failed and not self.closed, 'a failed or closed cold guard cannot be implicitly retried')
        try:
            media, mounts = self.scope()
            require(type(media) is dict and media.get('ALSA_open_fds') is False and media.get('media_processes') is False,
                    'process inspection did not prove media quiescence')
            original_nv = self.nv(mounts)
            require((self.root / 'proc/sys/kernel/random/boot_id').read_text().strip() == self.boot,
                    'diagnostic boot changed after the NV/media checks')
            return {'boot': self.boot, 'serial': SERIAL, 'original_nv_readonly': True, 'media_quiescent': True,
                    'user_managers_masked': True, 'original_nv': original_nv, 'media': media,
                    'AT_sent': False, 'hardware_started': False}
        except BaseException:
            self.failed = True
            raise
