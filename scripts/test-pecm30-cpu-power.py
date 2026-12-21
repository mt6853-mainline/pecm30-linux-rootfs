#!/usr/bin/env python3
"""Host-only checks for read-only CPU power diagnostics and generic DVFS exclusion."""

import importlib.util
import mmap
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cpu_power", ROOT / "scripts/pecm30-cpu-power-read.py")
CPU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CPU)


class CpuPowerTests(unittest.TestCase):
    def test_mt6853_is_excluded_from_generic_cpufreq(self):
        source = (ROOT / "linux/drivers/cpufreq/cpufreq-dt-platdev.c").read_text()
        blocklist = source.split("static const struct of_device_id blocklist[]", 1)[1].split("};", 1)[0]
        self.assertIn('"mediatek,mt6853"', blocklist)
        allowlist = source.split("static const struct of_device_id allowlist[]", 1)[1].split("};", 1)[0]
        self.assertNotIn('"mediatek,mt6853"', allowlist)
        self.assertRegex(source, r"cpu0_node_has_opp_v2_prop\(\) && !of_machine_device_match\(blocklist\)")

    def test_unity_divider_matches_pll(self):
        clock = CPU.decode_clock((1 << 24) | 0x142762, (8 << 17) | (1 << 9))
        self.assertEqual(clock["pll_hz"], 1047999633)
        self.assertEqual(clock["effective_hz"], clock["pll_hz"])

    def test_all_vendor_fractional_dividers(self):
        ratios = {8: (1, 1), 9: (3, 4), 10: (2, 4), 11: (1, 4),
                  16: (1, 1), 17: (4, 5), 18: (3, 5), 19: (2, 5), 20: (1, 5),
                  24: (1, 1), 25: (5, 6), 26: (4, 6), 27: (3, 6), 28: (2, 6), 29: (1, 6)}
        for selector, ratio in ratios.items():
            with self.subTest(selector=selector):
                clock = CPU.decode_clock(1 << 20, (selector << 17) | (1 << 9))
                self.assertEqual(clock["effective_hz"], 1664000000 * ratio[0] // ratio[1])

    def test_unknown_divider_is_not_assumed_unity(self):
        for selector in set(range(32)) - CPU.DIVIDERS.keys():
            clock = CPU.decode_clock(1 << 20, (selector << 17) | (1 << 9))
            self.assertIsNone(clock["effective_hz"])

    def test_unverified_shared_pll_parent_is_not_guessed(self):
        for mux in (2, 3):
            clock = CPU.decode_clock(1 << 20, (8 << 17) | (mux << 9))
            self.assertIsNone(clock["effective_hz"])

    def test_crystal_parent_does_not_use_armpll(self):
        clock = CPU.decode_clock(1 << 20, 10 << 17)
        self.assertEqual(clock["effective_hz"], 13000000)

    def test_pll_postdiv_and_unrelated_bits(self):
        for postdiv in range(8):
            clock = CPU.decode_clock((postdiv << 24) | (1 << 20) | (1 << 31),
                                     (8 << 17) | (1 << 9) | (1 << 31))
            self.assertEqual(clock["pll_hz"], 1664000000 // (1 << postdiv))

    def test_mmio_is_read_only_and_limited_to_verified_addresses(self):
        mapping = MagicMock()
        mapping.__enter__.return_value = bytes(4096)
        with patch.object(CPU.os, "open", return_value=37) as opened, \
                patch.object(CPU.os, "close") as closed, \
                patch.object(CPU.mmap, "mmap", return_value=mapping) as mapped:
            self.assertEqual(len(CPU.read_registers()), 6)
        opened.assert_called_once_with("/dev/mem", os.O_RDONLY | os.O_SYNC)
        self.assertEqual([call.kwargs["offset"] for call in mapped.call_args_list],
                         [0x1000C000, 0x0C53A000])
        for call in mapped.call_args_list:
            self.assertEqual(call.kwargs["access"], mmap.ACCESS_READ)
        closed.assert_called_once_with(37)

    def test_descriptor_is_closed_on_mapping_failure(self):
        with patch.object(CPU.os, "open", return_value=37), \
                patch.object(CPU.os, "close") as closed, \
                patch.object(CPU.mmap, "mmap", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                CPU.read_registers()
        closed.assert_called_once_with(37)

    def test_exact_microvolts_are_read_only_for_cpu_rails(self):
        regulators = [Path(f"/regulator.{index}") for index in range(5)]
        with patch.object(CPU.Path, "glob", return_value=regulators), \
                patch.object(CPU.Path, "read_text", side_effect=[
                    "vcore", "vproc2", "706250", "vgpu11", "600000",
                    "vsram_proc1", "750000", "vsram_proc2", "806250"]):
            self.assertEqual(CPU.read_rails(), {
                "vproc2": 706250, "vgpu11": 600000,
                "vsram_proc1": 750000, "vsram_proc2": 806250})

    def test_missing_rail_fails_instead_of_reporting_partial_power_state(self):
        with patch.object(CPU.Path, "glob", return_value=[]):
            with self.assertRaisesRegex(ValueError, "missing CPU rails"):
                CPU.read_rails()

    def test_duplicate_rail_fails_instead_of_selecting_arbitrary_regulator(self):
        with patch.object(CPU.Path, "glob", return_value=[Path("/first"), Path("/second")]), \
                patch.object(CPU.Path, "read_text", side_effect=["vproc2", "706250", "vproc2"]):
            with self.assertRaisesRegex(ValueError, "duplicate CPU rail"):
                CPU.read_rails()

    def identity(self, compatible=b"oppo,pecm30\0mediatek,mt6853\0", serial=CPU.SERIAL,
                 expected_boot_id="known"):
        with patch.object(CPU.Path, "read_bytes", return_value=compatible), \
                patch.object(CPU.Path, "read_text", side_effect=[
                    f"rootwait androidboot.serialno={serial}", "known\n"]):
            return CPU.verify_identity(CPU.SERIAL, expected_boot_id)

    def test_matching_identity(self):
        self.assertEqual(self.identity(), "known")

    def test_wrong_board_refuses_mmio(self):
        with self.assertRaisesRegex(ValueError, "not an OPPO"):
            self.identity(compatible=b"mediatek,mt6853\0")

    def test_wrong_serial_refuses_mmio(self):
        with self.assertRaisesRegex(ValueError, "serial mismatch"):
            self.identity(serial="different")

    def test_new_boot_refuses_mmio(self):
        with self.assertRaisesRegex(ValueError, "boot ID changed"):
            self.identity(expected_boot_id="previous")

    def test_clock_registers_do_not_include_pll_power_or_bias(self):
        self.assertEqual(CPU.REGISTERS[0x1000C000], {
            "armpll_ll_con1": 0x20C, "armpll_l_con1": 0x21C, "ccipll_con1": 0x25C})
        self.assertEqual(CPU.REGISTERS[0x0C53A000], {
            "ckdiv1_ll": 0x2A0, "ckdiv1_l": 0x2A4, "ckdiv1_cci": 0x2E0})


if __name__ == "__main__":
    unittest.main()
