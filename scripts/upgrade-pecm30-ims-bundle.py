#!/usr/bin/env python3
"""Upgrade or roll back the complete passive IMS release without restarting the native MUX or MD."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid


sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parent
UDEV_RUNTIME = Path('/run/udev/rules.d')
STATE_PARENT = Path('/var/lib/pecm30-ims-upgrades')

class ModemAbsent(ValueError):
    pass


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class Runtime:
    def __init__(self, release, transaction, boot):
        self.release = release
        self.transaction = transaction
        self.boot = boot
        self.protocol = load('ims_shutdown_protocol', SOURCE / 'install' / release.HELPER.lstrip('/'))

    def command(self, arguments, timeout=20):
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith(('DBUS_', 'SYSTEMD_BUS_', 'SYSTEMD_HOST', 'SYSTEMD_MACHINE'))}
        environment['LC_ALL'] = 'C'
        return subprocess.check_output(arguments, text=True, stderr=subprocess.STDOUT,
                                       timeout=timeout, env=environment).strip()

    def bus(self, destination, path, interface, method, *arguments, timeout=10):
        output = self.command(['/usr/bin/busctl', '--system', '--json=short', '--timeout=' + str(timeout) + 's',
                               'call', destination, path, interface, method, *arguments], timeout=timeout + 1)
        return self.protocol.decode(output) if output else None

    def identity(self):
        serials = [token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
                   if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
        if os.geteuid() or not serials or any(serial != self.release.SERIAL for serial in serials):
            raise ValueError('wrong fixed phone or privilege')
        if Path('/proc/sys/kernel/random/boot_id').read_text().strip() != self.boot or str(uuid.UUID(self.boot)) != self.boot:
            raise ValueError('boot identity changed')
        if os.uname().release != self.release.read_json(self.transaction.source / 'bundle/bundle.json')['kernel_release']:
            raise ValueError('kernel release changed')

    def pid(self, service):
        value = self.command(['/usr/bin/systemctl', 'show', service, '-p', 'MainPID', '--value'])
        if not value.isdigit():
            raise ValueError('invalid service MAINPID')
        return int(value)

    def process(self, pid):
        if pid <= 1:
            raise ValueError('service has no live owner')
        fields = Path('/proc', str(pid), 'stat').read_text().rsplit(')', 1)[1].split()
        if fields[0] in ('Z', 'X'):
            raise ValueError('service owner is dead')
        return [pid, int(fields[19])]

    def no_data(self):
        self.identity()
        if Path('/sys/module/pecm30_dpmaif').exists() or Path('/sys/class/net/ccmni0').exists():
            raise ValueError('cellular data owner exists')
        profiles = self.command(['/usr/bin/nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show']).splitlines()
        if any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles):
            raise ValueError('cellular autoconnect is not disabled')
        active = self.command(['/usr/bin/nmcli', '-t', '-f', 'TYPE', 'connection', 'show', '--active']).splitlines()
        if 'gsm' in active:
            raise ValueError('active cellular connection exists')
        routes = json.loads(self.command(['/usr/bin/ip', '-j', 'route', 'show', 'default']))
        if not routes or any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('WLAN must remain the only default route')

    def no_ims_intent(self):
        for name in ('pecm30-ims-control', 'pecm30-ims-notification'):
            directory = Path('/run') / name
            if directory.exists() or directory.is_symlink():
                self.release.protected(directory)
                if directory.stat().st_mode & 0o777 != 0o700:
                    raise ValueError('unprotected IMS runtime directory')
            record = directory / 'lease'
            if record.exists() or record.is_symlink():
                raise ValueError('IMS intent must be natively cleaned before release replacement')

    def physical(self):
        parameters = Path('/sys/module/pecm30_md_loader/parameters')
        for name, expected in {'md_exceptions': '0', 'svc_irq_fault': '0', 'svc_pm_fault': '0',
                               'at_tty_tx_fault': '0', 'svc_pm_preparing': 'N', 'svc_pm_suspended': 'N'}.items():
            if (parameters / name).read_text().strip() != expected:
                raise ValueError('MD health or PM state changed: ' + name)
        names = ('pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2',
                 'pecm30_scp_logger', 'pecm30_scp_sensor_event')
        modules = {name: (Path('/sys/module') / name).stat().st_ino for name in names}
        generation = Path('/sys/module/pecm30_md_resource_owner/parameters/generation').read_text().strip()
        if not generation.isdigit() or int(generation) <= 0:
            raise ValueError('invalid MD resource generation')
        return {'modules': modules, 'generation': generation}

    def mux(self):
        pid = self.pid('pecm30-gsm-mux')
        ready = Path('/run/pecm30-gsm-mux/ready.json')
        self.release.protected(ready)
        record = self.release.read_json(ready)
        process = self.process(pid)
        if (record['serial'] != self.release.SERIAL or record['pid'] != pid or
                str(process[1]) != record['starttime'] or record['base'] != 0 or
                record['physical'] != '/dev/ttyCCCI0' or record['pdp_activated'] is not False or
                record['ports'] != ['gsmtty1', 'gsmtty2', 'gsmtty3', 'gsmtty5', 'gsmtty59', 'gsmtty45', 'gsmtty44']):
            raise ValueError('accepted native MUX instance changed')
        path = Path('/usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py')
        old = self.release.read_json(SOURCE / 'accepted-bundle.json')
        if self.release.digest(path) != old['installed_files'][str(path)]:
            raise ValueError('native MUX script changed')
        return {'process': process, 'ready': self.release.digest(ready)}

    def guard(self, before):
        self.no_data()
        if self.mux() != before['mux'] or self.physical() != before['physical']:
            raise ValueError('original MUX or MD/SCP/kernel provider changed')

    def modem(self):
        pid = self.pid('ModemManager')
        process = self.process(pid)
        protocol = self.protocol
        owner = protocol.result_value(self.bus(protocol.BUS, '/org/freedesktop/DBus', protocol.BUS,
                                               'GetNameOwner', 's', protocol.SERVICE), 's')
        owner_pid = protocol.result_value(self.bus(protocol.BUS, '/org/freedesktop/DBus', protocol.BUS,
                                                   'GetConnectionUnixProcessID', 's', owner), 'u')
        if owner_pid != pid or not re.fullmatch(r':[0-9]+\.[0-9]+', owner):
            raise ValueError('MM unique bus owner/PID mismatch')
        objects = protocol.result_value(self.bus(owner, protocol.ROOT_PATH,
            'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects'), 'a{oa{sa{sv}}}')
        selected = []
        for path, interfaces in objects.items():
            modem = interfaces.get(protocol.MODEM, {})
            if modem.get('Device', {}).get('data') == 'pecm30-modem':
                selected.append((path, interfaces))
            sms = interfaces.get(protocol.SERVICE + '.Sms', {})
            if sms.get('State', {}).get('data') in (2, 4):
                raise ValueError('SMS reception/submission is in progress')
        if not selected and not any(protocol.MODEM in interfaces for interfaces in objects.values()):
            raise ModemAbsent('MM has no modem object')
        if len(selected) != 1:
            raise ValueError('native modem UID is absent or ambiguous')
        path, interfaces = selected[0]
        generic = interfaces[protocol.MODEM]
        if protocol.typed(generic.get('Plugin'), 's') != 'PECM30' or not re.fullmatch(re.escape(protocol.ROOT_PATH) + r'/Modem/[0-9]+', path):
            raise ValueError('native modem plugin/object mismatch')
        if generic.get('Bearers', {}).get('data') != [] or interfaces.get(protocol.SERVICE + '.Modem.Voice', {}).get('Calls', {}).get('data') != []:
            raise ValueError('bearer or call owner exists')
        if self.process(pid) != process:
            raise ValueError('MM process changed while reading cache')
        return {'pid': pid, 'process': process, 'owner': owner, 'path': path, 'interfaces': interfaces}

    def require_ereg(self, modem):
        directory = Path('/run/pecm30-ereg')
        self.release.protected(directory / 'lease')
        fields = (directory / 'lease').read_text().splitlines()
        physical = self.physical()
        binding = ':'.join((self.boot, self.release.SERIAL, str(physical['modules']['pecm30_md_resource_owner']),
                            str(physical['modules']['pecm30_md_loader']), physical['generation']))
        if fields != ['PECM30-EREG1', binding, str(modem['pid']), str(modem['process'][1]), '0', '5']:
            raise ValueError('native EREG lease does not bind this MM/provider incarnation')
        self.release.protected(directory / 'lock')
        descriptor = os.open(directory / 'lock', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            raise ValueError('native EREG lock is not actually held')
        finally:
            os.close(descriptor)

    def before(self):
        self.no_data()
        self.no_ims_intent()
        self.transaction.verify(False)
        modem = self.modem()
        self.require_ereg(modem)
        return {'boot': self.boot, 'mux': self.mux(), 'physical': self.physical(), 'MM': modem['process']}

    def mask(self):
        target = Path(self.release.MASK)
        self.release.protected(target.parent)
        receipt = self.transaction.journal()['mask']
        if target.exists() or target.is_symlink():
            if receipt is None or self.mask_identity(target) != receipt['identity']:
                raise ValueError('persistent MM mask belongs to another owner')
        else:
            temporary = target.with_name('.pecm30-ims-mask-' + str(uuid.uuid4()))
            os.symlink('/dev/null', temporary)
            receipt = {'identity': self.mask_identity(temporary), 'temporary': str(temporary)}
            self.transaction.record(mask=receipt)
            os.link(temporary, target, follow_symlinks=False)
            temporary.unlink()
            self.release.sync_directory(target.parent)
        temporary = Path(receipt['temporary'])
        if temporary.parent != target.parent or not temporary.name.startswith('.pecm30-ims-mask-'):
            raise ValueError('invalid mask staging receipt')
        if temporary.exists() or temporary.is_symlink():
            if self.mask_identity(temporary) != receipt['identity']:
                raise ValueError('staged mask now belongs to another owner')
            temporary.unlink()
            self.release.sync_directory(target.parent)
        self.command(['/usr/bin/systemctl', 'daemon-reload'])
        if self.command(['/usr/bin/systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('owned persistent MM mask is not effective')

    def mask_identity(self, path):
        metadata = path.lstat()
        if metadata.st_uid != os.geteuid() or not path.is_symlink() or os.readlink(path) != '/dev/null':
            raise ValueError('unexpected persistent MM mask')
        return [metadata.st_dev, metadata.st_ino]

    def unmask(self):
        target = Path(self.release.MASK)
        self.release.protected(target.parent)
        receipt = self.transaction.journal()['mask']
        if receipt is None or self.mask_identity(target) != receipt['identity']:
            raise ValueError('MM mask ownership changed; not removed')
        target.unlink()
        self.release.sync_directory(target.parent)
        self.transaction.record(mask=None)
        self.command(['/usr/bin/systemctl', 'daemon-reload'])

    def stop(self, before):
        self.guard(before)
        self.mask()
        pid = self.pid('ModemManager')
        if not pid:
            self.no_ims_intent()
            if Path('/run/pecm30-ereg/lease').exists():
                raise ValueError('orphan EREG lease prevents release replacement')
            return
        had_ereg = Path('/run/pecm30-ereg/lease').exists()
        cursor = self.command(['/usr/bin/journalctl', '-b', '-n', '0', '--show-cursor', '--no-pager', '-o', 'cat'])
        match = re.search(r'-- cursor: (\S+)', cursor)
        if not match:
            raise ValueError('fresh journal cursor is unavailable')
        try:
            modem = self.modem()
        except ModemAbsent:
            self.no_ims_intent()
            if had_ereg:
                raise ValueError('absent modem still owns an EREG lease')
            modem = None
        if modem is not None and had_ereg:
            self.require_ereg(modem)
        if modem is not None and self.protocol.IMS in modem['interfaces']:
            self.command(['/usr/bin/python3', str(SOURCE / 'install' / self.release.HELPER.lstrip('/')),
                          '--execute', '--expect-main-pid=' + str(pid)], timeout=115)
        elif modem is not None:
            self.no_ims_intent()
            self.bus(modem['owner'], modem['path'], self.protocol.MODEM, 'Enable', 'b', 'false', timeout=45)
        if had_ereg:
            output = self.command(['/usr/bin/journalctl', '-b', '_PID=' + str(pid), '--after-cursor=' + match[1],
                                   '--no-pager', '-o', 'cat'])
            self.release.atomic_bytes(self.transaction.state / ('native-stop-' + str(pid) + '.log'), output.encode())
            if 'native EREG original mode 0 restored on network DLCI3' not in output:
                raise ValueError('fresh native EREG restoration is not proven')
        self.no_ims_intent()
        if Path('/run/pecm30-ereg/lease').exists():
            raise ValueError('native EREG intent remains')
        self.command(['/usr/bin/systemctl', 'stop', 'ModemManager'], timeout=175)
        if self.pid('ModemManager'):
            raise ValueError('MM still owns installed files')
        self.guard(before)

    def refresh_ports(self, candidate):
        if self.pid('ModemManager') or self.command(['/usr/bin/systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked':
            raise ValueError('udev transition requires the owned stopped/masked MM')
        directory = UDEV_RUNTIME
        directory.mkdir(mode=0o755, exist_ok=True)
        self.release.protected(directory)
        rule = directory / ('99-pecm30-ims-' + self.transaction.state.name + '.rules')
        previous = self.transaction.journal().get('udev_rule')
        if rule.exists() or rule.is_symlink():
            if previous is None or previous['path'] != str(rule) or self.release.file_hash(rule) != previous['sha256']:
                raise ValueError('runtime udev rule belongs to another owner')
            rule.unlink()
            self.release.sync_directory(directory)
        prefix = 'SUBSYSTEM=="tty", KERNEL=="gsmtty58", '
        if candidate:
            content = prefix + 'ENV{ID_MM_PORT_IGNORE}=""\n'
        else:
            content = prefix + ', '.join('ENV{' + name + '}=""' for name in (
                'ID_MM_DEVICE_PROCESS', 'ID_MM_PECM30', 'ID_MM_PHYSDEV_UID', 'ID_MM_PORT_TYPE_AT_SECONDARY')) + ', ENV{ID_MM_PORT_IGNORE}="1"\n'
        receipt = {'path': str(rule), 'sha256': hashlib.sha256(content.encode()).hexdigest()}
        self.transaction.record(udev_rule=receipt)
        self.release.atomic_bytes(rule, content.encode(), 0o644)
        self.command(['/usr/bin/udevadm', 'control', '--reload'])
        self.command(['/usr/bin/udevadm', 'trigger', '--action=change', '--subsystem-match=tty', '--sysname-match=gsmtty58'])
        self.command(['/usr/bin/udevadm', 'settle', '--timeout=10'])
        if self.release.file_hash(rule) != receipt['sha256']:
            raise ValueError('runtime udev rule changed during refresh')
        rule.unlink()
        self.release.sync_directory(directory)
        self.transaction.record(udev_rule=None)
        self.command(['/usr/bin/udevadm', 'control', '--reload'])

    def start_and_verify(self, before, candidate):
        self.transaction.verify(candidate)
        self.guard(before)
        self.refresh_ports(candidate)
        self.unmask()
        self.command(['/usr/bin/systemctl', 'start', 'ModemManager'], timeout=45)
        self.transaction.record(attempted_MM=self.process(self.pid('ModemManager')))
        deadline = time.monotonic() + 110
        while time.monotonic() < deadline:
            self.guard(before)
            try:
                modem = self.modem()
                self.require_ereg(modem)
                if candidate:
                    status = self.bus(modem['owner'], modem['path'], self.protocol.IMS, 'GetStatus')
                    if self.protocol.status_generation(status) <= 0:
                        raise ValueError('new native IMS API is absent')
                    configuration = self.protocol.result_value(status, 'a{sv}')['configuration-control']
                    if self.protocol.typed(configuration, 'a{sv}')['mode']['data'] != 'passive':
                        raise ValueError('new IMS owner is not passive')
                    owned = {os.readlink(path) for path in Path('/proc', str(modem['pid']), 'fd').iterdir() if path.exists()}
                    if '/dev/gsmtty58' not in owned:
                        raise ValueError('new MM does not hold DLCI58')
                elif self.protocol.IMS in modem['interfaces']:
                    raise ValueError('old baseline still exports the new IMS interface')
                mapping = Path('/proc', str(modem['pid']), 'maps').read_text()
                if not any(str(Path(self.release.PLUGIN).stat().st_ino) in line.split() and self.release.PLUGIN in line
                           for line in mapping.splitlines()):
                    raise ValueError('MM does not map the installed plugin inode')
                self.no_ims_intent()
                self.transaction.record(observed_MM=modem['process'])
                return
            except (ValueError, OSError, subprocess.SubprocessError):
                time.sleep(1)
        raise TimeoutError('passive native release acceptance was not observed')


def head(release, transaction):
    path = transaction.state.parent / 'active.json'
    if not path.exists() and not path.is_symlink():
        return None
    release.protected(path)
    value = release.read_json(path)
    if set(value) != {'transaction', 'package'} or str(uuid.UUID(value['transaction'])) != value['transaction']:
        raise ValueError('invalid deployment owner receipt')
    return value


def execute(release, transaction, runtime, arguments):
    previous = head(release, transaction)
    if previous is not None:
        path = transaction.state.parent / previous['transaction'] / 'journal.json'
        release.protected(path)
        if release.read_json(path)['phase'] not in ('accepted', 'restored-accepted'):
            raise ValueError('a prior incomplete transaction must be recovered first')
    before = runtime.before()
    if Path(release.MASK).exists() or Path(release.MASK).is_symlink():
        raise ValueError('another persistent MM service override exists')
    if shutil.disk_usage(transaction.state.parent).free < 256 * 1024 * 1024:
        raise ValueError('insufficient durable rollback headroom')
    transaction.prepare(before)
    release.save(transaction.state.parent / 'active.json', {'transaction': transaction.state.name, 'package': transaction.package_hash})
    timer = 'pecm30-ims-rollback-' + transaction.state.name
    with transaction.lock():
        runtime.command(['/usr/bin/systemd-run', '--unit=' + timer, '--on-active=420s', '--timer-property=AccuracySec=1s',
                         '/usr/bin/python3', str(SOURCE / 'upgrade-pecm30-ims-bundle.py'), '--rollback',
                         '--expect-package-sha256', arguments.expect_package_sha256, '--expect-boot-id', arguments.expect_boot_id,
                         '--transaction', str(transaction.state)])
        try:
            runtime.stop(before)
            transaction.apply()
            runtime.start_and_verify(before, True)
            transaction.record(phase='accepted')
        except BaseException:
            runtime.stop(before)
            transaction.restore()
            runtime.start_and_verify(before, False)
            transaction.record(phase='restored-accepted')
            raise
        finally:
            if transaction.journal()['phase'] in ('accepted', 'restored-accepted'):
                try:
                    runtime.command(['/usr/bin/systemctl', 'stop', timer + '.timer'])
                except subprocess.SubprocessError as error:
                    transaction.record(timer_cleanup_error=str(error))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--rollback', action='store_true')
    action.add_argument('--revert', action='store_true')
    parser.add_argument('--expect-package-sha256')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--transaction', type=Path)
    arguments = parser.parse_args(argv)
    if not (arguments.execute or arguments.preflight_only or arguments.rollback or arguments.revert):
        print(json.dumps({'hardware_access': False, 'MUX_restarted': False, 'IMS_activation': False, 'ordinary_data': False}))
        return 0
    if not arguments.expect_package_sha256 or not arguments.expect_boot_id:
        parser.error('explicit package SHA256 and boot ID are required')
    release = load('ims_release', SOURCE / 'pecm30-ims-release.py')
    release.verify_package(SOURCE, arguments.expect_package_sha256)
    parent = STATE_PARENT
    state = arguments.transaction or parent / str(uuid.uuid4())
    if state.parent != parent or str(uuid.UUID(state.name)) != state.name:
        raise ValueError('transaction must use a canonical ID in the fixed private state directory')
    transaction = release.FileTransaction(SOURCE, arguments.expect_package_sha256, state)
    runtime = Runtime(release, transaction, arguments.expect_boot_id)
    runtime.identity()
    if arguments.rollback or arguments.revert:
        with transaction.lock(timeout=240, global_scope=True), transaction.lock(timeout=240):
            journal = transaction.journal()
            if journal['phase'] == 'restored-accepted' or (journal['phase'] == 'accepted' and not arguments.revert):
                return 0
            if head(release, transaction) != {'transaction': state.name, 'package': transaction.package_hash}:
                if arguments.revert:
                    raise ValueError('revert no longer owns the deployment head')
                return 0
            before = journal['runtime']
            if before['boot'] != arguments.expect_boot_id:
                raise ValueError('rollback is bound to the original boot; no cross-boot hardware replay')
            runtime.stop(before)
            transaction.restore()
            runtime.start_and_verify(before, False)
            transaction.record(phase='restored-accepted')
        return 0
    before = runtime.before()
    if arguments.preflight_only:
        print(json.dumps({'preflight': 'passed', 'hardware_changed': False, 'MUX_changed': False}))
        return 0
    parent.mkdir(mode=0o700, exist_ok=True)
    release.protected(parent)
    with transaction.lock(global_scope=True):
        execute(release, transaction, runtime, arguments)
    print(json.dumps({'installed': True, 'transaction': str(state), 'IMS': 'passive', 'MUX_restarted': False,
                      'MD_reset': False, 'business_tested': False}))
    return 0


if __name__ == '__main__':
    os.umask(0o077)
    raise SystemExit(main())
