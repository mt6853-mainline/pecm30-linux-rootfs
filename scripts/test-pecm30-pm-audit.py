#!/usr/bin/env python3
"""Host regressions for read-only clock and wake-policy inventory."""

import importlib.util
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pm_audit", ROOT / "scripts/pecm30-pm-audit.py")
PM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PM)


class PmAuditTests(unittest.TestCase):
    def test_clock_votes_and_hardware_state_are_distinct(self):
        clocks = PM.parse_clocks("   pll 0 0 0 1000000 0 0 50000 Y deviceless no_connection_id\n"
                                 "      gate 1 2 0 500000 0 0 50000 N consumer engine\n"
                                 "                                                  other bus\n")
        self.assertEqual(len(clocks), 2)
        self.assertEqual(clocks[0]["consumers"], [])
        self.assertTrue(clocks[0]["hardware_enabled"])
        self.assertFalse(clocks[1]["hardware_enabled"])
        self.assertEqual(clocks[1]["parent"], "pll")
        self.assertEqual(clocks[1]["consumers"], [["consumer", "engine"], ["other", "bus"]])

    def test_sibling_does_not_inherit_previous_leaf(self):
        clocks = PM.parse_clocks(" a 0 0 0 1 0 0 50000 Y\n"
                                 "    b 0 0 0 1 0 0 50000 Y\n"
                                 " c 0 0 0 1 0 0 50000 Y\n")
        self.assertEqual([clock["parent"] for clock in clocks], [None, "a", None])

    def test_unknown_hardware_state_not_claimed_enabled(self):
        for state in ("?", "-"):
            self.assertIsNone(PM.parse_clocks(f" clock 0 0 0 1 0 0 50000 {state}")[0]["hardware_enabled"])

    def test_unsupported_clock_format_is_not_empty_success(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            PM.parse_clocks("clock 0 0 0 1\n")

    def test_dt_clock_cells_require_alignment(self):
        with self.assertRaises(ValueError):
            PM.cells(b"\x01")
        self.assertEqual(PM.cells(struct.pack(">2I", 1, 257)), [1, 257])

    def tree(self):
        work = ROOT / "out/pecm30-pm-audit-validation"
        work.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def provider(self, tree, name, handle, count, output):
        node = tree / name
        node.mkdir()
        (node / "phandle").write_bytes(struct.pack(">I", handle))
        (node / "#clock-cells").write_bytes(struct.pack(">I", count))
        (node / "clock-output-names").write_bytes(output.encode() + b"\0")
        return node

    def consumer(self, tree, tokens):
        node = tree / "consumer"
        node.mkdir()
        (node / "clocks").write_bytes(struct.pack(f">{len(tokens)}I", *tokens))
        (node / "clock-names").write_bytes(b"main\0dma\0")
        return node

    def test_clock_specifiers_follow_each_provider_cell_count(self):
        tree = self.tree()
        self.provider(tree, "crystal", 1, 0, "clk26m")
        self.provider(tree, "gates", 2, 1, "gates")
        node = self.consumer(tree, [2, 99, 1])
        (node / "status").write_bytes(b"disabled\0")
        self.assertEqual(PM.direct_crystal_consumers(tree), [
            {"node": "consumer", "clock": "dma", "status": "disabled"}])

    def test_incomplete_clock_specifier_refused(self):
        tree = self.tree()
        self.provider(tree, "gates", 2, 1, "gates")
        self.consumer(tree, [2])
        with self.assertRaisesRegex(ValueError, "invalid clock"):
            PM.direct_crystal_consumers(tree)

    def test_unknown_phandle_refused(self):
        tree = self.tree()
        self.consumer(tree, [99])
        with self.assertRaisesRegex(ValueError, "unresolved"):
            PM.direct_crystal_consumers(tree)

    def test_duplicate_phandle_refused(self):
        tree = self.tree()
        self.provider(tree, "first", 1, 0, "clk26m")
        self.provider(tree, "second", 1, 0, "clk26m")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            PM.direct_crystal_consumers(tree)

    def test_masked_exit_one_is_valid_policy(self):
        with patch.object(PM.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, "masked\n", "")) as run:
            self.assertEqual(set(PM.sleep_masks().values()), {"masked"})
        self.assertEqual(len(run.call_args_list), len(PM.SLEEP_TARGETS))
        for call in run.call_args_list:
            self.assertEqual(call.args[0][:2], ["systemctl", "is-enabled"])

    def test_missing_system_bus_is_not_masked(self):
        with patch.object(PM.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, "", "Failed to connect to bus")):
            with self.assertRaises(ValueError):
                PM.sleep_masks()

    def test_identity_is_checked_before_and_after_readout(self):
        with patch.object(PM.CPU, "verify_identity", return_value="known") as identity, \
                patch.object(PM, "collect", return_value={}), \
                patch("sys.argv", ["pm-audit", "--expect-boot-id", "known"]), \
                patch("builtins.print"):
            PM.main()
        self.assertEqual(identity.call_args_list[0].args, (PM.CPU.SERIAL, "known"))
        self.assertEqual(identity.call_args_list[1].args, (PM.CPU.SERIAL, "known"))

    def test_wrong_identity_never_collects(self):
        with patch.object(PM.CPU, "verify_identity", side_effect=ValueError("wrong serial")), \
                patch.object(PM, "collect") as collect, patch("sys.argv", ["pm-audit"]), \
                patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                PM.main()
        collect.assert_not_called()

    def test_inventory_does_not_authorize_live_changes(self):
        source = (ROOT / "scripts/pecm30-pm-audit.py").read_text()
        for key in ("physical_power_key_wake_verified", "automatic_sleep_authorized",
                    "clock_cleanup_authorized"):
            self.assertIn(f'"{key}": False', source)
        self.assertNotIn("write_text(", source)
        self.assertNotIn("/dev/mem", source)

    def test_mcu_alternate_parent_has_a_real_factor_without_changing_existing_ids(self):
        source = (ROOT / "linux/drivers/clk/mediatek/clk-mt6853-gpu.c").read_text()
        self.assertIn('FACTOR_FLAGS(CLK_TOP_UNIVPLL_D2, "univpll_d2", "univpll", 1, 2, 0)', source)
        binding = (ROOT / "linux/include/dt-bindings/clock/mt6853-clk.h").read_text()
        self.assertRegex(binding, r"CLK_TOP_APLL12_DIV9\s+52")
        self.assertRegex(binding, r"CLK_TOP_UNIVPLL_D2\s+53")


if __name__ == "__main__":
    unittest.main()
