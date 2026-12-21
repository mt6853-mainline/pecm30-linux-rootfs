#!/bin/bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

echo "=== Fastboot Auto-Boot & Hardware Verification Agent ==="
echo "Waiting for fastboot device permissions / fresh enumeration..."

MAX_WAIT=1800
WAITED=0
BOOT_SUCCESS=0

while [ $WAITED -lt $MAX_WAIT ]; do
    if fastboot devices 2>/dev/null | grep -q "PECM30TEST000001"; then
        echo "Found fastboot device: PECM30TEST000001. Attempting ephemeral boot..."
        if fastboot boot artifacts/boot-mainline.img; then
            echo "--> Boot command successfully accepted by LK!"
            BOOT_SUCCESS=1
            break
        else
            echo "--> Fastboot boot transfer interrupted (likely hit LK timeout window). Waiting for fresh connection..."
            sleep 2
        fi
    fi
    sleep 0.5
    WAITED=$((WAITED + 1))
done

if [ $BOOT_SUCCESS -ne 1 ]; then
    echo "ERROR: Failed to boot device within timeout."
    exit 1
fi

echo "--> Boot image transmitted. Waiting for USB RNDIS network (192.168.42.1)..."
NET_WAIT=90
NET_WAITED=0
NET_UP=0

while [ $NET_WAITED -lt $NET_WAIT ]; do
    if ping -c 1 -W 1 192.168.42.1 >/dev/null 2>&1; then
        echo "--> USB RNDIS network is UP (192.168.42.1 replied) after ${NET_WAITED}s!"
        NET_UP=1
        break
    fi
    sleep 1
    NET_WAITED=$((NET_WAITED + 1))
done

if [ $NET_UP -ne 1 ]; then
    echo "ERROR: USB RNDIS (192.168.42.1) did not respond within ${NET_WAIT}s."
    exit 2
fi

# Allow telnet daemon to finish starting
sleep 2

echo "--> Executing full hardware verification suite..."
mkdir -p artifacts
python3 scripts/verify-mainline-hardware.py 2>&1 | tee artifacts/verify-results.txt

echo "=== Verification complete! Results written to artifacts/verify-results.txt ==="
