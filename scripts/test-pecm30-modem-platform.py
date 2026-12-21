#!/usr/bin/env python3
"""Host-only tests of the actual MT6853 MD sequencer and clock descriptors."""

from pathlib import Path
import importlib.util
import mmap
import re
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
PM = ROOT / "linux/drivers/pmdomain/mediatek"
CLOCK = ROOT / "linux/drivers/clk/mediatek"
OUTPUT = ROOT / "out/pecm30-modem-platform-20261204"
SPEC = importlib.util.spec_from_file_location(
    "platform_read", ROOT / "scripts/pecm30-modem-platform-read.py")
READER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(READER)


def declaration(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


class PlatformTests(unittest.TestCase):
    def test_actual_power_sequence(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="host-test-", dir=OUTPUT) as directory:
            directory = Path(directory)
            source = (PM / "mt6853-md-power.h").read_text()
            source = re.sub(r"^#include .*\n", "", source, flags=re.M)
            (directory / "md-power.inc").write_text(source)
            binary = directory / "test"
            subprocess.run([
                "cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                "-I", str(directory), str(ROOT / "scripts/tests/pecm30-modem-power.c"),
                "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_existing_clock_ids_unchanged(self):
        source = (ROOT / "linux/include/dt-bindings/clock/mt6853-clk.h").read_text()
        values = dict(re.findall(r"^#define (CLK_\w+)\s+(\d+)$", source, re.M))
        for name, expected in {
                "CLK_TOP_UNIVPLL_D2": 53, "CLK_TOP_APLL12_DIV9": 52,
                "CLK_TOP_MFG_REF_SEL": 0, "CLK_TOP_SPI_SEL": 7,
                "CLK_INFRA_SPI0": 0, "CLK_INFRA_CCIF4_AP": 9,
                "CLK_INFRA_AUDIO": 11, "CLK_INFRA_AUDIO_26M_B": 12}.items():
            self.assertEqual(int(values[name]), expected)
        for prefix in ("CLK_TOP_", "CLK_INFRA_"):
            ids = [int(value) for name, value in values.items()
                   if name.startswith(prefix) and name != prefix + "NR_CLK"]
            self.assertEqual(sorted(ids), list(range(int(values[prefix + "NR_CLK"]))))

    def test_modem_gate_registers_and_parents(self):
        source = (CLOCK / "clk-mt6853-infracfg.c").read_text()
        self.assertIn('GATE_MTK(_id, _name, "axi_ck", _regs, _shift,', source)
        expected = {
            "CCIF_AP": ("spi0", 23), "CCIF_MD": ("spi0", 26),
            "CCIF1_AP": ("spi0", 12), "CCIF1_MD": ("spi0", 13),
            "CCIF2_AP": ("spi6", 16), "CCIF2_MD": ("spi6", 17),
            "CCIF4_MD": ("spi6", 29), "CCIF5_MD": ("spi6", 10),
            "CLDMA_BCLK": ("spi1", 3),
        }
        gates = re.findall(r'GATE_MD\(CLK_INFRA_(\w+), "[^"]+", '
                           r'&mt6853_infra_(\w+)_regs, (\d+)\)', source)
        self.assertEqual({name: (group, int(bit)) for name, group, bit in gates}, expected)
        for name, offsets in {"spi0": (0x88, 0x8c, 0x94),
                              "spi1": (0xa4, 0xa8, 0xac),
                              "spi6": (0xc0, 0xc4, 0xc8)}.items():
            block = declaration(source, f"mt6853_infra_{name}_regs =")
            self.assertEqual([int(value, 16) for value in re.findall(r'= (0x[0-9a-f]+)', block)],
                             list(offsets))
        self.assertRegex(source, r'GATE_MTK\(CLK_INFRA_DPMAIF_MAIN, "infra_dpmaif_main", '
                         r'"dpmaif_main_ck",\s*&mt6853_infra_spi6_regs, 26,')
        self.assertIn('GATE_CONN(CLK_INFRA_CCIF4_AP, "infra_ccif4_ap",', source)

    def test_top_mux_parent_order_and_no_rate_propagation(self):
        source = (CLOCK / "clk-mt6853-gpu.c").read_text()
        for name, expected in {
                "axi_parents": ["clk26m", "mainpll_d4_d4", "mainpll_d7_d2", "mainpll_d4_d2",
                                "mainpll_d5_d2", "mainpll_d6_d2", "osc_d4"],
                "dpmaif_main_parents": ["clk26m", "univpll_d4_d4", "mainpll_d6",
                                        "mainpll_d4_d2", "univpll_d4_d2"]}.items():
            self.assertEqual(re.findall(r'"([^"]+)"', declaration(source, name + "[] =")),
                             expected)
        self.assertRegex(source, r'GATE_CLR_SET_UPD_FLAGS\(CLK_TOP_AXI_SEL, "axi_sel", '
                         r'axi_parents,\s*0x10, 0x14, 0x18, 0, 3, 0, 0x4, 0,\s*'
                         r'CLK_SET_RATE_NO_REPARENT, mtk_mux_clr_set_upd_ops\)')
        self.assertRegex(source, r'MUX_GATE_CLR_SET_UPD_FLAGS\(CLK_TOP_DPMAIF_MAIN_SEL, '
                         r'"dpmaif_main_sel",\s*dpmaif_main_parents, 0xe0, 0xe4, 0xe8,\s*'
                         r'24, 3, 31, 0x8, 24, CLK_SET_RATE_NO_REPARENT\)')
        for name, parent, divisor in (
                ("mainpll_d7_d2", "mainpll", 14), ("mainpll_d6", "mainpll", 6),
                ("mainpll_d6_d2", "mainpll", 12), ("univpll_d4_d4", "univpll", 16),
                ("univpll_d4_d2", "univpll", 8), ("osc_d4", "ulposc", 4),
                ("axi_ck", "axi_sel", 1), ("dpmaif_main_ck", "dpmaif_main_sel", 1)):
            self.assertRegex(source, rf'FACTOR_FLAGS\(\w+, "{name}", "{parent}", 1, {divisor}, 0\)')

    def test_domain_remains_unregistered(self):
        source = (PM / "mt6853-pm-domains.h").read_text()
        domain = declaration(source, "[MT6853_POWER_DOMAIN_MD] =")
        self.assertIn("MTK_SCPD_KEEP_DEFAULT_OFF | MTK_SCPD_MT6853_MD_PWRSEQ", domain)
        self.assertIn(".pwr_sta2nd_offs = 0x16c", domain)
        for name in ("mt6853.dtsi", "mt6853-pecm30.dts"):
            dt = (ROOT / "linux/arch/arm64/boot/dts/mediatek" / name).read_text()
            self.assertNotRegex(dt, r'power-domain@MT6853_POWER_DOMAIN_MD\b')
            self.assertNotRegex(dt, r'power-domains\s*=\s*<[^;]*\bMT6853_POWER_DOMAIN_MD\b')
        driver = (PM / "mtk-pm-domains.c").read_text()
        self.assertIn("(pd->supply || pd->num_clks || pd->num_subsys_clks)", driver)
        for name in ("scpsys_power_on", "scpsys_power_off_internal"):
            body = declaration(driver, "static int " + name + "(")
            self.assertLess(body.index("scpsys_mt6853_md_power"), body.index("scpsys_regulator_"))


class ReaderTests(unittest.TestCase):
    def setUp(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix="reader-test-", dir=OUTPUT)
        self.addCleanup(self.directory.cleanup)
        self.tree = Path(self.directory.name)
        for relative in ("", "soc"):
            node = self.tree / relative
            node.mkdir(exist_ok=True)
            (node / "#address-cells").write_bytes(struct.pack(">I", 2))
            (node / "#size-cells").write_bytes(struct.pack(">I", 2))
        (self.tree / "soc/ranges").write_bytes(b"")
        for relative, compatible, base, _ in READER.REGIONS:
            node = self.tree / relative
            node.mkdir()
            (node / "compatible").write_bytes(compatible.encode() + b"\0")
            (node / "reg").write_bytes(struct.pack(">QQ", base, 0x1000))
        self.iomem = "40000000-4bffffff : System RAM\n"

    def test_exact_ap_pages_only(self):
        READER.validate_regions(self.tree, self.iomem)
        self.assertEqual([region[2] for region in READER.REGIONS],
                         [0x10000000, 0x10001000, 0x10006000])
        self.assertEqual(sum(len(region[3]) for region in READER.REGIONS), 15)

    def test_decode_lk_inherited_state(self):
        result = READER.decode({"power_status": 0xf83d0b43, "md_power_control": 0xd,
                                "md_buck_iso": 0, "md_protection": 0xe768100e,
                                "md_vdnr": 0xf0000000, "axi_mux": 0x3000202,
                                "dpmaif_mux": 0x3070101, "md_srcclkena": 0x1000000})
        self.assertTrue(result["md_primary_power_ack"])
        self.assertTrue(result["md_power_on"])
        self.assertTrue(result["md_reset_deasserted"])
        self.assertFalse(result["md_buck_isolated"])
        self.assertFalse(result["md_bus_protected"])
        self.assertFalse(result["md_vdnr_protected"])
        self.assertEqual(result["axi_parent_index"], 2)
        self.assertEqual(result["dpmaif_parent_index"], 3)
        self.assertFalse(result["dpmaif_top_gate_disabled"])

    def test_bad_layout_refused(self):
        for content in (b"", struct.pack(">I", 1)):
            (self.tree / "soc/#address-cells").write_bytes(content)
            with self.assertRaises(ValueError):
                READER.validate_regions(self.tree, self.iomem)
        (self.tree / "soc/#address-cells").write_bytes(struct.pack(">I", 2))
        (self.tree / "soc/ranges").write_bytes(b"\0" * 24)
        with self.assertRaisesRegex(ValueError, "translated"):
            READER.validate_regions(self.tree, self.iomem)

    def test_wrong_register_address_and_disabled_owner_refused(self):
        node = self.tree / READER.REGIONS[0][0]
        for prop, content in (("reg", struct.pack(">QQ", 0x10209000, 0x1000)),
                              ("compatible", b"mediatek,other\0"),
                              ("status", b"disabled\0")):
            original = (node / prop).read_bytes() if (node / prop).exists() else None
            (node / prop).write_bytes(content)
            with self.assertRaises(ValueError):
                READER.validate_regions(self.tree, self.iomem)
            if original is None:
                (node / prop).unlink()
            else:
                (node / prop).write_bytes(original)

    def test_ram_or_redacted_iomem_refused(self):
        for iomem in ("", "00000000-00000000 : System RAM\n",
                      "10000000-10006fff : System RAM\n"):
            with self.subTest(iomem=iomem), self.assertRaises(ValueError):
                READER.validate_regions(self.tree, iomem)

    def test_readonly_mapping_and_cleanup(self):
        with patch.object(READER.BOOT, "verify_identity") as identity, \
                patch.object(READER, "validate_regions"), \
                patch.object(READER.os, "open", return_value=91) as opener, \
                patch.object(READER.os, "close") as closer, \
                patch.object(READER.mmap, "mmap") as mapping:
            region = MagicMock()
            region.__enter__.return_value = bytes(4096)
            mapping.return_value = region
            values = READER.read_registers("expected")
            self.assertEqual(len(values), 15)
            identity.assert_any_call("expected")
            self.assertEqual(identity.call_count, 2)
            opener.assert_called_once_with("/dev/mem", READER.os.O_RDONLY | READER.os.O_SYNC)
            self.assertEqual([call.kwargs for call in mapping.call_args_list], [
                {"offset": region[2], "access": mmap.ACCESS_READ} for region in READER.REGIONS])
            closer.assert_called_once_with(91)
        with patch.object(READER.BOOT, "verify_identity"), \
                patch.object(READER, "validate_regions"), \
                patch.object(READER.os, "open", return_value=91), \
                patch.object(READER.os, "close") as closer, \
                patch.object(READER.mmap, "mmap", side_effect=OSError):
            with self.assertRaises(OSError):
                READER.read_registers("expected")
            closer.assert_called_once_with(91)

    def test_identity_failure_cannot_open_memory(self):
        with patch.object(READER.BOOT, "verify_identity", side_effect=ValueError), \
                patch.object(READER.os, "open") as opener:
            with self.assertRaises(ValueError):
                READER.read_registers("wrong-boot")
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
