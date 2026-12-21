#!/usr/bin/env python3
"""Pull the factory NVRAM blobs out of a PECM30 (MT6853) and file them away.

The Wi-Fi driver asks the firmware loader for ``mediatek/mt6853/WIFI``, which
is a straight copy of ``/APCFG/APRDEB/WIFI`` from the ``nvdata`` partition
(UFS partition 14).  Without it ``glLoadNvram()`` bails out and the driver
runs on defaults (random MAC, no per-unit RF calibration).

This script works both from mainline (UFS shows up as ``/dev/sda``) and from
stock Android (``/dev/block/sdc14``), and stores what it finds under
``device-info/nvdata/`` -- never /tmp, since these blobs are long-lived
reference data for this handset.

Usage::

    ./scripts/extract-pecm30-nvdata.py            # auto-detect
    ./scripts/extract-pecm30-nvdata.py --serial PECM30TEST000001
"""

import argparse
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "device-info", "nvdata")
TARGET_SERIAL = "PECM30TEST000001"   # never touch the other handset
NV_DIR = "/APCFG/APRDEB"
WANTED = ("WIFI", "BT_Addr", "SERIAL_NUM")

# struct WIFI_CFG_PARAM_STRUCT is 2048 bytes; the nvdata record carries two
# trailing bytes on top of that.
WIFI_MIN_SIZE = 2048
WIFI_EXPECTED_HEADER = bytes((0x02, 0x01, 0x03, 0x00))


def adb(serial, *args, binary=False, check=True):
    cmd = ["adb", "-s", serial] + list(args)
    return subprocess.run(cmd, capture_output=True, check=check,
                          text=not binary)


def sh(serial, script):
    return adb(serial, "shell", script, check=False)


def pick_serial(requested):
    if requested:
        return requested
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True,
                         check=True).stdout
    serials = [l.split()[0] for l in out.splitlines()[1:] if l.strip()]
    if TARGET_SERIAL in serials:
        return TARGET_SERIAL
    if len(serials) == 1:
        return serials[0]
    raise SystemExit("cannot pick a device, use --serial (found: %s)" % serials)


def detect(serial):
    """Return a shell snippet that makes /APCFG available, or None."""
    r = sh(serial, "ls /dev/sda* 2>/dev/null; echo ---; ls /dev/block/sdc14 2>/dev/null")
    out = r.stdout or ""
    have_sda, have_block = out.split("---")[0], out.split("---")[-1]

    # Stock Android keeps nvdata mounted already; try the cheap path first.
    if sh(serial, "test -r /nvdata%s/WIFI" % NV_DIR).returncode == 0:
        return "android-mounted"
    if "sdc14" in have_block:
        return "android-block"
    if "/dev/sda" in have_sda:
        return "mainline-ufs"
    return None


def fetch(serial, mode, name):
    remote_tail = "%s/%s" % (NV_DIR, name)
    if mode == "android-mounted":
        cmd = "cat /nvdata%s" % remote_tail
    elif mode == "mainline-ufs":
        cmd = ("mkdir -p /run/nvdata; "
               "if ! mountpoint -q /run/nvdata 2>/dev/null; then "
               "mount -t ext4 -o ro /dev/sda14 /run/nvdata || "
               "mount -t ext4 -o ro /dev/sda15 /run/nvdata; fi; "
               "cat /run/nvdata%s" % remote_tail)
    elif mode == "android-block":
        cmd = ("su -c 'mkdir -p /data/local/tmp/nv && "
               "mount -t ext4 -o ro /dev/block/sdc14 /data/local/tmp/nv && "
               "cat /data/local/tmp/nv%s'" % remote_tail)
    else:
        raise SystemExit("unknown mode %s" % mode)

    r = adb(serial, "exec-out", "sh", "-c", cmd, binary=True, check=False)
    data = r.stdout or b""
    if not data:
        print("  %-10s missing (adb stderr: %s)"
              % (name, (r.stderr or b"").decode(errors="replace").strip()[:200]),
              file=sys.stderr)
        return None
    return data


def check_wifi(data):
    problems = []
    if len(data) < WIFI_MIN_SIZE:
        problems.append("size %d < %d" % (len(data), WIFI_MIN_SIZE))
    if data[:4] != WIFI_EXPECTED_HEADER:
        problems.append("header %s != expected 02010300" % data[:4].hex())
    mac = ":".join("%02X" % b for b in data[4:10])
    if mac in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
        problems.append("implausible MAC %s" % mac)
    return mac, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial")
    args = ap.parse_args()

    serial = pick_serial(args.serial)
    if serial != TARGET_SERIAL:
        raise SystemExit("refusing to touch %s (expected %s)"
                         % (serial, TARGET_SERIAL))

    mode = detect(serial)
    if not mode:
        raise SystemExit("no nvdata partition found on %s" % serial)
    print("device %s, nvdata access via %s" % (serial, mode))

    os.makedirs(OUT_DIR, exist_ok=True)
    rc = 0
    for name in WANTED:
        data = fetch(serial, mode, name)
        if data is None:
            rc = 1
            continue
        path = os.path.join(OUT_DIR, name)
        with open(path, "wb") as fh:
            fh.write(data)
        digest = hashlib.sha256(data).hexdigest()
        note = ""
        if name == "WIFI":
            mac, problems = check_wifi(data)
            note = " mac=%s" % mac
            if problems:
                note += "  PROBLEM: " + "; ".join(problems)
                rc = 1
        elif name == "BT_Addr" and len(data) >= 6:
            note = " bdaddr=" + ":".join("%02X" % b for b in data[:6])
        elif name == "SERIAL_NUM":
            note = " serial=%s" % data.rstrip(b"\x00").decode(errors="replace")
        print("  %-10s %5d bytes sha256=%s%s" % (name, len(data), digest[:16], note))

    print("stored in %s" % OUT_DIR)
    return rc


if __name__ == "__main__":
    sys.exit(main())
