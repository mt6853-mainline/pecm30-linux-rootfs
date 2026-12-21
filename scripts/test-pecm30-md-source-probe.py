#!/usr/bin/env python3
"""Exercise the actual source-clock probe with stubbed hardware and no target access."""

from pathlib import Path
import importlib.util
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-md-source-probe-20261210/module/pecm30-md-source-probe.c'


class ProbeTests(unittest.TestCase):
    def test_readonly_controller_default_and_wrong_boot_cannot_load_module(self):
        specification = importlib.util.spec_from_file_location('source_inspect_default', ROOT / 'scripts/pecm30-source-inspect-once.py')
        controller = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(controller)
        with patch('sys.argv', ['inspect']), patch.object(controller, 'run') as run, patch('builtins.print'):
            controller.main()
            run.assert_not_called()
        with patch('sys.argv', ['inspect', '--execute']), patch.object(controller, 'run') as run:
            with self.assertRaises(SystemExit):
                controller.main()
            run.assert_not_called()
        self.assertNotIn("'execute=1'", (ROOT / 'scripts/pecm30-source-inspect-once.py').read_text())

    def test_actual_init_exit_serial_and_failure_ownership(self):
        source = '\n'.join(line for line in SOURCE.read_text().splitlines() if not line.startswith('#include'))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out', prefix='source-probe-') as directory:
            directory = Path(directory)
            (directory / 'probe-actual.inc').write_text(source)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-md-source-probe.c'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_probe_only_reads_confirmed_SPM_and_uses_existing_owner_API(self):
        source = SOURCE.read_text()
        for forbidden in ('writel(', 'arm_smccc', 'regmap_write(', 'clk_disable', 'regulator_disable'):
            self.assertNotIn(forbidden, source)
        self.assertIn('if (!execute)\n\t\treturn 0;', source)
        self.assertIn('module_param(execute, bool, 0444)', source)
        self.assertEqual(source.count('pecm30_md_owner_source(generation, true'), 1)
        self.assertEqual(source.count('pecm30_md_owner_source(generation, false'), 1)


if __name__ == '__main__':
    unittest.main()
