#!/usr/bin/env python3
"""Run complete package and offline entrypoint checks for the observed vendor-mode3 correction."""

import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('creg_vendor_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('creg_vendor_package', 'scripts/build-pecm30-creg-vendor.py')
FIXTURE.UPGRADE = load('creg_vendor_upgrade', 'scripts/upgrade-pecm30-creg-vendor.py')
class PackageTests(FIXTURE.PackageTests):
    def test_registration_without_current_process_network_readback_is_rejected(self):
        utility = MagicMock()
        utility.command.side_effect = ['123', 'registered/home/attached but no readback']
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_policy_readback(MagicMock(), FIXTURE.PACKAGE, utility, Path(directory))
            self.assertFalse(list(Path(directory).rglob('CS-policy-verified.json')))

    def test_verified_native_network_message_is_saved_and_conflicting_proof_is_refused(self):
        message = 'native CREG policy verified mode 1 on AT port 2; EPS location policy unchanged'
        utility = MagicMock()
        utility.command.side_effect = ['123', message, '123', message]

        def save(path, value):
            with path.open('x') as output:
                json.dump(value, output)

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            evidence = directory / ('upgrade-' + FIXTURE.UPGRADE.BOOT_ID)
            evidence.mkdir()
            FIXTURE.UPGRADE.require_policy_readback(SimpleNamespace(save=save), FIXTURE.PACKAGE, utility, directory)
            proof = evidence / 'CS-policy-verified.json'
            value = json.loads(proof.read_text())
            self.assertEqual(value['native_network_readback'], 1)
            self.assertFalse(value['registration_alone_accepted'])
            value['MM_PID'] = '456'
            proof.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                FIXTURE.UPGRADE.require_policy_readback(SimpleNamespace(save=save), FIXTURE.PACKAGE, utility, directory)


if __name__ == '__main__':
    unittest.main()
