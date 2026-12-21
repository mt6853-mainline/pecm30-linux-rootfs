#!/usr/bin/env python3
"""Run the native-only callback and transaction tests against the diagnostic candidate."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


RUNTIME = load('creg_diagnostic_runtime', 'scripts/test-pecm30-creg-native-runtime.py')
RUNTIME.CANDIDATE = ROOT / 'out/pecm30-modemmanager-creg-diagnostic-20261210'
PACKAGE = load('creg_diagnostic_package', 'scripts/test-pecm30-creg-native-package.py')
PACKAGE.FIXTURE.FIXTURE.PACKAGE = load('creg_diagnostic_builder', 'scripts/build-pecm30-creg-diagnostic.py')
PACKAGE.FIXTURE.FIXTURE.UPGRADE = load('creg_diagnostic_updater', 'scripts/upgrade-pecm30-creg-diagnostic.py')


class RuntimeTests(RUNTIME.NativeTests):
    pass


class PackageTests(PACKAGE.PackageTests):
    pass


if __name__ == '__main__':
    unittest.main()
