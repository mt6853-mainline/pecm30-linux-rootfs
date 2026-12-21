#!/usr/bin/env python3
"""PECM30 Wi-Fi milestone 1: read the WF/console state on a running handset.

Dumps the read-only diagnostics added for the Wi-Fi bring-up:

    /sys/kernel/debug/mtk_consys/wf         MCU firmware entries + WF DBG regs
    /sys/kernel/debug/mtk_consys/wf_info    WF HIF words (may take an abort)
    /sys/kernel/debug/mtk_wlan_consys/state glue state (consys/mac driver/power)

By default nothing powers the radio on. With --power the script also writes to
/sys/kernel/debug/mtk_wlan_consys/power, which runs hifAxiProbe() (or
hifAxiRemove()) -- the same path /dev/wmtWifi takes. Output is written to
reference/notes/pecm30-wlan-m1-<date>.txt for the record.

Usage:
    scripts/test-pecm30-wlan-m1.py                # attach to the running shell
    scripts/test-pecm30-wlan-m1.py --skip-risky   # do not touch wf_info
    scripts/test-pecm30-wlan-m1.py --power on     # bring the MAC up as well
"""

import argparse
import datetime
import importlib.util
import sys
from pathlib import Path

import usb.core

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pecm30_console", PROJECT_ROOT / "scripts/pecm30-console.py")
console_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(console_module)

NCSPEC = importlib.util.spec_from_file_location(
    "pecm30_ncsh", PROJECT_ROOT / "scripts/pecm30-ncsh.py")
ncsh_module = importlib.util.module_from_spec(NCSPEC)
NCSPEC.loader.exec_module(ncsh_module)

COMMANDS = [
    ("consys_wf", "cat /sys/kernel/debug/mtk_consys/wf 2>&1"),
    ("wlan_consys_state", "cat /sys/kernel/debug/mtk_wlan_consys/state 2>&1"),
    ("consys_regs", "cat /sys/kernel/debug/mtk_consys/regs 2>&1"),
    ("wlan_list", "pecm30-wlan list 2>&1"),
    ("ip_link", "ip -br link 2>&1"),
    ("dmesg_wlan",
     "dmesg | grep -iE 'mtk_wmt_shim|PECM30|WIFI-OF|CSRBaseAddress|"
     "hifAxiProbe|wlanProbe|wiphy|cfg80211' | tail -n 40"),
    # DBGLOG is compiled in now (see dbg-mask in &wifi), so keep the whole
    # tail: the first failure is usually a few lines above the filtered hits.
    ("dmesg_full", "dmesg | tail -n 1200"),
]

# Run after --power so the log shows the bring-up attempt.
POST_POWER = [
    ("wlan_consys_state_after",
     "cat /sys/kernel/debug/mtk_wlan_consys/state 2>&1"),
    ("dmesg_after",
     "dmesg | grep -iE 'mtk_wmt_shim|PECM30|hifAxiProbe|wlanProbe|wlan0|"
     "wiphy|EMI|firmware|MCU|INIT |HIF ' | tail -n 80"),
    ("dmesg_after_full", "dmesg | tail -n 1200"),
    ("wlan_list_after", "pecm30-wlan list 2>&1"),
    # The scan is the real end-to-end test: it needs a working WFDMA command
    # ring plus the MCU's event ring. Give it a generous timeout so a blocked
    # driver op is reported as such instead of being mistaken for a tool hang,
    # and unbuffer stdout (busybox ncsh captures what is flushed).
    ("wlan_scan",
     "pecm30-wlan up wlan0 >/dev/null 2>&1; "
     "timeout 40 pecm30-wlan scan wlan0 > /run/scan.txt 2>&1; "
     "echo \"scan exit=$?\"; cat /run/scan.txt"),
]

RISKY = [("consys_wf_info", "cat /sys/kernel/debug/mtk_consys/wf_info 2>&1")]


class TcpConsole:
    """Same run()/close() surface as the ACM client, over usb0 + tcpshell.

    The ECM link is roughly a thousand times faster than the 921600 baud ACM
    console, which matters as soon as dmesg is worth reading.
    """

    def __init__(self, host, port):
        self.shell = ncsh_module.Shell(host, port)

    def run(self, command, timeout=30):
        return self.shell.run(command, timeout=timeout)

    def close(self):
        try:
            self.shell.sock.close()
        except OSError:
            pass


def connect(serial, transport="auto", host=ncsh_module.DEFAULT_HOST,
            port=ncsh_module.DEFAULT_PORT, timeout=30):
    if transport in ("auto", "tcp"):
        try:
            return TcpConsole(host, port)
        except OSError as error:
            if transport == "tcp":
                raise
            print(f"tcp shell unavailable ({error}), falling back to ACM",
                  file=sys.stderr)
    return console_module.Console(serial=serial)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default="",
                        help="gadget serial; empty = the only ACM gadget")
    parser.add_argument("--skip-risky", action="store_true",
                        help="skip wf_info (clock-gated WF block may abort)")
    parser.add_argument("--power", choices=("on", "off"), default=None,
                        help="also drive mtk_wlan_consys/power (hifAxiProbe)")
    parser.add_argument("--transport", choices=("auto", "tcp", "acm"),
                        default="auto",
                        help="auto = usb0 tcpshell if reachable, else ACM")
    parser.add_argument("--dbgmask", default=None,
                        help="raise driver DBGLOG before the test, e.g. 0xff "
                             "(writes /sys/kernel/debug/mtk_wlan_consys/dbgmask)")
    parser.add_argument("--host", default=ncsh_module.DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=ncsh_module.DEFAULT_PORT)
    args = parser.parse_args()

    try:
        console = connect(args.serial, args.transport, args.host, args.port)
    except (SystemExit, usb.core.USBError, OSError) as error:
        print(f"no mainline console gadget: {error}", file=sys.stderr)
        return 2

    results = {}
    commands = list(COMMANDS) + ([] if args.skip_risky else RISKY)
    if args.dbgmask:
        commands.insert(0, (
            "dbgmask",
            f"echo {args.dbgmask} > /sys/kernel/debug/mtk_wlan_consys/dbgmask; "
            "echo rc=$?"))
    if args.power:
        commands.append((
            f"power_{args.power}",
            "echo %d > /sys/kernel/debug/mtk_wlan_consys/power; echo rc=$?"
            % (1 if args.power == "on" else 0)))
        commands.extend(POST_POWER)
    try:
        for name, command in commands:
            code, output = console.run(command, 60)
            results[name] = (code, output)
            print(f"===== {name} (exit {code}) =====")
            print(output)
            if code is None:
                print(f"console lost while running {name}", file=sys.stderr)
                break
    finally:
        console.close()

    out_dir = PROJECT_ROOT / "reference/notes"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"pecm30-wlan-m1-{stamp}.txt"
    with path.open("w") as handle:
        for name, (code, output) in results.items():
            handle.write(f"===== {name} (exit {code}) =====\n{output}\n")
    print(f"saved: {path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
