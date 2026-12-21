#!/usr/bin/env python3
"""Host-only checks of the exact MD-off-gated SCP/RTC handoff implementation."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "out/pecm30-fastboot-handoff-20261209/module/pecm30-fastboot-handoff.c"


class HandoffTests(unittest.TestCase):
    def test_actual_helpers(self):
        source = SOURCE.read_text()
        functions = source[source.index("static bool target_serial("):
                           source.index("static int __init handoff_init(")]
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-handoff.inc").write_text(functions)
            binary = directory / "test"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-fastboot-handoff.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_no_reset_or_partition_or_arbitrary_address_interface(self):
        source = SOURCE.read_text()
        for forbidden in ("0x10007000", "0x1209", "filp_open", "kernel_write", "arm_smccc", "memset_io"):
            self.assertNotIn(forbidden, source)
        self.assertIn("rtc->addr_base != 0x588", source)
        self.assertIn("module_param(prepare, bool, 0444)", source)


if __name__ == "__main__":
    unittest.main()
