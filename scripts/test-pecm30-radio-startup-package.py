#!/usr/bin/env python3
"""Offline package and non-disruptive installer safety checks."""

from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


INSTALL = load('radio_install', ROOT / 'scripts/install-pecm30-radio-startup.py')
BUILD = load('radio_build', ROOT / 'scripts/build-pecm30-radio-startup.py')
RADIO = load('radio', ROOT / 'scripts/pecm30-radio-boot.py')


class PackageTests(unittest.TestCase):
    def test_installer_default_is_offline(self):
        with patch('sys.argv', ['install']), patch.object(INSTALL, 'load_radio') as radio, \
                patch('builtins.print') as output:
            INSTALL.main()
            radio.assert_not_called()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])

    def test_preflight_and_refusals_never_write_or_stop_services(self):
        for condition in ('okay', 'already-installed', 'radio-policy', 'autotest', 'changed-plugin'):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, ExitStack() as stack:
                directory = Path(directory)
                base = directory / 'installed'
                if condition == 'already-installed':
                    base.mkdir()
                live = directory / 'live-plugin'
                live.write_bytes(b'plugin')
                radio = MagicMock()
                radio.command.return_value = '1' if condition == 'autotest' else '0'
                manifest = {'installed_files': {str(live): hashlib.sha256(b'plugin').hexdigest()}}
                radio.verify_bundle.return_value = manifest
                if condition == 'changed-plugin':
                    live.write_bytes(b'changed')
                stack.enter_context(patch.object(INSTALL, 'load_radio', return_value=radio))
                stack.enter_context(patch.object(INSTALL, 'BASE', base))
                stack.enter_context(patch.object(INSTALL, 'UNCHANGED', (str(live),)))
                stack.enter_context(patch.object(Path, 'read_text', return_value=(
                    'pecm30.radio=1' if condition == 'radio-policy' else 'safe cmdline')))
                command = stack.enter_context(patch.object(INSTALL.subprocess, 'run'))
                copy = stack.enter_context(patch.object(INSTALL.shutil, 'copytree'))
                if condition == 'okay':
                    result = INSTALL.install(False)
                    self.assertFalse(result['installed'])
                    self.assertFalse(result['live_modem_stopped'])
                else:
                    with self.assertRaises(ValueError):
                        INSTALL.install(True)
                command.assert_not_called()
                copy.assert_not_called()

    def test_frozen_package_is_complete_and_does_not_mutate_old_pack(self):
        previous = {path.name: BUILD.digest(path) for path in BUILD.PACK.iterdir() if path.is_file()}
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'staging')
            manifest = json.loads((output / 'bundle/bundle.json').read_text())
            self.assertEqual(set(manifest['installed_files']), set(RADIO.INSTALLED_NAMES))
            expected = {'pecm30-radio-boot.py', 'n_gsm.ko', *['assets/' + name for name in RADIO.ASSET_NAMES]}
            self.assertEqual(set(manifest['files']), expected)
            for name, digest in manifest['files'].items():
                self.assertEqual(BUILD.digest(output / 'bundle' / name), digest)
            for name, digest in manifest['installed_files'].items():
                self.assertEqual(BUILD.digest(output / 'install' / name.lstrip('/')), digest)
            pins = json.loads((output / 'bundle/assets/pins.json').read_text())
            original = json.loads((BUILD.PACK / 'pins.json').read_text())
            expected_pins = dict(original)
            expected_pins['pecm30-md-stage-start.py'] = BUILD.digest(ROOT / 'scripts/pecm30-md-stage-start.py')
            self.assertEqual(pins, expected_pins)
            self.assertEqual((output / 'bundle/assets/pecm30-md-stage-start.py').read_bytes(),
                             (ROOT / 'scripts/pecm30-md-stage-start.py').read_bytes())
            self.assertEqual(manifest['scp_ccism_profile'], 'stock-not-negotiated')
            self.assertFalse(manifest['ccism_boundary_snapshots'])
            self.assertEqual(manifest['installed_files']['/usr/lib/ModemManager/libmm-plugin-pecm30.so'],
                             BUILD.DEFAULT_PLUGIN_HASH)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
        self.assertEqual({path.name: BUILD.digest(path) for path in BUILD.PACK.iterdir() if path.is_file()}, previous)

    def test_stock_profile_never_silently_enables_legacy_phase_capture(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = Path(directory) / 'staging'
            with self.assertRaises(ValueError):
                BUILD.build(output, capture_ccism=True)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
