#!/usr/bin/env python3
"""Run the strict full-package checks against the native-network-only extension."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('creg_network_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('creg_network_package', 'scripts/build-pecm30-creg-network.py')
FIXTURE.UPGRADE = load('creg_network_upgrade', 'scripts/upgrade-pecm30-creg-network.py')
PackageTests = FIXTURE.PackageTests


if __name__ == '__main__':
    unittest.main()
