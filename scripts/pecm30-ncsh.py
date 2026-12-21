#!/usr/bin/env python3
"""Drive the PECM30 initramfs shell over the ECM USB network gadget.

The initramfs brings up `usb0` as 192.168.42.1/24 and runs `tcpshell 23`, so
the whole device can be driven over the USB cable at Ethernet speed instead of
the 921600 baud ACM console.  That makes 50 MB kernel pushes practical, which
is what the kexec-based iteration loop needs.

Usage:
    ./scripts/pecm30-ncsh.py --cmd 'uname -r; free'
    ./scripts/pecm30-ncsh.py --put out/pecm30-initramfs.cpio.gz /run/initramfs.cpio.gz
    ./scripts/pecm30-ncsh.py --get /run/some.log ./some.log
"""
from __future__ import annotations

import argparse
import os
import re
import socket
import sys
import time

DEFAULT_HOST = "192.168.42.1"
DEFAULT_PORT = 23
PROMPT_RE = re.compile(rb"pecm30 # ?$")
RC_RE = re.compile(rb"__RC(\d+)__\r?\n")


class Shell:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=30.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(0.5)
        self.buf = b""
        self.host = host
        self.port = port

    def _read_until(self, pattern, deadline):
        while True:
            m = pattern.search(self.buf)
            if m:
                out, self.buf = self.buf[:m.start()], self.buf[m.end():]
                return out, m
            if time.time() > deadline:
                out, self.buf = self.buf, b""
                return out, None
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                out, self.buf = self.buf, b""
                return out, None
            self.buf += chunk

    def sync(self, timeout=15.0):
        self.buf = b""
        self.sock.sendall(b"\n")
        return self._read_until(PROMPT_RE, time.time() + timeout)

    def run(self, command, timeout=60.0):
        """Run one shell line, return (rc, output)."""
        self.sync()
        self.sock.sendall(command.encode() + b"\necho __RC$?__\n")
        out, m = self._read_until(RC_RE, time.time() + timeout)
        # Drain anything that arrives after the exit status marker.
        tail, _ = self._read_until(PROMPT_RE, time.time() + 2.0)
        text = (out + tail).decode(errors="replace").replace("\r", "")
        lines = text.split("\n")
        # Drop the echoed command line(s) the tty copies back.
        cleaned = [ln for ln in lines
                   if ln.strip() not in (command.strip(), "echo __RC$?__", "pecm30 #")]
        return (int(m.group(1)) if m else 127), "\n".join(cleaned).strip()

    def push(self, local, remote, timeout=600.0):
        """Stream a local file into `remote` on the device.

        The listener lives on the handset (busybox nc) and the host is the
        client: busybox nc forwards its stdin to the socket, and the tcp shell
        that launched it would otherwise feed those bytes straight into the
        file.
        """
        size = os.path.getsize(local)
        for attempt in range(3):
            port = 20000 + (os.getpid() + attempt * 137) % 20000
            rc, out = self.run(
                f"(nc -l -p {port} > {remote} < /dev/null &) ; sleep 1; echo armed",
                timeout=30.0,
            )
            if rc:
                raise RuntimeError(f"failed to arm listener: {out}")
            sent = 0
            try:
                with socket.create_connection((self.host, port), timeout=30.0) as conn:
                    conn.settimeout(timeout)
                    with open(local, "rb") as fh:
                        while True:
                            chunk = fh.read(1 << 20)
                            if not chunk:
                                break
                            conn.sendall(chunk)
                            sent += len(chunk)
                    conn.shutdown(socket.SHUT_WR)
                    try:
                        conn.recv(1)
                    except OSError:
                        pass
            except OSError as exc:
                print(f"  push attempt {attempt + 1} failed: {exc}", flush=True)
                continue
            deadline = time.time() + 60
            while time.time() < deadline:
                rc, cur = self.run(f"wc -c < {remote}")
                try:
                    if int(cur.strip().splitlines()[-1]) == sent:
                        return sent
                except (ValueError, IndexError):
                    pass
                time.sleep(1)
            print(f"  push attempt {attempt + 1} stalled at {sent} bytes", flush=True)
        raise RuntimeError(f"transfer of {local} -> {remote} failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--cmd", action="append", default=[])
    ap.add_argument("--put", nargs=2, metavar=("LOCAL", "REMOTE"), action="append", default=[])
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    shell = Shell(args.host, args.port)
    failed = False
    for local, remote in args.put:
        n = shell.push(local, remote, timeout=args.timeout)
        print(f"pushed {n} bytes -> {remote}", flush=True)
    for cmd in args.cmd:
        rc, out = shell.run(cmd, timeout=args.timeout)
        print(out, flush=True)
        if rc:
            print(f"[rc={rc}]")
            failed = True
    shell.sock.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
