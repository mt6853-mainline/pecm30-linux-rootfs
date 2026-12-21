#!/bin/bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

echo "=== Smart Boot & Verify Agent ==="
echo "Monitoring USB for device in ADB or Fastboot mode..."

while true; do
    # 1. If device is in Android OS mode with ADB
    if adb devices 2>/dev/null | grep -E -v 'List of devices attached|^$' | grep -q "device"; then
        echo "Device detected in Android OS mode via ADB. Rebooting to bootloader..."
        adb reboot bootloader || true
        sleep 5
    fi

    # 2. If device is in Fastboot mode
    if fastboot devices 2>/dev/null | grep -q "PECM30TEST000001"; then
        echo "Found fastboot device: PECM30TEST000001. Executing boot & verification..."
        ./scripts/auto-boot-verify.sh
        exit 0
    fi

    sleep 1
done
