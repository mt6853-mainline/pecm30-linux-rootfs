#!/usr/bin/env python3
"""Summarize PECM30 suspend logs produced by pecm30-wifi-resume-device.sh."""

import re
import sys
from pathlib import Path


def section(text, title):
    match = re.search(rf"^--- {re.escape(title)} ---\n(.*?)(?=^--- |^===== |\Z)",
                      text, re.M | re.S)
    return match.group(1) if match else ""


def summarize(path):
    text = path.read_text(errors="replace")
    print(f"== {path} ==")

    entries = re.findall(r"PM: suspend entry \((.*?)\)", text)
    exits = len(re.findall(r"PM: suspend exit", text))
    print(f"  suspend entries: {entries or '-'}; exits: {exits}")

    wake_irqs = re.findall(r"Triggering wakeup from IRQ (\d+)", text)
    if wake_irqs:
        print(f"  wake IRQ: {', '.join(dict.fromkeys(wake_irqs))}")
        intr = section(text, "wakeup irqs")
        for irq in dict.fromkeys(wake_irqs):
            for line in intr.splitlines():
                if line.split() and line.split()[0] == irq:
                    print(f"    {line.strip()}")
                    break
    else:
        print("  wake IRQ: (none logged)")

    for label in ("active wakeup source", "last active wakeup source"):
        values = re.findall(rf"{label}: (.*)", text)
        if values:
            print(f"  {label}: {', '.join(dict.fromkeys(v.strip() for v in values))}")

    if "Wakeup pending, aborting suspend" in text:
        print("  result: aborted before CPU freeze (wakeup pending)")
    if "Wakeup pending. Abort CPU freeze" in text:
        print("  result: aborted during CPU freeze")

    stats = section(text, "suspend stats")
    for key in ("success:", "fail:", "last_failed_dev:", "last_failed_errno:",
                "last_failed_step:"):
        for line in stats.splitlines():
            if line.strip().startswith(key):
                print(f"  {line.strip()}")
                break

    regul = section(text, "regulators")
    dummy = [line.strip() for line in regul.splitlines()
             if "spi2.0" in line or "regulator-dummy" in line or "vio18" in line]
    if dummy:
        print("  regulators: " + " | ".join(dummy))

    for line in text.splitlines():
        if line.startswith("RESULT:"):
            print(f"  {line.strip()}")

    print()


def main():
    if len(sys.argv) < 2:
        print(f"usage: {Path(sys.argv[0]).name} <log> [log...]", file=sys.stderr)
        return 2
    for name in sys.argv[1:]:
        summarize(Path(name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
