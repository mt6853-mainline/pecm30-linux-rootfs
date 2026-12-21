#!/usr/bin/env python3
"""Apply the actual orderly shutdown and reset-register tests to the new boot-bound controller."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


WRAPPER = load('q6_handoff_wrapper', ROOT / 'artifacts/pecm30-md-unowned-ims-20261210/controlled-handoff-once.py')
TESTS = load('accepted_handoff_tests', ROOT / 'scripts/test-pecm30-async-handoff.py')
TESTS.CONTROL = WRAPPER.controller(ROOT / 'artifacts/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py')


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromModule(TESTS)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    raise SystemExit(not result.wasSuccessful())
