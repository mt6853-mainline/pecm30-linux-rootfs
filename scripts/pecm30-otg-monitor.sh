#!/bin/bash
#
# Observe a physical Type-C role change without writing the role switch.
#
# Before running, keep the device awake:
#   systemd-inhibit --what=idle:sleep --why=otg-test sleep infinity &
# Otherwise an idle suspend can silently swallow the replug events.
#
set -euo pipefail

PROJECT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
HOST=${DEVICE_HOST:-192.0.2.145}
USER=${DEVICE_USER:-alarm}
SSH_KEY=${SSH_KEY:-$HOME/.ssh/id_ed25519}
TIMEOUT=${TIMEOUT:-120}
ROLE_SWITCH=/sys/class/usb_role/11201000.usb-role-switch/role
OUT=${OUT:-$PROJECT/artifacts/otg-$(date +%Y%m%d-%H%M%S)}

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=3 -o StrictHostKeyChecking=no
	-o IdentitiesOnly=yes -i "$SSH_KEY" "$USER@$HOST")

remote() {
	"${SSH[@]}" "$@"
}

capture() {
	local label=$1
	{
		echo "== $label =="
		date -Is
		echo "-- role --"
		remote "cat $ROLE_SWITCH 2>&1"
		echo "-- typec --"
		remote 'for f in /sys/class/typec/port0/data_role /sys/class/typec/port0/power_role /sys/class/typec/port0/port_type; do printf "%s: " "$f"; cat "$f" 2>&1; done'
		echo "-- usb tree --"
		remote 'lsusb 2>&1; lsusb -t 2>&1; cat /sys/bus/usb/devices/usb1/maxchild 2>&1'
		echo "-- xhci port --"
		remote 'sudo cat /sys/kernel/debug/usb/xhci/11200000.usb/ports/port01/portsc 2>&1'
		echo "-- tcpc irq and alert --"
		# MT6360 TCPC lives at I2C 0x4e; 0x34 is the PMU/charger block.
		remote 'grep -E "mt-eint +9 |mt6360-tcpc" /proc/interrupts 2>&1; for r in 0x10 0x12 0x1a 0x1d 0x1e; do printf "%s=" "$r"; sudo i2cget -f -y 5 0x4e "$r" w 2>&1; done'
		echo "-- regulators --"
		remote 'sudo grep -E "usb-otg-vbus|vusb33" /sys/kernel/debug/regulator/regulator_summary 2>&1 || true'
		echo "-- wakeup --"
		remote 'for d in /sys/class/typec/port0 /sys/class/usb_role/11201000.usb-role-switch; do printf "%s wakeup=" "$d"; cat "$d/power/wakeup" 2>/dev/null || echo n/a; done'
		echo "-- tcpm log --"
		remote 'sudo dd if=/sys/kernel/debug/usb/tcpm-mt6360-tcpc.6.auto/log bs=1 count=40000 status=none 2>&1'
		echo "-- dmesg --"
		remote 'sudo dmesg | grep -Ei "usb|mtu3|xhci|tcpci|typec|otg" | tail -120'
		echo
	} >"$OUT/$label.txt" 2>&1
}

mkdir -p "$OUT"
initial=$(remote "cat $ROLE_SWITCH")
printf 'initial role: %s\ntimeout: %ss\noutput: %s\n' "$initial" "$TIMEOUT" "$OUT"
capture 00-before

deadline=$((SECONDS + TIMEOUT))
changed=0
while ((SECONDS < deadline)); do
	role=$(remote "cat $ROLE_SWITCH" 2>/dev/null || true)
	if [[ -n "$role" && "$role" != "$initial" ]]; then
		printf 'role changed: %s -> %s\n' "$initial" "$role"
		changed=1
		break
	fi
	sleep 1
done

if ((changed)); then
	sleep 5
	capture 01-after-change
	changed_at=$(date +%s)
	while ((SECONDS < changed_at + 20)); do
		role=$(remote "cat $ROLE_SWITCH" 2>/dev/null || true)
		printf 'settled role: %s\n' "$role"
		if [[ "$role" == "host" ]]; then
			capture 02-host-ready
			break
		fi
		if [[ "$role" != "none" ]]; then
			sleep 3
		fi
	done
else
	printf 'no role change observed\n'
fi

capture 99-final
printf 'saved captures under %s\n' "$OUT"
