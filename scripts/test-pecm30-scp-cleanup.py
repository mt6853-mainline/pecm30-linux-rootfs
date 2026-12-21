#!/usr/bin/env python3
"""Run the actual SCP mapping block and teardown with every allocation failure, without MMIO."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-scp-cleanup-20261210/module/scp-pwr2.c'
SPECIFICATION = importlib.util.spec_from_file_location('cleanup_extract', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
EXTRACT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACT)


class CleanupTests(unittest.TestCase):
    def test_actual_mapping_block_failure_cleanup_and_repeated_teardown(self):
        source = SOURCE.read_text()
        names = ('SCP_SRAM_BASE', 'SCP_SRAM_SIZE', 'SCP_CFG_BASE', 'SCP_CLK_BASE', 'SCP_CORE0_BASE',
                 'SCP_CORE1_BASE', 'SCP_MBOX0_BASE', 'INFRA_AO_BASE', 'SPM_BASE', 'TOPCKGEN_BASE',
                 'SYSON_BASE', 'SCP_SEC_BASE', 'SCP_BTRK_BASE')
        definitions = [re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)[0] for name in names]
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'scp_pwr_init')
        block = initializer[initializer.index('sram = ioremap('):initializer.index('pr_info("scp-pwr: start stage=')]
        functions = ['static int actual_map_regions(void)\n{\n' + block + 'return 0;\n}']
        functions += [EXTRACT.actual_function(source, name) for name in ('scp_pwr_unmap', 'scp_pwr_exit')]
        with tempfile.TemporaryDirectory(prefix='scp-cleanup-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'actual-cleanup.inc').write_text('\n'.join(definitions + functions) + '\n')
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-scp-cleanup.c'),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_cleanup_cannot_move_board_or_ownership_gates_after_mapping(self):
        source = SOURCE.read_text()
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'scp_pwr_init')
        self.assertLess(initializer.index('use_sensor_template && !ap_owns_imu'), initializer.index('sram = ioremap('))
        self.assertLess(initializer.index('scp_sensor_policy_preflight()'), initializer.index('sram = ioremap('))
        cleanup = EXTRACT.actual_function(source, 'scp_pwr_unmap')
        for forbidden in ('writel(', 'readl(', 'arm_smccc', 'scp_assert_reset', 'kthread_', 'free_irq'):
            self.assertNotIn(forbidden, cleanup)


if __name__ == '__main__':
    unittest.main()
