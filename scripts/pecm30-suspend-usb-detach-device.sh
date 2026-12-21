#!/bin/bash
# Run on the PECM30 rootfs as root.  Suspend with the USB gadget detached so
# mtu3 cannot block system suspend while the cable is still connected.  The
# gadget is rebound after resume.  This never changes USB data/power roles.
set -u

MODE="${1:-freeze}"
SECONDS_TO_SLEEP="${2:-20}"
LOG="/var/log/pecm30-suspend-usb-detach.log"
GADGET_DIR="$(find /sys/kernel/config/usb_gadget -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -n1)"
UDC_NAME="$(ls /sys/class/udc 2>/dev/null | head -n1)"

snapshot() {
	local tag="$1"
	{
		echo "===== $tag $(date -Is) ====="
		echo "--- uptime ---"; uptime
		echo "--- suspend stats ---"; cat /sys/kernel/debug/suspend_stats 2>&1
		echo "--- wakeup sources ---"; cat /sys/kernel/debug/wakeup_sources 2>&1 | tail -40
		echo "--- pm debug messages ---"; cat /sys/power/pm_debug_messages 2>&1
		echo "--- consys ---"; cat /sys/kernel/debug/mtk_wlan_consys/state 2>&1
		echo "--- udc ---"; cat "/sys/class/udc/$UDC_NAME/state" 2>&1; cat "$GADGET_DIR/UDC" 2>&1
		echo "--- links ---"; ip -o -4 addr show 2>&1
		echo "--- routes ---"; ip route 2>&1
		echo "--- pm dmesg ---"; dmesg | grep -iE 'PM:|suspend|resume|mtu3|wlan|wifi|consys|rtc|Triggering wakeup|Wakeup pending' | tail -140
		echo
	} >>"$LOG" 2>&1
}

: >"$LOG"
snapshot "BEFORE"
if [ -e /sys/power/pm_debug_messages ]; then
	echo 1 >/sys/power/pm_debug_messages 2>>"$LOG" || true
fi
echo "--- detaching gadget $GADGET_DIR from $UDC_NAME ---" >>"$LOG"
if [ -n "$GADGET_DIR" ] && [ -n "$UDC_NAME" ]; then
	echo '' >"$GADGET_DIR/UDC" 2>>"$LOG" || true
fi
sleep 2
sync
START_EPOCH="$(date +%s)"

rtcwake -m "$MODE" -s "$SECONDS_TO_SLEEP" >>"$LOG" 2>&1
RC=$?
END_EPOCH="$(date +%s)"
ELAPSED=$((END_EPOCH - START_EPOCH))
sleep 3

if [ -n "$GADGET_DIR" ] && [ -n "$UDC_NAME" ]; then
	echo "--- rebinding gadget $GADGET_DIR to $UDC_NAME (rc=$RC) ---" >>"$LOG"
	echo "$UDC_NAME" >"$GADGET_DIR/UDC" 2>>"$LOG" || true
fi
sleep 2

snapshot "AFTER (rtcwake rc=$RC)"
echo "RESULT: wall elapsed ${ELAPSED}s (requested ${SECONDS_TO_SLEEP}s)" >>"$LOG"
if [ "$RC" -eq 0 ] && [ "$ELAPSED" -lt $((SECONDS_TO_SLEEP - 3)) ]; then
	echo "RESULT: EARLY WAKE" >>"$LOG"
fi
GATEWAY="$(ip route 2>/dev/null | awk '/^default/ {print $3; exit}')"
if [ -n "$GATEWAY" ] && ping -c 1 -W 3 "$GATEWAY" >/dev/null 2>&1; then
	echo "RESULT: network alive via $GATEWAY" >>"$LOG"
else
	echo "RESULT: network DEAD" >>"$LOG"
fi
echo "RESULT: done" >>"$LOG"
sync
