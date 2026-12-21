#!/usr/bin/env python3
"""Run commands on the PECM30 debug shell through the CDC-ACM port."""

import argparse
import base64
import hashlib
import os
import re
import sys
import time
from pathlib import Path

import serial
from serial.tools import list_ports


def select_acm_port(serial_number, ports, requested=None):
    requested_path = Path(requested).resolve() if requested else None
    matches = set()
    for port in ports:
        device = Path(port.device).resolve()
        if not device.name.startswith("ttyACM"):
            continue
        if requested_path is not None and device != requested_path:
            continue
        if port.serial_number != serial_number:
            if requested_path is not None:
                raise ValueError(f"{requested} has USB serial {port.serial_number!r}, "
                                 f"expected {serial_number!r}")
            continue
        matches.add(str(device))
    if len(matches) > 1:
        raise ValueError(f"multiple ACM ports for USB serial {serial_number!r}: "
                         f"{', '.join(sorted(matches))}; select one with --port")
    return next(iter(matches), None)


def wait_acm_port(serial_number, requested, timeout):
    deadline = time.monotonic() + timeout
    while True:
        port = select_acm_port(serial_number, list_ports.comports(include_links=True), requested)
        if port is not None:
            return port
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"no ACM port for USB serial {serial_number!r}"
                               + (f" at {requested}" if requested else ""))
        time.sleep(min(0.5, remaining))


class AcmShell:
    def __init__(self, port, baud=115200, shell_timeout=5):
        self.serial = serial.Serial(port, baud, timeout=0.2, write_timeout=60)
        self.shell_timeout = shell_timeout
        try:
            self.serial.dtr = True
            self.serial.rts = True
        except OSError:
            # Plain PTYs used by the local protocol test have no modem lines.
            pass

    def close(self):
        self.serial.close()

    def drain(self, seconds=0.3):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.serial.read(8192)

    def wait_prompt(self, timeout=30):
        deadline = time.time() + timeout
        buf = b""
        next_nudge = time.time() + 1
        sent_user = sent_pass = False
        while time.time() < deadline:
            chunk = self.serial.read(4096)
            if chunk:
                buf = (buf + chunk)[-8192:]
                if b"#" in chunk or b"$" in chunk:
                    return True
            if b"login:" in buf and not sent_user:
                self.serial.write(b"root\n")
                sent_user = True
                buf = b""
                next_nudge = time.time() + 2
            elif b"Password:" in buf and not sent_pass:
                self.serial.write(b"root\n")
                sent_pass = True
                buf = b""
                next_nudge = time.time() + 2
            elif not sent_user and time.time() >= next_nudge:
                self.serial.write(b"\n")
                next_nudge = time.time() + 2
            time.sleep(0.05)
        return False

    def run(self, command, timeout=60):
        if not self.wait_prompt(self.shell_timeout):
            raise TimeoutError("debug shell prompt not found")
        marker = f"__PECM30_ACM_{int(time.time() * 1000)}__"
        self.serial.write(f"{command}\n echo {marker}_$?\n".encode())
        pattern = re.compile((marker + r"_(\d+)").encode())
        deadline = time.time() + timeout
        buf = b""
        while time.time() < deadline:
            buf += self.serial.read(8192)
            if pattern.search(buf):
                break
        match = pattern.search(buf)
        return (int(match.group(1)) if match else None,
                buf.decode("utf-8", "replace"))

    def upload(self, local, remote):
        data = Path(local).read_bytes()
        expected = hashlib.sha256(data).hexdigest()
        if not self.wait_prompt(max(self.shell_timeout, 60)):
            raise TimeoutError("debug shell prompt not found before upload")

        # The debug shell runs on a real PTY, so leaving echo enabled sends the
        # whole base64 stream back while the host is still writing it.  That
        # fills the ACM buffers and makes pyserial time out on larger scripts.
        self.serial.write(b"stty -echo\n")
        self.drain(0.3)
        encoded = base64.b64encode(data).decode()
        self.serial.write(f"cat > {remote}.b64 <<'PECM30_B64_EOF'\n".encode())
        for offset in range(0, len(encoded), 76):
            self.serial.write((encoded[offset:offset + 76] + "\n").encode())
            time.sleep(0.005)
        self.serial.write(b"PECM30_B64_EOF\n")
        self.serial.flush()
        if not self.wait_prompt(30):
            raise TimeoutError("debug shell did not finish accepting upload")
        code, output = self.run(
            f"stty echo; base64 -d {remote}.b64 > {remote} && "
            f"chmod +x {remote} && rm -f {remote}.b64 && "
            f"sha256sum {remote}", timeout=30)
        match = re.search(r"\b([0-9a-f]{64})\b", output)
        if code != 0 or not match or match.group(1) != expected:
            actual = match.group(1) if match else "missing"
            raise RuntimeError(f"upload checksum mismatch: expected {expected}, got {actual}")
        return code, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="ACM path, still checked against the USB serial")
    parser.add_argument("--serial", default=os.environ.get("SERIAL", "PECM30TEST000001"))
    parser.add_argument("--wait-port", type=float, default=0)
    parser.add_argument("--upload", nargs=2, metavar=("LOCAL", "REMOTE"))
    parser.add_argument("--command", action="append", default=[])
    parser.add_argument("--shell-timeout", type=float, default=5)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    if not args.serial or not 0 <= args.wait_port < float("inf"):
        parser.error("USB serial must be nonempty and --wait-port finite and nonnegative")

    try:
        port = wait_acm_port(args.serial, args.port, args.wait_port)
    except (ValueError, TimeoutError) as error:
        parser.exit(1, f"ACM selection failed: {error}\n")
    print(f"ACM selected: serial={args.serial}; port={port}", file=sys.stderr, flush=True)
    shell = AcmShell(port, shell_timeout=args.shell_timeout)
    try:
        shell.drain(0.5)
        if args.upload:
            code, output = shell.upload(*args.upload)
            print(output, end="")
            if code != 0:
                return code or 1
        result = 0
        for command in args.command:
            code, output = shell.run(command, timeout=args.timeout)
            print(output, end="")
            if code is None:
                result = 124
            elif code != 0:
                result = code
        return result
    finally:
        shell.close()


if __name__ == "__main__":
    sys.exit(main())
