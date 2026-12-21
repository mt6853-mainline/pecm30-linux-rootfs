#!/usr/bin/env python3
"""Exercise the actual bounded unowned-IMS receiver with captured wire frames, without hardware."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-md-loader/module/pecm30-md-loader.c'
SPECIFICATION = importlib.util.spec_from_file_location('actual_irq', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
IRQ = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(IRQ)


class IMSTests(unittest.TestCase):
    def test_actual_parser_preserves_unknown_or_invalid_packets_and_discards_only_unopened_ims(self):
        source = SOURCE.read_text()
        definitions = [re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)[0]
                       for name in ('IMS_QUEUE', 'RINGBUF_HDR_MAGIC', 'RINGBUF_TAIL_MAGIC')]
        actual = '\n'.join(definitions + [IRQ.actual_function(source, 'handle_unowned_ims_queue')])
        with tempfile.TemporaryDirectory(prefix='unowned-ims-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'actual-ims.inc').write_text(actual)
            executable = directory / 'test-ims'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-md-unowned-ims.c'),
                            '-o', str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_receiver_has_no_transmit_ims_enable_or_unknown_queue_bypass(self):
        source = SOURCE.read_text()
        receiver = IRQ.actual_function(source, 'handle_unowned_ims_queue')
        for forbidden in ('send_', 'AT+', 'q0_', 'memset', 'kmalloc', 'while ('):
            self.assertNotIn(forbidden, receiver)
        self.assertIn('case IMS_QUEUE:', IRQ.actual_function(source, 'ccif_irq_drain'))
        self.assertIn('IMS_QUEUE', IRQ.actual_function(source, 'ccif_irq_ready_channels'))
        self.assertIn('IMS_QUEUE', IRQ.actual_function(source, 'ccif_pm_rings_idle'))
        self.assertIn('svc_ring_used(at_smem, queue)', IRQ.actual_function(source, 'ccif_pm_rings_idle'))


if __name__ == '__main__':
    unittest.main()
