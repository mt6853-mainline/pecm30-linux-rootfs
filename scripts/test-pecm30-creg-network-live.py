#!/usr/bin/env python3
"""Run the read-only entrypoint and helper-pin checks for the native-network profile."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('creg_network_live_fixture', 'scripts/test-pecm30-creg-state-live.py')
FIXTURE.LIVE = load('creg_network_live_test', 'scripts/pecm30-creg-network-live.py')
LiveTests = FIXTURE.LiveTests


if __name__ == '__main__':
    unittest.main()
