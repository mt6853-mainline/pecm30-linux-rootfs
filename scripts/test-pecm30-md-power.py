#!/usr/bin/env python3
"""Host-only checks of the loader's actual MD bus-protection power-off path."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "out/pecm30-md-loader/module/pecm30-md-loader.c"


class PowerTests(unittest.TestCase):
    def test_actual_power_off_helpers(self):
        source = MODULE.read_text()
        constants = ("INFRA_MD_PROT_SET", "INFRA_MD_PROT_STA", "INFRA_MD_VDNR_SET",
                     "INFRA_MD_VDNR_STA", "INFRA_MD_PROT_MASK", "INFRA_MD_VDNR_MASK",
                     "SPM_MD1_PWR_CON", "SPM_MD_EXT_BUCK_ISO", "SPM_PWR_STATUS")
        definitions = []
        for name in constants:
            match = re.search(rf"^#define {name}\s+[^\n]+", source, re.M)
            self.assertIsNotNone(match, name)
            definitions.append(match.group())
        functions = source[source.index("static bool poll_mask("):
                           source.index("static bool md1_power_on(")]
        with tempfile.TemporaryDirectory(prefix="md-power-", dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-power.inc").write_text("\n".join(definitions) + "\n" + functions)
            binary = directory / "test-power"
            subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-md-power.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
