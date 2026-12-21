#!/usr/bin/env python3
"""Replay the pinned cold transaction scenarios plus source-derivation checks for v24."""

import importlib.util
import os
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
path = ROOT / 'scripts/build-pecm30-ims-v24-cold-package.py'
specification = importlib.util.spec_from_file_location('v24_source_derivation', path)
DERIVE = importlib.util.module_from_spec(specification)
exec(compile(path.read_bytes(), str(path), 'exec'), DERIVE.__dict__)
DERIVE.prepare()
path = DERIVE.CONTROLS / 'test-pecm30-ims-v24-cold-package.py'
specification = importlib.util.spec_from_file_location('v24_generated_tests', path)
CASES = importlib.util.module_from_spec(specification)
exec(compile(path.read_bytes(), str(path), 'exec'), CASES.__dict__)
V24ColdPackageTests = CASES.V23ColdPackageTests


class DerivationTests(unittest.TestCase):
    def test_changed_input_is_refused_before_compiling_or_importing(self):
        inputs = {name: (ROOT / 'scripts' / name).read_bytes() for name in DERIVE.INPUTS}
        for name in inputs:
            with self.subTest(name=name):
                changed = dict(inputs)
                changed[name] += b'\nraise RuntimeError("must not execute")\n'
                with self.assertRaises(ValueError):
                    DERIVE.derive(changed)

    def test_outputs_are_reproducible_and_keep_core_and_both_new_queries(self):
        inputs = {name: (ROOT / 'scripts' / name).read_bytes() for name in DERIVE.INPUTS}
        first = DERIVE.derive(inputs)
        self.assertEqual(first, DERIVE.derive(inputs))
        self.assertEqual(first['pecm30-ims-release.py'], inputs['pecm30-ims-release.py'])
        release = CASES.RELEASE
        self.assertEqual(release.OLD_MUX, release.NEW_MUX)
        self.assertNotEqual(release.OLD_PLUGIN, release.NEW_PLUGIN)
        for name, expected in DERIVE.POLICY.items():
            self.assertEqual(release.NATIVE_POLICY[name], expected)


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
