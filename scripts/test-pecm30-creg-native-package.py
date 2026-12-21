#!/usr/bin/env python3
"""Reject registration without native CS policy proof and validate the exact plugin-only package."""

import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('creg_native_package_fixture', 'scripts/test-pecm30-creg-vendor-package.py')
FIXTURE.FIXTURE.PACKAGE = load('creg_native_package', 'scripts/build-pecm30-creg-native.py')
FIXTURE.FIXTURE.UPGRADE = load('creg_native_upgrade', 'scripts/upgrade-pecm30-creg-native.py')


class PackageTests(FIXTURE.PackageTests):
    def test_verified_native_network_message_is_saved_and_conflicting_proof_is_refused(self):
        message = 'native CREG policy verified mode 1 on network DLCI3; EPS location policy unchanged'
        utility = MagicMock()
        utility.command.side_effect = ['123', message, '123', message]

        def save(path, value):
            with path.open('x') as output:
                json.dump(value, output)

        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            evidence = directory / ('upgrade-' + FIXTURE.FIXTURE.UPGRADE.BOOT_ID)
            evidence.mkdir()
            FIXTURE.FIXTURE.UPGRADE.require_policy_readback(SimpleNamespace(save=save), FIXTURE.FIXTURE.PACKAGE, utility, directory)
            proof = evidence / 'CS-policy-verified.json'
            value = json.loads(proof.read_text())
            self.assertEqual(value['native_network_readback'], 1)
            self.assertFalse(value['registration_alone_accepted'])
            value['MM_PID'] = '456'
            proof.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                FIXTURE.FIXTURE.UPGRADE.require_policy_readback(SimpleNamespace(save=save), FIXTURE.FIXTURE.PACKAGE, utility, directory)


if __name__ == '__main__':
    unittest.main()
