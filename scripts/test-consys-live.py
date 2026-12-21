#!/usr/bin/env python3
"""Boot the PECM30 image ephemerally and verify Bluetooth through its ACM gadget."""

import argparse
import hashlib
import importlib.util
from pathlib import Path
import re
import subprocess
import time

import usb.core


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BOOT_IMG = PROJECT_ROOT / "artifacts/boot-mainline.img"
LOG_OUT = PROJECT_ROOT / "artifacts/test-consys-live.log"
console_spec = importlib.util.spec_from_file_location(
    "pecm30_console", PROJECT_ROOT / "scripts/pecm30-console.py")
console_module = importlib.util.module_from_spec(console_spec)
console_spec.loader.exec_module(console_module)
TARGET_SERIAL = console_module.TARGET_SERIAL


def run(command, timeout=30):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout, result.stderr
    except (OSError, subprocess.TimeoutExpired) as error:
        return -1, "", str(error)


def find_device(program):
    status, output, _ = run([program, "devices"])
    if status:
        return None
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == TARGET_SERIAL:
            if fields[1] == ("device" if program == "adb" else "fastboot"):
                return TARGET_SERIAL
    return None


def has_usb_console(serial=TARGET_SERIAL):
    try:
        return console_module.find_console_device(serial) is not None
    except usb.core.USBError:
        return False


class ConsoleClient:
    def __init__(self, serial=TARGET_SERIAL):
        self.serial = serial
        self.console = None
        self.last_exit_code = None

    def connect(self, timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if has_usb_console(self.serial):
                    self.console = console_module.Console(serial=self.serial)
                    return True
            except usb.core.USBError:
                pass
            time.sleep(0.5)
        return False

    def exec_cmd(self, command, timeout=20):
        if self.console is None:
            raise RuntimeError("console is not connected")
        self.last_exit_code, output = self.console.run(command, timeout)
        if self.last_exit_code is None:
            return output + "\nERROR: command completion marker missing (timeout/disconnect)"
        return output

    def close(self):
        if self.console is not None:
            self.console.close()
            self.console = None

    def reboot(self):
        if self.console is not None:
            self.console.write("echo 1 > /proc/sys/kernel/sysrq; echo b > /proc/sysrq-trigger\n")


def wait_for_fastboot(timeout, console_serial):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if find_device("fastboot"):
            return TARGET_SERIAL
        if find_device("adb"):
            status, _, error = run(["adb", "-s", TARGET_SERIAL, "reboot", "bootloader"])
            if status:
                print(f"ADB reboot failed: {error}", flush=True)
        elif has_usb_console(console_serial):
            client = ConsoleClient(console_serial)
            if client.connect(timeout=2):
                try:
                    client.reboot()
                finally:
                    client.close()
        time.sleep(2)
    return None


def verify_bluetooth(results):
    failures = []
    for title in ("HCI Up", "HCI Reopen", "HCI State", "HCI Device List", "Kernel Log"):
        if title not in results or results[title][0] != 0:
            failures.append(f"{title} did not complete successfully")
    devices = results.get("HCI Device List", (None, ""))[1]
    match = re.search(r"^\s*hci0\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\s*$",
                      devices, re.M)
    if match is None or match.group(1) == "00:00:00:00:00:00":
        failures.append("hcitool dev did not list hci0 with a valid address")
    state = results.get("HCI State", (None, ""))[1]
    if re.search(r"^\s*UP RUNNING(?:\s|$)", state, re.M) is None:
        failures.append("hci0 is not UP RUNNING")
    log = results.get("Kernel Log", (None, ""))[1]
    for message in ("RF calibration completed",
                    "CONNSYS Bluetooth function enabled successfully!"):
        if message not in log:
            failures.append(f"kernel did not confirm: {message}")
    if re.search(r"Bluetooth: hci0: (?:Frame reassembly failed|.*(?:timed out|tx timeout))"
                 r"|skb_over_panic|kernel BUG", log):
        failures.append("kernel reported a Bluetooth transport error or crash")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--direct", action="store_true", help="test the kernel already running")
    modes.add_argument("--force-reboot", action="store_true", help="boot a fresh test image")
    parser.add_argument("--keep-running", action="store_true", help="leave the verified handset running")
    parser.add_argument("--console-serial", default=TARGET_SERIAL)
    parser.add_argument("--wait-timeout", type=float, default=180)
    args = parser.parse_args()
    if not BOOT_IMG.is_file():
        parser.error(f"missing image: {BOOT_IMG}")

    direct = args.direct or (not args.force_reboot and has_usb_console(args.console_serial))
    image_hash = hashlib.sha256(BOOT_IMG.read_bytes()).hexdigest()
    if not direct:
        print(f"Waiting for {TARGET_SERIAL} to enter fastboot...", flush=True)
        if not wait_for_fastboot(args.wait_timeout, args.console_serial):
            print("ERROR: target handset did not enter fastboot")
            return 1
        status, output, error = run(
            ["fastboot", "-s", TARGET_SERIAL, "boot", str(BOOT_IMG)], timeout=60)
        print(output, end="")
        print(error, end="")
        if status:
            print(f"ERROR: fastboot boot failed: {error}")
            return 1

    client = ConsoleClient(args.console_serial)
    if not client.connect():
        print("ERROR: target mainline ACM gadget did not appear")
        return 1

    session = [f"Timestamp: {time.ctime()}", f"Target serial: {TARGET_SERIAL}",
               f"Boot mode: {'existing kernel (image not verified)' if direct else 'fastboot boot'}",
               f"Local image SHA256: {image_hash}"]
    results = {}
    identity_verified = False
    try:
        identity = client.exec_cmd(
            "tr '\\000' '\\n' < /sys/firmware/devicetree/base/compatible", timeout=10)
        session.append(f"Device identity:\n{identity}")
        identity_verified = client.last_exit_code == 0 and "oppo,pecm30" in identity.splitlines()
        if not identity_verified:
            print("ERROR: console device tree did not identify oppo,pecm30")
            return 1

        commands = [
            ("Kernel Identity", "uname -a; cat /proc/cmdline", 10),
            ("Initramfs Log", "cat /run/pecm30-init.log", 10),
            ("HCI Up", "hciconfig hci0 up", 90),
            ("HCI Reopen", "(for cycle in 1 2 3; do echo HCI_reopen=$cycle; "
             "hciconfig hci0 down && hciconfig hci0 up || exit $?; done)", 90),
            ("HCI State", "hciconfig hci0", 10),
            ("HCI Device List", "hcitool dev", 10),
            ("Kernel Log", "dmesg", 15),
        ]
        for title, command, timeout in commands:
            print(f"[{title}] {command}", flush=True)
            output = client.exec_cmd(command, timeout)
            status = client.last_exit_code
            print(output, flush=True)
            results[title] = (status, output)
            session.append(f"[{title}] {command}\nExit: {status}\n{output}")
            if status is None:
                break

        failures = verify_bluetooth(results)
        if failures:
            session.extend(f"FAIL: {failure}" for failure in failures)
            print("\n".join(session[-len(failures):]), flush=True)
            return 1
        session.append("PASS: RF calibration, FUNC_CTRL, HCI initialization/reopen and hcitool dev")
        print(session[-1], flush=True)
        return 0
    finally:
        try:
            if identity_verified and not args.keep_running:
                client.reboot()
        finally:
            client.close()
            LOG_OUT.parent.mkdir(parents=True, exist_ok=True)
            LOG_OUT.write_text("\n\n".join(session) + "\n")
            print(f"Saved {LOG_OUT}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
