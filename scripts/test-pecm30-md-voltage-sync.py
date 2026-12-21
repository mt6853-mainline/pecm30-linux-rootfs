#!/usr/bin/env python3
"""Model regulator consumer voltage caching and run the actual persistent owner."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-voltage-sync-20261210/module'
ORIGINAL = ROOT / 'out/pecm30-md-owner-atf-20261210/module'
SPECIFICATION = importlib.util.spec_from_file_location('voltage_extract', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
EXTRACT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACT)


class VoltageSyncTests(unittest.TestCase):
    def test_only_boot_voltage_application_changes(self):
        for source in MODULE.glob('*.[ch]'):
            if source.name != 'pecm30-md-owner-core.h':
                self.assertEqual(source.read_bytes(), (ORIGINAL / source.name).read_bytes())
        original = (ORIGINAL / 'pecm30-md-owner-core.h').read_text()
        candidate = (MODULE / 'pecm30-md-owner-core.h').read_text()
        helper = EXTRACT.actual_function(candidate, 'pecm30_owner_set_boot_voltage')
        restored = candidate.replace(helper + '\n\n', '')
        restored = restored.replace('pecm30_owner_set_boot_voltage(owner->resources.supplies[index], 825000)',
                                    'regulator_set_voltage(owner->resources.supplies[index], 825000, 825000)')
        restored = restored.replace('pecm30_owner_set_boot_voltage(supply, 700000)',
                                    'regulator_set_voltage(supply, 700000, 700000)')
        self.assertEqual(restored, original)
        self.assertIn('return result ? result : regulator_sync_voltage(supply);', helper)
        self.assertIn('result != 825000', candidate)
        self.assertIn('!= 700000', candidate)

    def test_actual_owner_reapplies_cached_votes_and_preserves_failure_gates(self):
        with tempfile.TemporaryDirectory(prefix='md-voltage-sync-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            for source, destination in (('mt6853-md-power.h', 'md-power.inc'),
                                        ('mt6853-md-resources.h', 'md-resources.inc'),
                                        ('pecm30-md-resource-api.h', 'owner-api.inc'),
                                        ('pecm30-md-source-core.h', 'source-core.inc'),
                                        ('pecm30-md-owner-core.h', 'owner-core.inc')):
                text = re.sub(r'^#include .*\n', '', (MODULE / source).read_text(), flags=re.M)
                (directory / destination).write_text(text)
            fixture = (ROOT / 'scripts/tests/pecm30-md-resource-owner.c').read_text()
            setter = EXTRACT.actual_function(fixture, 'regulator_set_voltage')
            fixture = fixture.replace(setter, (ROOT / 'scripts/tests/pecm30-md-voltage-stubs.inc').read_text())
            fixture = fixture.replace('#include "owner-api.inc"',
                                      '#include "pecm30-md-source-stubs.h"\n#include "owner-api.inc"\n#include "source-core.inc"')
            fixture = fixture.replace('int main(void)', 'int prior_owner_main(void)')
            (directory / 'owner-base.inc').write_text(fixture)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts/tests'),
                            str(ROOT / 'scripts/tests/pecm30-md-voltage-sync.c'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
