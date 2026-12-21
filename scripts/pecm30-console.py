#!/usr/bin/env python3
"""Minimal console client for the PECM30 mainline initramfs shell.

The initramfs exposes a CDC-ACM gadget (18d1:4ee7). When the host kernel has
the cdc_acm driver this shows up as /dev/ttyACM0; when it does not (mismatched
/lib/modules, minimal container, ...) there is no device node at all. This
client talks to the gadget directly through libusb so either case works.

Usage:
    ./scripts/pecm30-console.py                      # interactive shell
    ./scripts/pecm30-console.py --cmd 'dmesg | tail'
"""
import argparse
import re
import sys
import time

import usb.core
import usb.util

VENDOR_ID = 0x18d1
PRODUCT_ID = 0x4ee7
BAUD = 115200
TARGET_SERIAL = "PECM30TEST000001"
LEGACY_SERIAL = "0123456789ABCDEF"
PRODUCT_NAME = "OPPO A53 5G Mainline"


def find_console_device(serial=TARGET_SERIAL, vendor_id=VENDOR_ID,
                        product_id=PRODUCT_ID):
    candidates = list(usb.core.find(find_all=True, idVendor=vendor_id,
                                    idProduct=product_id) or [])
    matches = []
    legacy = []
    product_matches = []
    seen = []
    for dev in candidates:
        try:
            config = dev.get_active_configuration()
            if not any(intf.bInterfaceClass == 10 for intf in config):
                continue
            try:
                device_serial = dev.serial_number
                product = dev.product
            except (usb.core.USBError, ValueError):
                # The gadget enumerates but stops answering string descriptors
                # (happens around the kernel's ACM re-enumeration); accept the
                # only ACM gadget when no serial was requested.
                seen.append((None, None))
                if not serial:
                    matches.append(dev)
                continue
            seen.append((device_serial, product))
            if device_serial == serial:
                matches.append(dev)
            elif (serial == TARGET_SERIAL and device_serial == LEGACY_SERIAL
                  and product == PRODUCT_NAME):
                legacy.append(dev)
            elif not serial and product == PRODUCT_NAME:
                product_matches.append(dev)
            elif serial == TARGET_SERIAL and product == PRODUCT_NAME:
                product_matches.append(dev)
        except usb.core.USBError:
            continue
    matches = matches or legacy or product_matches
    if len(matches) > 1:
        raise SystemExit(
            f"ambiguous mainline ACM gadgets for serial {serial!r} "
            f"(found {seen})")
    return matches[0] if matches else None


class Console:
    def __init__(self, vendor_id=VENDOR_ID, product_id=PRODUCT_ID,
                 serial=TARGET_SERIAL, promote=True):
        self.dev = find_console_device(serial, vendor_id, product_id)
        if self.dev is None:
            raise SystemExit(
                f"mainline ACM gadget for serial {serial!r} not found "
                "(is the phone running the mainline initramfs?)")

        self.ctrl = None
        self.data = None
        for intf in self.dev.get_active_configuration():
            if intf.bInterfaceClass == 2 and intf.bInterfaceSubClass == 2 and self.ctrl is None:
                self.ctrl = intf
            elif intf.bInterfaceClass == 10 and self.data is None:
                self.data = intf

        if self.ctrl is None or self.data is None:
            raise SystemExit("CDC ACM control/data interfaces not found")

        self.ep_in = usb.util.find_descriptor(
            self.data,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_IN)
        self.ep_out = usb.util.find_descriptor(
            self.data,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_OUT)
        if self.ep_in is None or self.ep_out is None:
            raise SystemExit("CDC endpoints missing")

        self._claimed = []
        self._detached = []
        for intf in (self.ctrl, self.data):
            if intf is None:
                continue
            if promote:
                try:
                    if self.dev.is_kernel_driver_active(intf.bInterfaceNumber):
                        self.dev.detach_kernel_driver(intf.bInterfaceNumber)
                        self._detached.append(intf.bInterfaceNumber)
                except (NotImplementedError, usb.core.USBError):
                    pass
            usb.util.claim_interface(self.dev, intf.bInterfaceNumber)
            self._claimed.append(intf.bInterfaceNumber)

        # Assert DTR/RTS so the gadget keeps the channel open
        try:
            self.dev.ctrl_transfer(0x21, 0x22, 3, self.ctrl.bInterfaceNumber, None,
                                   timeout=1000)
        except usb.core.USBError:
            pass

        # SET_LINE_CODING is optional: some gadget configurations reject it
        # with a pipe error while still carrying data fine.
        try:
            self.dev.ctrl_transfer(0x21, 0x20, 0, self.ctrl.bInterfaceNumber,
                                   BAUD.to_bytes(4, "little"), timeout=1000)
        except usb.core.USBError:
            pass

    def close(self):
        for num in self._claimed:
            try:
                usb.util.release_interface(self.dev, num)
            except usb.core.USBError:
                pass
        # Using libusb as a fallback must not steal the normal /dev/ttyACM0
        # channel from the host.  Reattach cdc_acm before closing the USB
        # handle; binding the control interface also claims its data interface.
        for num in self._detached:
            try:
                if not self.dev.is_kernel_driver_active(num):
                    self.dev.attach_kernel_driver(num)
            except (NotImplementedError, usb.core.USBError):
                pass
        usb.util.dispose_resources(self.dev)

    def write(self, text):
        if isinstance(text, str):
            text = text.encode()
        try:
            self.ep_out.write(text, timeout=5000)
        except usb.core.USBError:
            # A transient stall on the gadget; the next transfer usually works.
            pass

    def read(self, timeout=500, size=4096):
        try:
            return bytes(self.ep_in.read(size, timeout=timeout))
        except usb.core.USBTimeoutError:
            return b""
        except usb.core.USBError:
            return b""

    def drain(self, seconds=0.3):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.read(150)

    def ensure_logged_in(self):
        # ttyGS0 is a normal serial getty on the desktop image and can take
        # several seconds to appear after the ACM gadget enumerates.  Do not
        # blindly send newlines after a login prompt: at "Password:" that
        # turns into an empty password and resets the whole login.
        buf = b""
        sent_user = sent_pass = False
        deadline = time.time() + 20
        next_nudge = time.time() + 1
        while time.time() < deadline:
            chunk = self.read(300)
            if chunk:
                buf = (buf + chunk)[-4096:]
                if b"#" in chunk or b"$" in chunk:
                    return True
            if b"login:" in buf and not sent_user:
                self.write("root\n")
                sent_user = True
                buf = b""
                next_nudge = time.time() + 2
            elif b"Password:" in buf and not sent_pass:
                self.write("root\n")
                sent_pass = True
                buf = b""
                next_nudge = time.time() + 2
            elif not sent_user and time.time() >= next_nudge:
                self.write("\n")
                next_nudge = time.time() + 2
            time.sleep(0.1)
        return False

    def run(self, command, timeout=20):
        """Run a command in the shell and return (exit code, output)."""
        self.ensure_logged_in()
        marker = f"__PECM30_{int(time.time() * 1000)}__"
        self.drain(0.2)
        self.write(f"{command}\n echo {marker}_$?\n")

        pattern = re.compile((marker + r"_(\d+)").encode())
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            buf += self.read(400)
            if pattern.search(buf):
                break

        match = pattern.search(buf)
        return (int(match.group(1)) if match else None,
                buf.decode("utf-8", "replace"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default=TARGET_SERIAL,
                        help="initramfs gadget serial (default: %(default)s); "
                             "legacy PECM30 gadgets are accepted by product name")
    parser.add_argument("--cmd", action="append", default=[],
                        help="command to run (repeatable)")
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()

    con = Console(serial=args.serial or None)
    try:
        con.drain(0.4)
        if not args.cmd:
            print("connected; press Ctrl-D to leave", file=sys.stderr)
            for line in sys.stdin:
                con.write(line)
                time.sleep(0.1)
                sys.stdout.write(con.read(200).decode("utf-8", "replace"))
                sys.stdout.flush()
            return 0

        rc = 0
        for command in args.cmd:
            code, out = con.run(command, timeout=args.timeout)
            print(out, end="")
            rc = rc or (124 if code is None else code)
        return rc
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
