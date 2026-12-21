#!/bin/bash
#
# One-shot iteration helper: boot the freshly built image with `fastboot boot`
# (never flash anything) and wait until the initramfs shell answers again.
#
#   ./scripts/pecm30-cycle.sh              # boot artifacts/boot-mainline.img
#   ./scripts/pecm30-cycle.sh --rebuild    # repackage first (kernel must be built)
#   ./scripts/pecm30-cycle.sh --wifi       # ...and drive hifAxiProbe + scan
#
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
BOOT_IMG="$PROJECT_ROOT/artifacts/boot-mainline.img"
SERIAL="${SERIAL:-PECM30TEST000001}"
DEVICE_IP="${DEVICE_IP:-192.168.42.1}"

REBUILD=0
WIFI=0
for arg in "$@"; do
	case "$arg" in
	--rebuild) REBUILD=1 ;;
	--wifi) WIFI=1 ;;
	*) echo "usage: $0 [--rebuild] [--wifi]" >&2; exit 2 ;;
	esac
done

if [ "$REBUILD" = 1 ]; then
	"$SCRIPT_DIR/build-pecm30-boot.sh" --skip-kernel
fi

echo "== fastboot devices =="
fastboot devices
if ! fastboot devices | grep -q "^$SERIAL"; then
	echo "ERROR: $SERIAL not in fastboot.  Power-cycle into fastboot first" >&2
	echo "       (PECM30: hold Vol- while powering on, or 'adb reboot bootloader')" >&2
	exit 1
fi

echo "== booting $BOOT_IMG =="
fastboot -s "$SERIAL" boot "$BOOT_IMG"

echo "== waiting for the ECM link ($DEVICE_IP) =="
for _ in $(seq 1 60); do
	if ping -c 1 -W 1 "$DEVICE_IP" >/dev/null 2>&1; then
		break
	fi
	sleep 2
done

if ! ping -c 1 -W 1 "$DEVICE_IP" >/dev/null 2>&1; then
	echo "ERROR: no answer from $DEVICE_IP" >&2
	echo "hint: nmcli con up 'Wired connection 1'  (expects 192.168.42.2/24)" >&2
	exit 1
fi

echo "== device shell =="
"$SCRIPT_DIR/pecm30-ncsh.py" --cmd 'uname -a; cat /proc/cmdline'

# Archive the boot log: the Wi-Fi bring-up is only a few dozen lines inside a
# very chatty dmesg, and losing it means another USB round trip.
mkdir -p "$PROJECT_ROOT/reference/notes"
stamp=$(date +%Y%m%d-%H%M%S)
log="$PROJECT_ROOT/reference/notes/pecm30-boot-$stamp.log"
"$SCRIPT_DIR/pecm30-ncsh.py" --cmd 'dmesg' > "$log" 2>&1 || true
echo "== boot log: ${log#$PROJECT_ROOT/} =="
grep -inE 'wlan|wifi|consys|mtk_wmt|EMI|wlanProbe|hifAxi|wiphy' "$log" | tail -n 40 || true

echo "== Wi-Fi state =="
"$SCRIPT_DIR/pecm30-ncsh.py" \
	--cmd 'cat /sys/kernel/debug/mtk_wlan_consys/state 2>&1' \
	--cmd 'ls /sys/class/ieee80211 2>&1; ip -o link show wlan0 2>&1'

if [ "$WIFI" = 1 ]; then
	echo "== driving the Wi-Fi MAC up =="
	"$SCRIPT_DIR/test-pecm30-wlan-m1.py" --power on --transport tcp
fi
