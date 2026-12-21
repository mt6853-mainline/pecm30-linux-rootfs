#!/usr/bin/env python3
"""Exercise production cold guards with explicit systemd/process/NV block/ioctl fixtures; never read NV payloads."""

from contextlib import contextmanager, ExitStack
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_cold_guard', ROOT / 'scripts/pecm30-speech-cold-guard.py')
GUARD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(GUARD)
BOOT = '11111111-2222-4333-8444-555555555555'
OUTPUT = ROOT / 'out/pecm30-speech-cold-20261212'


@contextmanager
def fixture():
    with tempfile.TemporaryDirectory(prefix='guard-test-', dir=OUTPUT) as temporary:
        root = Path(temporary)
        def write(name, text):
            path = root / name.lstrip('/')
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            path.write_text(text)
        write('/proc/sys/kernel/random/boot_id', BOOT + '\n')
        arguments = ['androidboot.serialno=' + GUARD.SERIAL, 'pecm30.radio=1', 'init=/sbin/init']
        arguments += ['systemd.mask=' + unit for unit in (*GUARD.UNITS, 'user@.service')]
        write('/proc/cmdline', ' '.join(arguments) + '\n')
        mounts = ['1 0 0:1 / /run rw,nosuid - tmpfs tmpfs rw']
        nodes = {}
        for index, (name, size) in enumerate(GUARD.NV.items()):
            write('/dev/disk/by-partlabel/' + name, 'fixture only; never read as NV')
            device = '8:' + str(100 + index)
            write('/sys/dev/block/' + device + '/uevent', 'DEVTYPE=partition\nPARTNAME=' + name + '\n')
            nodes[name] = SimpleNamespace(st_mode=stat.S_IFBLK | 0o640, st_uid=0, st_gid=0,
                                         st_dev=1, st_ino=1000 + index, st_rdev=os.makedev(8, 100 + index),
                                         readonly=1, size=size)
            if name != 'nvram':
                mounts.append(str(index + 10) + ' 1 ' + device + ' / /mnt/' + name + ' ro - ext4 /dev/' + name + ' ro,norecovery')
        write('/proc/self/mountinfo', '\n'.join(mounts) + '\n')
        mask = root / 'run/systemd/generator.early/user@.service'
        mask.parent.mkdir(mode=0o755, parents=True)
        mask.symlink_to('/dev/null')
        commands = []
        queries = []
        state = SimpleNamespace(root=root, nodes=nodes, write=write, commands=commands, queries=queries,
                                unit_failures={}, profiles='802-11-wireless:yes\ngsm:no', scan_calls=0,
                                scan_value={'checked_processes': 5, 'ALSA_open_fds': False, 'media_processes': False},
                                version=GUARD.VERSION, release=GUARD.KERNEL, after_ioctl=None)
        def run(arguments):
            commands.append(arguments)
            if arguments[0] == '/usr/bin/nmcli':
                return state.profiles
            if arguments[1] == 'list-units':
                return 'user@1000.service masked inactive dead User Manager'
            name = arguments[2]
            values = {'Id': name, 'LoadState': 'masked', 'ActiveState': 'inactive', 'SubState': 'dead', 'MainPID': '0'}
            values.update(state.unit_failures.get(name, {}))
            return '\n'.join(key + '=' + value for key, value in values.items())
        def scan(path):
            assert path == root
            state.scan_calls += 1
            return state.scan_value
        state.run, state.scan = run, scan
        real_fstat = os.fstat
        real_stat = os.stat
        def fstat(descriptor):
            path = Path(os.readlink('/proc/self/fd/' + str(descriptor)))
            if path.parent == root / 'dev/disk/by-partlabel':
                return nodes[path.name]
            return real_fstat(descriptor)
        def metadata(path, *arguments, **keywords):
            path = Path(path)
            if path.parent == root / 'dev/disk/by-partlabel':
                return nodes[path.name]
            if path in (mask, mask.parent, mask.parent.parent, root / 'run'):
                observed = real_stat(path, *arguments, **keywords)
                return SimpleNamespace(st_mode=observed.st_mode, st_uid=0)
            return real_stat(path, *arguments, **keywords)
        def ioctl(descriptor, operation, buffer, mutate):
            name = Path(os.readlink('/proc/self/fd/' + str(descriptor))).name
            queries.append((name, operation))
            if operation == GUARD.BLKROGET:
                buffer[0] = nodes[name].readonly
            elif operation == GUARD.BLKGETSIZE64:
                buffer[0] = nodes[name].size
            else:
                raise AssertionError('no BLKROSET, data or modem ioctl is permitted')
            if state.after_ioctl:
                state.after_ioctl(name, operation)
            return 0
        with ExitStack() as stack:
            stack.enter_context(patch.object(GUARD.os, 'geteuid', return_value=0))
            stack.enter_context(patch.object(GUARD.os, 'fstat', side_effect=fstat))
            stack.enter_context(patch.object(GUARD.os, 'stat', side_effect=metadata))
            stack.enter_context(patch.object(GUARD.fcntl, 'ioctl', side_effect=ioctl))
            state.guard = GUARD.InactiveSpeechGuard(BOOT, root=root, run=run, scan=scan,
                    uname=lambda: SimpleNamespace(release=state.release, version=state.version))
            try:
                yield state
            finally:
                state.guard.close()


class ColdGuardTests(unittest.TestCase):
    def test_real_systemd_generator_produces_the_template_mask_in_a_private_namespace(self):
        with tempfile.TemporaryDirectory(prefix='generator-test-', dir=OUTPUT) as temporary:
            root = Path(temporary)
            cmdline = root / 'cmdline'
            cmdline.write_text('systemd.mask=user@.service\n')
            normal, early, late = root / 'normal', root / 'early', root / 'late'
            for path in (normal, early, late):
                path.mkdir(mode=0o700)
            subprocess.run(['unshare', '-Ur', 'bwrap', '--ro-bind', '/', '/', '--bind', temporary, temporary,
                            '--dev', '/dev', '--proc', '/proc', '--ro-bind', str(cmdline), '/proc/cmdline',
                            '--tmpfs', '/tmp', '--unshare-net', '--die-with-parent', '--',
                            '/usr/lib/systemd/system-generators/systemd-debug-generator', str(normal), str(early), str(late)],
                           check=True, capture_output=True, text=True, timeout=20)
            self.assertEqual(os.readlink(early / 'user@.service'), '/dev/null')
            self.assertFalse((normal / 'user@.service').is_symlink())
            self.assertFalse((late / 'user@.service').is_symlink())

    def test_all_original_nv_checks_are_pinned_readonly_and_never_read_data(self):
        real_open = os.open
        with fixture() as state, patch.object(GUARD.os, 'open', wraps=real_open) as opened:
            first = state.guard()
            second = state.guard()
            self.assertEqual(first['original_nv'], second['original_nv'])
            self.assertEqual(len(first['original_nv']), 5)
            self.assertEqual(opened.call_count, 5)
            for call in opened.call_args_list:
                self.assertEqual(call.args[1], os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
            self.assertEqual(len(state.queries), 20)
            self.assertFalse(first['hardware_started'])
            self.assertFalse(first['AT_sent'])
            self.assertEqual(state.scan_calls, 2)
            self.assertTrue(all(command[1] in ('show', 'list-units', '-t') for command in state.commands))

    def test_serial_boot_kernel_masks_and_runtime_fail_before_nv_opens(self):
        for failure in ('serial', 'boot', 'kernel', 'version', 'user-mask', 'display-mask', 'runtime', 'radio', 'init'):
            with self.subTest(failure=failure), fixture() as state, patch.object(GUARD.os, 'open') as opened:
                if failure in ('serial', 'user-mask', 'display-mask', 'radio', 'init'):
                    path = state.root / 'proc/cmdline'
                    content = path.read_text()
                    content = content.replace({'serial': GUARD.SERIAL, 'user-mask': 'systemd.mask=user@.service',
                                               'display-mask': 'systemd.mask=display-manager.service', 'radio': 'pecm30.radio=1',
                                               'init': 'init=/sbin/init'}[failure], 'invalid')
                    path.write_text(content)
                elif failure == 'boot':
                    state.write('/proc/sys/kernel/random/boot_id', GUARD.SOURCE_BOOT)
                elif failure == 'kernel':
                    state.release = 'unrelated'
                elif failure == 'version':
                    state.version = '#303'
                else:
                    state.write('/proc/self/mountinfo', '')
                with self.assertRaises(ValueError):
                    state.guard()
                opened.assert_not_called()

    def test_provider_lease_user_bus_or_active_service_refuses_before_nv(self):
        for failure in ('provider', 'lease', 'userbus', 'MM-active', 'user-active', 'user-unmasked', 'cellular-autoconnect'):
            with self.subTest(failure=failure), fixture() as state, patch.object(GUARD.os, 'open') as opened:
                if failure == 'provider':
                    (state.root / 'sys/module/pecm30_md_loader').mkdir(parents=True)
                elif failure == 'lease':
                    (state.root / 'run/pecm30-apn').mkdir(parents=True)
                elif failure == 'userbus':
                    state.write('/run/user/1000/bus', 'not proof of quiescence')
                elif failure == 'MM-active':
                    state.unit_failures['ModemManager.service'] = {'ActiveState': 'active', 'MainPID': '5'}
                elif failure == 'user-active':
                    state.unit_failures['user@1000.service'] = {'ActiveState': 'active', 'MainPID': '9'}
                elif failure == 'user-unmasked':
                    state.unit_failures['user@1000.service'] = {'LoadState': 'loaded'}
                else:
                    state.profiles = 'gsm:yes'
                with self.assertRaises(ValueError):
                    state.guard()
                opened.assert_not_called()

    def test_actual_user_template_mask_is_required_not_only_cmdline_or_empty_bus(self):
        for failure in ('absent', 'wrong-link', 'regular-file', 'writable-parent'):
            with self.subTest(failure=failure), fixture() as state, patch.object(GUARD.os, 'open') as opened:
                mask = state.root / 'run/systemd/generator.early/user@.service'
                if failure == 'writable-parent':
                    mask.parent.chmod(0o777)
                else:
                    mask.unlink()
                    if failure == 'wrong-link':
                        mask.symlink_to('/usr/lib/systemd/system/user@.service')
                    elif failure == 'regular-file':
                        mask.write_text('not a mask')
                with self.assertRaises(ValueError):
                    state.guard()
                opened.assert_not_called()

    def test_nv_readonly_size_identity_alias_and_filesystem_fail_closed(self):
        for failure in ('readonly', 'size', 'alias', 'kernel-name', 'mounted-rw', 'world-writable', 'not-block'):
            with self.subTest(failure=failure), fixture() as state:
                if failure == 'readonly':
                    state.nodes['nvram'].readonly = 0
                elif failure == 'size':
                    state.nodes['nvram'].size -= 1
                elif failure == 'alias':
                    state.nodes['nvdata'].st_rdev = state.nodes['nvram'].st_rdev
                elif failure == 'kernel-name':
                    state.write('/sys/dev/block/8:100/uevent', 'DEVTYPE=partition\nPARTNAME=other\n')
                elif failure == 'mounted-rw':
                    path = state.root / 'proc/self/mountinfo'
                    path.write_text(path.read_text().replace('ro,norecovery', 'rw'))
                elif failure == 'world-writable':
                    state.nodes['nvram'].st_mode |= 0o002
                else:
                    state.nodes['nvram'].st_mode = stat.S_IFREG | 0o640
                with self.assertRaises(ValueError):
                    state.guard()
                self.assertTrue(state.guard.failed)

    def test_scope_drift_after_nv_and_failed_guard_never_retries_implicitly(self):
        with fixture() as state:
            state.after_ioctl = lambda name, operation: state.write('/proc/sys/kernel/random/boot_id', GUARD.SOURCE_BOOT)
            with self.assertRaises(ValueError):
                state.guard()
            count = len(state.queries)
            state.after_ioctl = None
            state.write('/proc/sys/kernel/random/boot_id', BOOT)
            with self.assertRaises(ValueError):
                state.guard()
            self.assertEqual(len(state.queries), count)

    def test_pinned_nv_identity_and_ro_drift_are_rechecked(self):
        for failure in ('inode', 'readonly'):
            with self.subTest(failure=failure), fixture() as state:
                state.guard()
                if failure == 'inode':
                    state.nodes['nvram'].st_ino += 1
                else:
                    state.nodes['protect2'].readonly = 0
                with self.assertRaises(ValueError):
                    state.guard()

    def test_close_closes_all_pinned_fds_and_cannot_reopen(self):
        with fixture() as state:
            state.guard()
            descriptors = list(state.guard.descriptors.values())
            state.guard.close()
            for descriptor in descriptors:
                with self.assertRaises(OSError):
                    os.read(descriptor, 1)
            with patch.object(GUARD.os, 'open') as opened, self.assertRaises(ValueError):
                state.guard()
            opened.assert_not_called()

    def test_bad_process_proof_is_not_accepted_as_media_quiet(self):
        for value in ({}, {'ALSA_open_fds': True, 'media_processes': False},
                      {'ALSA_open_fds': False, 'media_processes': True}):
            with fixture() as state, patch.object(GUARD.os, 'open') as opened:
                state.scan_value = value
                with self.assertRaises(ValueError):
                    state.guard()
                opened.assert_not_called()

    def test_real_process_scanner_uses_metadata_only_and_rejects_media_or_alsa_fd(self):
        with tempfile.TemporaryDirectory(prefix='proc-test-', dir=OUTPUT) as temporary:
            root = Path(temporary)
            process = root / 'proc/123'
            (process / 'fd').mkdir(parents=True)
            (process / 'stat').write_text('123 (fixture) S ' + '0 ' * 18 + '999 ' + '0 ' * 5)
            (process / 'comm').write_text('ordinary\n')
            (process / 'cmdline').write_bytes(b'/usr/bin/ordinary\0')
            self.assertFalse(GUARD.processes(root)['ALSA_open_fds'])
            (process / 'cmdline').write_bytes(b'/bin/bash\0/usr/local/bin/pecm30-audio-jack\0')
            with self.assertRaisesRegex(ValueError, 'media or graphical'):
                GUARD.processes(root)
            (process / 'cmdline').write_bytes(b'/usr/bin/systemd\0--user\0')
            with self.assertRaisesRegex(ValueError, 'unmanaged user'):
                GUARD.processes(root)
            (process / 'cmdline').write_bytes(b'/usr/bin/ordinary\0')
            descriptor = process / 'fd/3'
            descriptor.touch()
            real_stat = Path.stat
            def metadata(path, *arguments, **keywords):
                if path == descriptor:
                    return SimpleNamespace(st_mode=stat.S_IFCHR | 0o600, st_rdev=os.makedev(116, 0))
                return real_stat(path, *arguments, **keywords)
            with patch.object(Path, 'stat', metadata), self.assertRaisesRegex(ValueError, 'ALSA character'):
                GUARD.processes(root)


if __name__ == '__main__':
    unittest.main()
