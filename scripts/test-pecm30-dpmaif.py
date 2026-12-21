#!/usr/bin/env python3
"""Exercise MT6297 register transactions, ownership and the ICMP-only gate offline."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "out/pecm30-dpmaif/module"
OUTPUT = ROOT / "out/pecm30-dpmaif/tests"


def function_source(source, name):
    match = re.search(rf"^static [^;{{}}]*\b{re.escape(name)}\([^;{{}}]*\)\n\{{", source, re.M)
    if not match:
        raise ValueError(f"missing driver function: {name}")
    return source[match.start():source.index("\n}", match.end()) + 2]


class DpmaifTests(unittest.TestCase):
    def test_register_provenance(self):
        source = ROOT / "reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/hif/dpmaif_reg.h"
        text = re.sub(r'^#include .*\n', "", source.read_text(), flags=re.M)
        preprocessed = subprocess.check_output([
            "cc", "-E", "-dM", "-DMT6297", "-DHW_FRG_FEATURE_ENABLE",
            "-DHW_CHECK_SUM_ENABLE", "-D_HW_REORDER_SW_WORKAROUND_", "-x", "c", "-"],
            input=text, text=True)
        pattern = r'^#define (?:BASE_NADDR_|NRL2_DPMAIF_|DPMAIF_|AP_UL_|AP_DL_|UL_INT_|INFRA_RST|INFRA_PROT_DPMAIF|DP_DOMAIN_ID|DP_BANK[01]_ID)'
        expected = {line for line in preprocessed.splitlines() if re.match(pattern, line)}
        actual = {line for line in (MODULE / "pecm30-dpmaif-regs.h").read_text().splitlines()
                  if re.match(pattern, line)}
        self.assertEqual(actual, expected)

    def run_checks(self, compiler, flags, runner=()):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="driver-", dir=OUTPUT) as directory:
            directory = Path(directory)
            for name, source in (("format", MODULE.parent / "pecm30-dpmaif-format.h"),
                                 ("hw", MODULE / "pecm30-dpmaif-hw.h"),
                                 ("guard", MODULE / "pecm30-dpmaif-guard.h")):
                text = re.sub(r'^#include [<"].*[>"]\n', "", source.read_text(), flags=re.M)
                (directory / f"{name}.inc").write_text(text)
            source = (MODULE / "pecm30-dpmaif.c").read_text()
            (directory / "driver.inc").write_text("\n".join(
                function_source(source, name) for name in ("dpmaif_remap_queue", "dpmaif_stop_locked", "dpmaif_refill_bat",
                    "dpmaif_receive_payload", "dpmaif_receive", "dpmaif_transmit")))
            binary = directory / "test-driver"
            subprocess.run([compiler, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                            *flags, "-I", str(directory), "-I", str(MODULE),
                            str(ROOT / "scripts/tests/pecm30-dpmaif.c"), "-o", str(binary)], check=True)
            subprocess.run([*runner, str(binary)], check=True)

    def test_native_driver(self):
        self.run_checks("cc", ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"])

    @unittest.skipUnless(shutil.which("aarch64-linux-gnu-gcc") and shutil.which("qemu-aarch64-static"),
                         "AArch64 compiler and QEMU required")
    def test_aarch64_driver(self):
        self.run_checks("aarch64-linux-gnu-gcc", ["-static"], ["qemu-aarch64-static"])

    def test_runtime_safety(self):
        source = (MODULE / "pecm30-dpmaif.c").read_text()
        startup = function_source(source, "dpmaif_probe_device")
        self.assertNotIn("dpmaif_hw_start", startup)
        self.assertIn("IRQF_NO_AUTOEN", startup)
        self.assertIn("netif_carrier_off", startup)
        self.assertIn("dma_set_mask_and_coherent(&platform->dev, DMA_BIT_MASK(40))", startup)
        self.assertIn("try_module_get(device->parent_owner)", source)
        self.assertIn(".suppress_bind_attrs = true", source)
        setter = function_source(source, "dpmaif_set_run")
        self.assertIn("device->started", setter)
        self.assertLess(setter.index("__module_get"), setter.index("result = dpmaif_hw_start("))
        self.assertLess(setter.index("if (!dpmaif_hw_start_ready"), setter.index("__module_get"))
        hardware = (MODULE / "pecm30-dpmaif-hw.h").read_text()
        self.assertNotIn("dpmaif_hw_reset", function_source(hardware, "dpmaif_hw_start"))
        self.assertIn("hardware_touched", function_source(source, "dpmaif_suspend"))
        binding = function_source(source, "dpmaif_set_probe_source")
        for guard in ("mutex_lock(&control_lock)", "mutex_lock(&device->lock)",
                      "spin_lock_bh(&device->guard_lock)", "dpmaif_probe_bind_source", "faulted"):
            self.assertIn(guard, binding)
        self.assertIn("module_param_cb(probe_source, &dpmaif_probe_source_ops, NULL, 0600)", source)
        self.assertNotIn("dpmaif_probe_arm", binding)
        self.assertNotIn("dpmaif_hw_start", binding)
        service = function_source(source, "dpmaif_service")
        self.assertIn("dpmaif_hw_irq_fault(uplink, downlink)", service)
        self.assertNotIn("uplink & AP_UL_L2INTR_ERR_En_Msk", service)
        resetter = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        self.assertLess(resetter.index("/sys/module/pecm30_dpmaif"), resetter.index("rmmod pecm30_md_loader"))
        self.assertIn('ENV{NM_UNMANAGED}="1"', (ROOT / "scripts/79-pecm30-dpmaif.rules").read_text())
        runtime = (ROOT / "scripts/pecm30-dpmaif-runtime-test").read_text()
        self.assertLess(runtime.index('ip -n "$namespace" link set ccmni0 up'),
                        runtime.index('ip -n "$namespace" route add'))


if __name__ == "__main__":
    unittest.main()
