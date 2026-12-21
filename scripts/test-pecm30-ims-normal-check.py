#!/usr/bin/env python3
"""Check the normal-boot reader against an actual isolated candidate swap."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__' and '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(dir=ROOT / 'out') as scratch:
        mapped = Path('/workspace') / Path(scratch).relative_to(ROOT)
        raise SystemExit(subprocess.run(['unshare', '-Ur', 'bwrap', '--perms', '0755', '--tmpfs', '/',
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--ro-bind', ROOT, '/workspace', '--bind', scratch, mapped,
            '--dev', '/dev', '--proc', '/proc', '--unshare-net', '--die-with-parent', '--chdir', '/workspace',
            '--clearenv', '--setenv', 'PATH', '/usr/bin:/usr/sbin', '--setenv', 'LC_ALL', 'C', '--', sys.executable,
            '-IB', '/workspace/scripts/test-pecm30-ims-normal-check.py', '--inside', mapped, *sys.argv[1:]], timeout=90).returncode)


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECK = load(ROOT / 'scripts/pecm30-ims-normal-check.py')
FIXTURE = load(ROOT / 'scripts/test-pecm30-ims-rsra-files.py')
STAGE = ROOT / 'out/pecm30-ims-withdraw-20261213/stage-v1'
OP = load(STAGE / 'pecm30-ims-park-isolated.py')
TRACE = ROOT / 'artifacts/pecm30-ims-preflight-20261213'
BOOT = '44444444-5555-4666-8777-888888888888'
MASKED = FIXTURE.BOOT


class Exchange(unittest.TestCase):
    def setUp(self):
        live = FIXTURE.EarlyTests('test_round_trip')
        self.addCleanup(live.doCleanups)
        live.setUp()
        self.root = live.root
        self.stage = self.root / 'stage'
        shutil.copytree(STAGE, self.stage)
        proof = dict(live.proof, rsra_delta=CHECK.DELTA)
        self.files = OP.FILES.RsraFiles(self.stage / 'delta-v1', MASKED, lambda: proof, root=self.root, early=True)

    def verify(self):
        return CHECK.published(self.stage, MASKED, self.root)

    def test_install_and_verify_real_boot_programs(self):
        self.files.run()
        before = self.files.inventory()
        api, baseline, manifest = self.verify()
        self.assertEqual(len(before), 74)
        self.assertEqual(len(baseline['nv_original']), 5)
        self.assertEqual(api['FILES'].EARLY_DELTA, CHECK.DELTA)
        radio = self.root / 'var/lib/pecm30-radio-startup'
        orchestrator = load(radio / 'pecm30-radio-boot.py')
        startup = orchestrator.load_startup(radio)
        with patch.object(os, 'uname', return_value=SimpleNamespace(release=CHECK.RELEASE, version=CHECK.VERSION)):
            bundle = orchestrator.verify_bundle(radio, self.root)
            pins = startup.verify_pack(radio / 'assets')
        self.assertEqual(pins['pecm30-md-loader.ko'], manifest['files']['candidate/loader'])
        self.assertEqual(bundle['installed_files'][manifest['targets']['plugin']], manifest['files']['candidate/plugin'])
        self.assertEqual(before, self.files.inventory())
        self.assertEqual(self.files.position(), (5, True))

    def test_reject_each_interruption_and_rollback(self):
        def checkpoint(key):
            with self.subTest(key=key):
                if key == 'head' and self.files.head.exists():
                    self.verify()
                else:
                    with self.assertRaises((ValueError, FileNotFoundError)):
                        self.verify()
        self.files.checkpoint = checkpoint
        self.files.run()
        self.files.run(rollback=True)
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.verify()

    def test_wrong_masked_boot(self):
        self.files.run()
        with self.assertRaises(ValueError):
            CHECK.published(self.stage, BOOT, self.root)

    def test_mutated_or_replaced_files(self):
        self.files.run()
        for name in ('plugin', 'loader', 'runtime', 'pins', 'bundle'):
            path = self.files.target(self.files.targets[name])
            old = path.with_name('saved')
            path.rename(old)
            shutil.copy2(old, path)
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.verify()
            old.replace(path)
        (self.files.state / 'plugin').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.verify()

    def test_helper_must_match(self):
        self.files.run()
        (self.stage / 'delta-v1/isolated/pecm30-ims-netagent.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.verify()


class Boundary(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=sys.argv[2])))
        self.encoder = json.loads((TRACE / 'status.json').read_bytes())['data'][0]
        self.cmdline = json.loads((ROOT / 'out/pecm30-ims-early-20261213/boot/normal.json').read_bytes())['header_and_fdt_bootargs']
        self.write('proc/device-tree/compatible', b'oppo,pecm30\0mediatek,mt6853\0')
        self.write('sys/kernel/notes', (ROOT / 'artifacts/pecm30-ims-early-20261213/notes-305').read_bytes())
        self.write('proc/sys/kernel/random/boot_id', BOOT.encode())
        self.write('proc/cmdline', self.cmdline.encode())
        self.kernel = SimpleNamespace(release=CHECK.RELEASE, version=CHECK.VERSION)
        self.enterContext(patch.object(os, 'uname', return_value=self.kernel))

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        target.write_bytes(data)
        return target

    def test_boot_policy(self):
        CHECK.identity(BOOT, MASKED, self.root)
        for extra in (' systemd.mask=user@.service', ' pecm30.radio=1', ' oplusboot.serialno=' + CHECK.SERIAL,
                      ' androidboot.serialno=other', ' init=/bin/sh'):
            self.write('proc/cmdline', (self.cmdline + extra).encode())
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                CHECK.identity(BOOT, MASKED, self.root)
        self.write('proc/cmdline', self.cmdline.encode())
        with self.assertRaises(ValueError):
            CHECK.identity(BOOT, BOOT, self.root)
        self.write('sys/kernel/notes', b'wrong')
        with self.assertRaises(ValueError):
            CHECK.identity(BOOT, MASKED, self.root)

    def test_leftovers(self):
        for item in ('sys/module/pecm30_dpmaif', 'run/pecm30-ims-control/lease', 'run/pecm30-ims-notification/lease.next',
                     'run/pecm30-apn/lease', 'run/netns/pecm30-ims-private', 'run/pecm30-ims-private',
                     'var/lib/pecm30-ims-private-' + BOOT, 'sys/class/net/ccmni1'):
            path = self.write(item, b'')
            with self.subTest(item=item), self.assertRaises(ValueError):
                CHECK.identity(BOOT, MASKED, self.root)
            path.unlink()

    def test_ereg_ownership(self):
        modules = dict(pecm30_md_resource_owner=91, pecm30_md_loader=92)
        lock = self.write('run/pecm30-ereg/lock', b'')
        self.write('run/pecm30-ereg/lease', f'PECM30-EREG1\n{BOOT}:{CHECK.SERIAL}:91:92:1\n345\n567\n0\n5\n'.encode())
        descriptor = self.write('proc/345/fd/1', b'')
        descriptor.unlink()
        descriptor.symlink_to(lock)
        CHECK.ereg(BOOT, modules, (345, 567), self.root)
        for boot, loader, start in ((MASKED, 92, 567), (BOOT, 94, 567), (BOOT, 92, 568)):
            with self.assertRaises(ValueError):
                CHECK.ereg(boot, dict(modules, pecm30_md_loader=loader), (345, start), self.root)
        descriptor.unlink()
        with self.assertRaises(ValueError):
            CHECK.ereg(BOOT, modules, (345, 567), self.root)

    def test_passive_response(self):
        self.assertEqual(CHECK.passive(self.encoder), (1, 1, 1))
        for group, field, bad in [(None, 'registered', True), (None, 'sms-submit-quiet', False),
                ('configuration-control', 'private-interface-generation', 1), ('configuration-control', 'mode', 'faulted'),
                ('speech-audio', 'attempted', True), ('apn-preparation', 'durable-intent', True),
                ('transport-observation', 'known', True), ('provisioning', 'pending', True)]:
            record = self.encoder[group]['data'] if group else self.encoder
            with self.subTest(field=field), patch.dict(record[field], data=bad), self.assertRaises(ValueError):
                CHECK.passive(self.encoder)

    def test_no_active_dbus_method(self):
        def reply(*args):
            self.assertIn('--auto-start=no', args)
            self.assertIn(':1.22', args)
            if 'get-property' in args:
                return json.dumps({'data': {'Calls': [], 'Bearers': [], 'RegistrationState': 1, 'AccessTechnologies': 32768}[args[-1]]})
            self.assertEqual(args[-1], 'GetStatus')
            return json.dumps({'data': [self.encoder]})
        with patch.object(CHECK, 'command', side_effect=reply):
            self.assertEqual(CHECK.observe(':1.22'), (32768, (1, 1, 1)))

    def test_foreign_bus_or_unstable_manager(self):
        helper = dict(check_manager=lambda *args: None, driver_absent=lambda: None, nv_read_only=lambda: None)
        for name in ('identity', 'providers', 'process', 'ereg', 'network', 'observe'):
            self.enterContext(patch.object(CHECK, name, return_value=(427, 541)))
        for answers in [[(':1.5', 426)], [(':1.5', 427), (':1.6', 427)]]:
            with patch.object(CHECK, 'owner', side_effect=answers), self.assertRaises(ValueError):
                CHECK.snapshot(BOOT, MASKED, helper, 'mock')


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(argv=[sys.argv[0], *sys.argv[3:]])
