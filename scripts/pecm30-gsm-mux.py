#!/usr/bin/env python3
"""Explicit native GSM 07.10 attachment; no PDP, IP gate, reset or service restart."""

import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import time
import tty


SPEC = importlib.util.spec_from_file_location("pecm30_native_mux", Path(__file__).with_name("pecm30-modem-mux.py"))
MUX = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MUX
SPEC.loader.exec_module(MUX)
RUNTIME = Path("/run/pecm30-gsm-mux")
N_GSM0710 = 21
CONFIG_SIZE = 19 * 4
GSM_GETCONF = 0x80000000 | CONFIG_SIZE << 16 | ord("G") << 8
GSM_SETCONF = 0x40000000 | CONFIG_SIZE << 16 | ord("G") << 8 | 1
GSM_GETFIRST = 0x80040000 | ord("G") << 8 | 4


def configuration(existing):
    values = list(struct.unpack("=19I", existing))
    values[0:3] = [1, 0, 1]
    values[3:6] = [100, 100, 0]
    values[6:11] = [3, 512, 512, 0, 1]
    values[11:] = [0] * 8
    return struct.pack("=19I", *values)


def verify_first_port(first):
    if struct.unpack("=I", first)[0] != 1:
        raise ValueError("another GSM mux occupies the fixed validated channel numbers")


def attach():
    MUX.AT.verify_identity(Path("/proc/cmdline").read_text())
    if os.geteuid() != 0 or not Path("/sys/module/n_gsm").exists():
        raise ValueError("root and the matching native n_gsm module are required")
    active = subprocess.run(["systemctl", "is-active", "ModemManager"], capture_output=True, text=True)
    if active.stdout.strip() != "inactive":
        raise ValueError("stop ModemManager explicitly before attachment")
    parameters = Path("/sys/module/pecm30_md_loader/parameters")
    if any((parameters / name).read_text().strip() != expected for name, expected in
           (("ccism_hs2_seen", "Y"), ("md_exceptions", "0"), ("at_tty_active", "N"), ("at_char_active", "N"))):
        raise ValueError("modem is not healthy and exclusively available")
    if (RUNTIME / "ready.json").exists() or (RUNTIME / "cold-recovery-required").exists():
        raise ValueError("existing attachment must not be replaced")
    RUNTIME.mkdir(mode=0o700, exist_ok=True)
    os.chmod(RUNTIME, 0o700)
    descriptor = os.open("/dev/ttyCCCI0", os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    transitioned = False
    marker_created = False
    channel_descriptors = []
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(descriptor, termios.TIOCEXCL)
        tty.setraw(descriptor)
        response, terminal = MUX.AT.transact(descriptor, "AT", 5)
        if terminal != "OK":
            raise ValueError("raw AT synchronization failed")
        os.write(descriptor, MUX.CMUX_COMMAND + b"\r")
        transitioned = True
        response = bytearray()
        deadline = time.monotonic() + 8
        while MUX.transition_end(bytes(response)) is None:
            if time.monotonic() >= deadline or len(response) > 1024:
                raise TimeoutError("CMUX transition incomplete; explicit cold recovery required")
            if select.select([descriptor], [], [], 0.1)[0]:
                response.extend(os.read(descriptor, 1024))
        fcntl.ioctl(descriptor, termios.TIOCSETD, struct.pack("=i", N_GSM0710))
        current = bytearray(CONFIG_SIZE)
        fcntl.ioctl(descriptor, GSM_GETCONF, current, True)
        fcntl.ioctl(descriptor, GSM_SETCONF, configuration(current))
        first = bytearray(4)
        fcntl.ioctl(descriptor, GSM_GETFIRST, first, True)
        verify_first_port(first)
        readback = bytearray(CONFIG_SIZE)
        fcntl.ioctl(descriptor, GSM_GETCONF, readback, True)
        if struct.unpack("=19I", readback)[:3] != (1, 0, 1):
            raise ValueError("kernel did not apply basic initiator configuration")
        for channel in (1, 2, 3, 5, 59, 45, 44):
            channel_descriptor = os.open(f"/dev/gsmtty{channel}", os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
            channel_descriptors.append(channel_descriptor)
            tty.setraw(channel_descriptor)
        snapshot = {"serial": "PECM30TEST000001", "pid": os.getpid(),
                    "starttime": Path(f"/proc/{os.getpid()}/stat").read_text().split()[21],
                    "base": 0, "ports": ["gsmtty1", "gsmtty2", "gsmtty3", "gsmtty5", "gsmtty59", "gsmtty45", "gsmtty44"],
                    "physical": "/dev/ttyCCCI0", "pdp_activated": False}
        marker = RUNTIME / "ready.json"
        with marker.open("x") as stream:
            os.chmod(marker, 0o600)
            json.dump(snapshot, stream)
        marker_created = True
        for subsystem, pattern in (("tty", "gsmtty*"), ("net", "ccmni0"), ("tty", "ttyCCCI0")):
            subprocess.run(["udevadm", "trigger", "--action=change", f"--subsystem-match={subsystem}",
                            f"--sysname-match={pattern}"], check=True)
        subprocess.run(["udevadm", "settle", "--timeout=10"], check=True)
        notify = os.environ.get("NOTIFY_SOCKET")
        if notify:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notifier:
                notifier.connect("\0" + notify[1:] if notify.startswith("@") else notify)
                notifier.sendall(b"READY=1\nSTATUS=Native GSM mux attached; IP gate remains closed")
        print("native GSM mux ready; start MM explicitly; data gate remains closed", flush=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        while True:
            signal.pause()
    finally:
        if marker_created:
            (RUNTIME / "ready.json").unlink(missing_ok=True)
        if transitioned:
            (RUNTIME / "cold-recovery-required").write_text("native mux detached; do not reuse raw AT\n")
        for channel_descriptor in reversed(channel_descriptors):
            os.close(channel_descriptor)
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({"hardware_access": False, "transport": "native n_gsm", "pdp": False}))
        return 0
    os.umask(0o077)
    attach()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
