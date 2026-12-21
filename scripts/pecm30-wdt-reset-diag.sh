#!/bin/bash
# Capture TOPRGU state and dmesg across the ~31-second RAM-boot reset.
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${1:-$ROOT/artifacts/boot-rootfs-desktop-powersupply6-wdt-sysfs-multiuser-20261127.img}"
SERIAL="${SERIAL:-PECM30TEST000001}"
REMOTE_USER="${REMOTE_USER:-alarm}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
IP="${IP:-192.0.2.145}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUTDIR="$ROOT/artifacts/pecm30-wdt-reset-diag-$STAMP"
mkdir -p "$OUTDIR"

SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=1
     -o ServerAliveInterval=1 -o ServerAliveCountMax=2
     -o IdentitiesOnly=yes -i "$KEY" "$REMOTE_USER@$IP")

for _ in $(seq 1 900); do
	fastboot devices 2>/dev/null | grep -q "^$SERIAL" && break
	sleep 1
done
fastboot devices 2>/dev/null | grep -q "^$SERIAL" || {
	echo "ERROR: fastboot $SERIAL not found" >&2
	exit 1
}
fastboot -s "$SERIAL" boot "$IMAGE" || exit 1

for i in $(seq 1 120); do
	if "${SSH[@]}" true 2>/dev/null; then
		echo "SSH up after ${i}s"
		break
	fi
	sleep 1
done
"${SSH[@]}" true 2>/dev/null || {
	echo "ERROR: SSH did not come up" >&2
	exit 2
}

"${SSH[@]}" 'cat /proc/cmdline; systemctl is-enabled pecm30-watchdog.service 2>&1; systemctl is-active pecm30-watchdog.service 2>&1' \
	>"$OUTDIR/boot-state.txt" 2>&1
watchdog_state() {
	"${SSH[@]}" 'sudo -n sh -c '\''for a in identity state status timeleft timeout nowayout bootstatus; do printf "%s=" "$a"; cat "/sys/class/watchdog/watchdog0/$a" 2>&1; done'\'''
}
watchdog_state | tee "$OUTDIR/watchdog.log"
"${SSH[@]}" 'sudo -n sh -c '\''m=/run/pecm30-watchdog-disarmed; [ -e "$m" ] || { exec 3>/dev/watchdog; printf V >&3; exec 3>&-; touch "$m"; }'\''; echo disarm-rc=$?' | tee -a "$OUTDIR/watchdog.log"
sleep 1
watchdog_state | tee -a "$OUTDIR/watchdog.log"

timeout 60 "${SSH[@]}" 'sudo -n stdbuf -oL dmesg -w' >"$OUTDIR/dmesg.live" 2>&1 &
DMESG_PID=$!
for i in $(seq 1 45); do
	if ! out=$("${SSH[@]}" 'sudo -n sh -c '\''for a in state timeleft status; do printf "%s=" "$a"; cat "/sys/class/watchdog/watchdog0/$a" 2>&1; done'\''; uptime' 2>/dev/null); then
		echo "LOST_AT=${i}s" | tee -a "$OUTDIR/regs.log"
		break
	fi
	printf '[%02ds] %s\n' "$i" "$(echo "$out" | tr '\n' ' ')" | tee -a "$OUTDIR/watchdog.log"
	sleep 1
done
kill "$DMESG_PID" 2>/dev/null || true
wait "$DMESG_PID" 2>/dev/null || true
echo "captured $OUTDIR"
