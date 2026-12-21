#!/bin/bash
# Wait for PECM30 in ADB/fastboot, boot a diagnostic image, then run the
# read-only power/deep preflight through the USB ACM debug shell.
#
#   scripts/pecm30-acm-boot-preflight.sh [image] [wait-seconds]
#
# This never flashes a partition and never changes USB data/power roles.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SERIAL="${SERIAL:-PECM30TEST000001}"
IMAGE="${1:-$ROOT/artifacts/boot-rootfs-pm-gpu-sram2-20261203.img}"
WAIT_SECONDS="${2:-1800}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUTDIR="$ROOT/artifacts/pecm30-acm-preflight-$STAMP"
LOG="$OUTDIR/host.log"
mkdir -p "$OUTDIR"
exec >>"$LOG" 2>&1

echo "== started $(date -Is), waiting for $SERIAL (${WAIT_SECONDS}s) =="
[ -f "$IMAGE" ] || { echo "ERROR: image not found: $IMAGE"; exit 1; }

deadline=$((SECONDS + WAIT_SECONDS))
booted=0
while [ "$SECONDS" -lt "$deadline" ]; do
	if fastboot devices 2>/dev/null | awk -v serial="$SERIAL" '$1 == serial && $2 == "fastboot" { found = 1 } END { exit !found }'; then
		userspace="$(timeout 10 fastboot -s "$SERIAL" getvar is-userspace 2>&1 || true)"
		if printf '%s\n' "$userspace" | grep -qE 'is-userspace: *yes'; then
			echo "== fastbootd found; switching to bootloader $(date -Is) =="
			timeout 15 fastboot -s "$SERIAL" reboot bootloader
			sleep 3
			continue
		fi
		echo "== fastboot found $(date -Is), booting $(basename "$IMAGE") =="
		if timeout 60 fastboot -s "$SERIAL" boot "$IMAGE"; then
			booted=1
			break
		fi
		echo "ERROR: RAM boot failed; stopping instead of repeating the same upload"
		exit 1
	elif adb devices 2>/dev/null | awk -v serial="$SERIAL" '$1 == serial && $2 == "device" { found = 1 } END { exit !found }'; then
		echo "== adb found $(date -Is), rebooting bootloader =="
		adb -s "$SERIAL" reboot bootloader || true
		sleep 10
	fi
	sleep 2
done
if [ "$booted" -ne 1 ]; then
	echo "ERROR: $SERIAL never reached fastboot"
	exit 1
fi

echo "== waiting for ACM $(date -Is) =="

set +e
python3 "$ROOT/scripts/pecm30-acm-run.py" --serial "$SERIAL" --wait-port 180 \
	--shell-timeout 180 --timeout 180 \
	--command 'install -d /var/lib/pecm30-tests' \
	--command 'echo SHELL_READY; cat /proc/uptime; dmesg | grep -i -E "MT6360 watchdogs|Stopped bootloader|Watchdog (enabled|registered)" | tail -10'
rc=$?
if [ "$rc" -eq 0 ]; then
	python3 "$ROOT/scripts/pecm30-acm-run.py" --serial "$SERIAL" --wait-port 15 \
		--shell-timeout 30 --timeout 180 \
		--upload "$ROOT/scripts/pecm30-wifi-resume-device.sh" /var/lib/pecm30-tests/power-sleep-device.sh \
		--command 'export LOG=/var/log/pecm30-acm-preflight.log; /var/lib/pecm30-tests/power-sleep-device.sh preflight 0 >/var/log/pecm30-acm-preflight.out 2>&1; rc=$?; echo PREFLIGHT_RC=$rc; cat "$LOG"; test "$rc" -eq 0'
	rc=$?
fi
set -e
echo "== ACM preflight command returned $rc $(date -Is) =="
if [ "$rc" -eq 0 ] && { ! grep -q '^RESULT: POWER PASS' "$LOG" || ! grep -q '^RESULT: DEEP PASS' "$LOG"; }; then
	echo "ERROR: preflight did not report both POWER PASS and DEEP PASS"
	rc=3
fi
exit "$rc"
