#!/usr/bin/env python3
"""Host-only resource ownership tests; never contact or start a modem."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PM = ROOT / "linux/drivers/pmdomain/mediatek"
OUTPUT = ROOT / "out/pecm30-modem-owner-20261204"


class ResourceTests(unittest.TestCase):
    def test_actual_helpers(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="host-test-", dir=OUTPUT) as directory:
            directory = Path(directory)
            for name in ("power", "resources"):
                source = (PM / f"mt6853-md-{name}.h").read_text()
                source = re.sub(r"^#include .*\n", "", source, flags=re.M)
                (directory / f"md-{name}.inc").write_text(source)
            binary = directory / "test"
            subprocess.run([
                "cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                "-I", str(directory), str(ROOT / "scripts/tests/pecm30-modem-resources.c"),
                "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_no_voltage_or_secure_firmware_writes(self):
        source = (PM / "mt6853-md-resources.h").read_text()
        for forbidden in ("regulator_set_voltage", "regulator_force_disable", "arm_smccc",
                          "clk_disable", "devm_add_action", "module_init", "__init"):
            self.assertNotIn(forbidden, source)
        self.assertNotIn("devm_", source)
        self.assertIn("regulator_get_optional", source)
        for name in ("vsram-md-supply", "vmodem-supply", "vrfdig-supply"):
            self.assertIn(f'"{name}"', source)

    def test_no_automatic_activation(self):
        for name in ("Makefile", "mtk-pm-domains.c"):
            self.assertNotIn("mt6853-md-resources", (PM / name).read_text())
        for name in ("mt6853.dtsi", "mt6853-pecm30.dts"):
            source = (ROOT / "linux/arch/arm64/boot/dts/mediatek" / name).read_text()
            self.assertNotRegex(source, r'power-domains\s*=\s*<[^;]*\bMT6853_POWER_DOMAIN_MD\b')


if __name__ == "__main__":
    unittest.main()
