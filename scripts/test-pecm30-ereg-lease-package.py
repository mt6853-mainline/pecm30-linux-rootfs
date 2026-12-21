#!/usr/bin/env python3
"""Verify the complete plugin-only delta and safe hardware-free transaction entrypoints."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('ereg_lease_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('ereg_lease_builder', 'scripts/build-pecm30-ereg-lease.py')
FIXTURE.UPGRADE = load('ereg_lease_updater', 'scripts/upgrade-pecm30-ereg-lease.py')


class PackageTests(FIXTURE.PackageTests):
    def test_independent_rollback_must_use_native_restoration_wrapper(self):
        source = (ROOT / 'scripts/upgrade-pecm30-ereg-lease.py').read_text()
        self.assertIn('native.require_native_restoration(core, original_command, pid, SOURCE)', source)
        self.assertIn("str(SOURCE / 'upgrade-pecm30-ereg-lease.py')", source)
        self.assertIn("if (LEASE / 'lease').exists():", source)
        self.assertNotIn("systemctl', 'restart'", source)


if __name__ == '__main__':
    unittest.main()
