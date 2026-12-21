#!/bin/bash
#
# Get the PECM30 back into fastboot without touching the phone.
#
# `reboot` is dead on this board (PSCI CPU_OFF / system reset hang, see
# docs/pecm30-wifi-driver-port-20261120.md §14), and the mainline gadget has
# no adb function, only ACM+ECM.  But the TOPRGU software system reset works
# from userspace through /dev/mem:
#
#     devmem 0x10007014 32 0x1209      # WDT_SWRST <- WDT_SWRST_KEY
#
# 0x1209 (not 0x1) is the key from drivers/watchdog/mtk_wdt.c
# (mtk_wdt_restart()); it is a hardware reset, so it does not care that PSCI
# CPU_OFF hangs.  The SoC then boots whatever is in the boot partition
# (Android), and `adb reboot bootloader` finishes the job.
#
#   ./scripts/pecm30-reset-to-fastboot.sh
#
set -uo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SERIAL="${SERIAL:-PECM30TEST000001}"
DEVICE_IP="${DEVICE_IP:-192.168.42.1}"

echo "== current state =="
fastboot devices
adb devices | sed -n '2,$p'

if fastboot devices | grep -q "^$SERIAL"; then
	echo "already in fastboot"
	exit 0
fi

if ping -c 1 -W 1 "$DEVICE_IP" >/dev/null 2>&1; then
	echo "== mainline shell: TOPRGU software reset =="
	ssh -o ConnectTimeout=3 -o StrictHostKeyChecking=no root@"$DEVICE_IP" \
		"python3 -c \"import mmap, os, struct; fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC); mem = mmap.mmap(fd, 4096, offset=0x10007000); mem[0x14:0x18] = struct.pack('<I', 0x1209)\"" >/dev/null 2>&1 || true
	timeout 15 "$SCRIPT_DIR/pecm30-ncsh.py" \
		--cmd 'devmem 0x10007014 32 0x1209' >/dev/null 2>&1 || true
else
	echo "== no ECM link; assuming Android =="
fi

echo "== waiting for Android/adb =="
for _ in $(seq 1 60); do
	if adb devices | grep -q "^$SERIAL"; then
		echo "adb up"
		adb -s "$SERIAL" reboot bootloader
		break
	fi
	if fastboot devices | grep -q "^$SERIAL"; then
		echo "fastboot up"
		exit 0
	fi
	sleep 2
done

echo "== waiting for fastboot =="
for _ in $(seq 1 40); do
	if fastboot devices | grep -q "^$SERIAL"; then
		echo "fastboot up"
		exit 0
	fi
	sleep 2
done

echo "ERROR: never reached fastboot -- power-cycle by hand" >&2
exit 1
