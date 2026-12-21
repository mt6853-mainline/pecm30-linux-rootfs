#!/usr/bin/env python3
"""Host-only checks for device selection and the Bluetooth live-test pass gate."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("consys_live", ROOT / "scripts/test-consys-live.py")
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
console = live.console_module


def gadget(serial, product, acm=True):
    interfaces = [SimpleNamespace(bInterfaceClass=10)] if acm else []
    return SimpleNamespace(serial_number=serial, product=product,
                           get_active_configuration=lambda: interfaces)


class LiveVerificationTests(unittest.TestCase):
    def test_exact_serial_beats_legacy_and_other_phone(self):
        target = gadget(console.TARGET_SERIAL, console.PRODUCT_NAME)
        legacy = gadget(console.LEGACY_SERIAL, console.PRODUCT_NAME)
        other = gadget("OTHER", "OnePlus")
        with patch("usb.core.find", return_value=[other, legacy, target]):
            self.assertIs(console.find_console_device(), target)

    def test_legacy_requires_product_and_unique_match(self):
        legacy = gadget(console.LEGACY_SERIAL, console.PRODUCT_NAME)
        with patch("usb.core.find", return_value=[legacy]):
            self.assertIs(console.find_console_device(), legacy)
        with patch("usb.core.find", return_value=[legacy, legacy]):
            with self.assertRaises(SystemExit):
                console.find_console_device()
        with patch("usb.core.find", return_value=[gadget(console.LEGACY_SERIAL, "OnePlus")]):
            self.assertIsNone(console.find_console_device())

    def test_probe_rejects_adb_only_without_claiming_interface(self):
        device = gadget(console.TARGET_SERIAL, console.PRODUCT_NAME, acm=False)
        with patch("usb.core.find", return_value=[device]), \
             patch("usb.util.claim_interface") as claim:
            self.assertFalse(live.has_usb_console())
            claim.assert_not_called()

    def test_adb_and_fastboot_require_target_serial_and_state(self):
        for program, state in (("adb", "device"), ("fastboot", "fastboot")):
            with self.subTest(program=program):
                with patch.object(live, "run", return_value=(0, f"OTHER\t{state}\n", "")):
                    self.assertIsNone(live.find_device(program))
                with patch.object(live, "run", return_value=(
                        0, f"{console.TARGET_SERIAL}\t{state}\n", "")):
                    self.assertEqual(live.find_device(program), console.TARGET_SERIAL)
        with patch.object(live, "run", return_value=(
                0, f"{console.TARGET_SERIAL}\tunauthorized\n", "")):
            self.assertIsNone(live.find_device("adb"))

    def test_timeout_is_not_success(self):
        client = live.ConsoleClient()
        client.console = Mock()
        client.console.run.return_value = (None, "echo __END__:$?\n")
        output = client.exec_cmd("hciconfig hci0 up", timeout=90)
        self.assertIsNone(client.last_exit_code)
        self.assertIn("completion marker missing", output)

    def successful_results(self):
        return {
            "HCI Up": (0, ""),
            "HCI Reopen": (0, "HCI_reopen=1\nHCI_reopen=2\nHCI_reopen=3\n"),
            "HCI State": (0, "hci0: Type: Primary\n\tUP RUNNING\n"),
            "HCI Device List": (0, "Devices:\n\thci0\t12:34:56:78:9A:BC\n"),
            "Kernel Log": (0, "RF calibration completed\n"
                           "CONNSYS Bluetooth function enabled successfully!\n"),
        }

    def test_complete_success(self):
        self.assertEqual(live.verify_bluetooth(self.successful_results()), [])

    def test_missing_or_failed_gate_rejects_success(self):
        for title in self.successful_results():
            for status in (None, 1):
                with self.subTest(title=title, status=status):
                    results = self.successful_results()
                    results[title] = (status, results[title][1])
                    self.assertTrue(live.verify_bluetooth(results))
            results = self.successful_results()
            del results[title]
            self.assertTrue(live.verify_bluetooth(results))

    def test_registered_controller_or_empty_list_is_not_success(self):
        for output in ("Devices:\n", "Devices:\n\thci0\t00:00:00:00:00:00\n"):
            results = self.successful_results()
            results["HCI Device List"] = (0, output)
            self.assertTrue(live.verify_bluetooth(results))
        results = self.successful_results()
        results["HCI State"] = (0, "hci0: Type: Primary\n\tDOWN\n")
        self.assertTrue(live.verify_bluetooth(results))

    def test_missing_calibration_or_function_ack_is_not_success(self):
        for log in ("RF calibration completed", "CONNSYS Bluetooth function enabled successfully!"):
            results = self.successful_results()
            results["Kernel Log"] = (0, log)
            self.assertTrue(live.verify_bluetooth(results))

    def test_transport_errors_reject_otherwise_successful_run(self):
        for error in ("Bluetooth: hci0: Frame reassembly failed (-84)",
                      "Bluetooth: hci0: command tx timeout",
                      "Bluetooth: hci0: Execution of wmt command timed out",
                      "skbuff: skb_over_panic", "kernel BUG at net/core/skbuff.c:214"):
            with self.subTest(error=error):
                results = self.successful_results()
                status, log = results["Kernel Log"]
                results["Kernel Log"] = (status, log + error)
                self.assertTrue(live.verify_bluetooth(results))


if __name__ == "__main__":
    unittest.main()
