#!/usr/bin/env python3
"""Offline install, rollback and refusal tests for original MDOTA assets."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('mdota_install', ROOT / 'scripts/install-pecm30-mdota.py')
INSTALL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALL)


class InstallTests(unittest.TestCase):
    def test_real_pinned_archive_exact_inventory(self):
        with patch.object(INSTALL, 'SOURCE', ROOT / 'out/pecm30-mdota-assets-20261211/assets'):
            contents = INSTALL.assets()
            self.assertEqual(len(contents), 167)
            self.assertEqual(sum(map(len, contents.values())), 18136)

    def test_default_no_hardware_or_files(self):
        with patch('sys.argv', ['install']), patch.object(INSTALL, 'gate') as gate, \
                patch.object(INSTALL, 'assets') as assets, patch('builtins.print'):
            INSTALL.main()
            gate.assert_not_called()
            assets.assert_not_called()

    def test_protected_refuses_links_and_writable_inputs(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            root = Path(directory)
            ordinary = root / 'ordinary'
            ordinary.write_text('bytes')
            linked = root / 'linked'
            linked.symlink_to(ordinary)
            with self.assertRaises(ValueError):
                INSTALL.protected(linked)
            ordinary.chmod(0o666)
            with self.assertRaises(ValueError):
                INSTALL.protected(ordinary)

    def test_install_rollback_partial_failure_and_unknown_tree(self):
        for variant in ('normal', 'foreign-target', 'foreign-unit', 'gate-refused', 'mount-failed', 'foreign-tree'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                root = Path(directory)
                state = root / 'var/lib/pecm30-mdota-20261211'
                state.parent.mkdir(parents=True)
                target = root / 'vendor/etc/mdota'
                target.parent.mkdir(parents=True)
                unit = root / 'etc/systemd/system/vendor-etc-mdota.mount'
                unit.parent.mkdir(parents=True)
                dropin = unit.parent / 'pecm30-radio-start.service.d/50-mdota.conf'
                contents = {'MTK_TEST.ini': b'original\x00\xff'}
                if variant == 'foreign-target':
                    target.mkdir()
                if variant == 'foreign-unit':
                    unit.write_text('foreign')
                with patch.multiple(INSTALL, STATE=state, TREE=state / 'tree', TARGET=target, UNIT=unit, DROPIN=dropin), \
                        patch.object(INSTALL, 'assets', return_value=contents), \
                        patch.object(INSTALL, 'gate', return_value={'boot': 'fresh'}) as gate, \
                        patch.object(INSTALL, 'verify_mount') as verify_mount, \
                        patch.object(INSTALL, 'command', return_value='') as command, \
                        patch.object(INSTALL.subprocess, 'run') as mount_query:
                    mount_query.return_value.returncode = 1
                    if variant == 'gate-refused':
                        gate.side_effect = ValueError('not isolated')
                    if variant == 'mount-failed':
                        command.side_effect = [None, RuntimeError('mount failed')]
                    if variant in ('foreign-target', 'foreign-unit', 'gate-refused', 'mount-failed'):
                        with self.assertRaises((ValueError, RuntimeError)):
                            INSTALL.install('fresh')
                        if variant != 'mount-failed':
                            self.assertFalse(state.exists())
                            continue
                        command.side_effect = None
                    else:
                        self.assertEqual(INSTALL.install('fresh')['phase'], 'installed-inactive-readonly')
                        INSTALL.verify_files(contents)
                        with self.assertRaises(ValueError):
                            INSTALL.install('fresh')
                    if variant == 'foreign-tree':
                        (state / 'tree').chmod(0o700)
                        (state / 'tree/foreign').write_text('unknown')
                        with self.assertRaises(ValueError):
                            INSTALL.rollback('fresh')
                        (state / 'tree/foreign').unlink()
                        (state / 'tree').chmod(0o555)
                    self.assertEqual(INSTALL.rollback('fresh')['phase'], 'restored-inactive')
                    self.assertFalse(target.exists())
                    self.assertFalse(unit.exists())
                    self.assertFalse(dropin.exists())
                    self.assertFalse((state / 'tree').exists())
                    with self.assertRaises(ValueError):
                        INSTALL.rollback('fresh')


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
