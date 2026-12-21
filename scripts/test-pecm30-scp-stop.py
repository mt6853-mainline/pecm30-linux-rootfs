#!/usr/bin/env python3
"""Test the real dual-core stop sequence and its fail-closed gates without hardware."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.c'
SPECIFICATION = importlib.util.spec_from_file_location('stop_extract', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
EXTRACT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACT)


class StopTests(unittest.TestCase):
    def test_actual_stop_and_all_cold_state_and_poll_failures(self):
        with tempfile.TemporaryDirectory(prefix='scp-stop-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            power = (ROOT / 'linux/drivers/pmdomain/mediatek/mt6853-md-power.h').read_text()
            (directory / 'md-power.inc').write_text(re.sub(r'^#include .*\n', '', power, flags=re.M))
            (directory / 'scp-stop.inc').write_text(EXTRACT.actual_function(MODULE.read_text(), 'stop_cores'))
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-scp-stop.c'),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_identity_precedes_mapping_and_no_rtc_wdt_smc_or_power_writes_exist(self):
        source = MODULE.read_text()
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'scp_stop_init')
        self.assertLess(initializer.index('target_serial(command_line)'), initializer.index('ioremap('))
        self.assertLess(initializer.index('regmap_init_mmio('), initializer.index('stop_cores('))
        for forbidden in ('arm_smccc', 'regmap_write(', '0x10007000', 'RTC_', 'force_disable', 'reset_control'):
            self.assertNotIn(forbidden, source)
        self.assertEqual(re.findall(r'writel\(([^;]+)\);', source), ['1, cores[index] + 4'])
        function = EXTRACT.actual_function(source, 'stop_cores')
        self.assertLess(function.index('mt6853_md_cold_state('), function.index('writel('))
        self.assertEqual(function.count('readl_poll_timeout('), 2)


if __name__ == '__main__':
    unittest.main()
