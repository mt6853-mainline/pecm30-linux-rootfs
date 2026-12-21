#!/bin/bash
# Host-side driver for one PECM30 suspend/resume cycle over WLAN SSH.
#
#   scripts/pecm30-wifi-resume-run.sh [freeze|mem] [seconds]
#
# Requires the rootfs to be up and reachable as $REMOTE_USER@$DEVICE_IP.  The
# device-side script survives the SSH drop (detached), keeps a dmesg stream in
# /var/log/pecm30-wifi-resume.log and, if the network is still alive, this
# wrapper pulls the log back to artifacts/.
set -euo pipefail

MODE="${1:-freeze}"
SECONDS_TO_SLEEP="${2:-20}"
DEVICE_IP="${DEVICE_IP:-192.0.2.145}"
REMOTE_USER="${REMOTE_USER:-alarm}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
ROOT="${PROJECT_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}"
STAMP="$(date +%Y%m%d-%H%M%S)"
HOSTLOG="$ROOT/artifacts/pecm30-wifi-resume-$STAMP.log"

SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=5
     -o IdentitiesOnly=yes -i "$KEY" "$REMOTE_USER@$DEVICE_IP")

if ! "${SSH[@]}" true; then
	echo "ERROR: cannot SSH to $REMOTE_USER@$DEVICE_IP" >&2
	exit 1
fi

echo "== upload device script =="
scp -q -o StrictHostKeyChecking=no -o IdentitiesOnly=yes -i "$KEY" \
	"$ROOT/scripts/pecm30-wifi-resume-device.sh" \
	"$REMOTE_USER@$DEVICE_IP:/tmp/pecm30-wifi-resume-device.sh"

echo "== start detached ${MODE} ${SECONDS_TO_SLEEP}s cycle =="
"${SSH[@]}" "chmod +x /tmp/pecm30-wifi-resume-device.sh && \
	sudo -n nohup /tmp/pecm30-wifi-resume-device.sh '$MODE' '$SECONDS_TO_SLEEP' \
	>/tmp/pecm30-wifi-resume.out 2>&1 & echo started"

echo "== wait for the SSH link to drop (suspend) =="
for _ in $(seq 1 30); do
	if ! "${SSH[@]}" -o ConnectTimeout=2 true >/dev/null 2>&1; then
		echo "link dropped"
		break
	fi
	sleep 1
done

echo "== wait for resume / SSH to come back =="
DEADLINE=$((SECONDS + SECONDS_TO_SLEEP + 90))
while [ "$SECONDS" -lt "$DEADLINE" ]; do
	if "${SSH[@]}" -o ConnectTimeout=3 true >/dev/null 2>&1; then
		echo "SSH is back"
		break
	fi
	sleep 3
done

if "${SSH[@]}" -o ConnectTimeout=3 true >/dev/null 2>&1; then
	echo "== collecting log =="
	scp -q -o StrictHostKeyChecking=no -o IdentitiesOnly=yes -i "$KEY" \
		"$REMOTE_USER@$DEVICE_IP:/var/log/pecm30-wifi-resume.log" "$HOSTLOG" || true
	"${SSH[@]}" "sudo -n dmesg" >"$HOSTLOG.dmesg" 2>/dev/null || true
	echo "log: $HOSTLOG"
	tail -n 60 "$HOSTLOG" || true
else
	echo "ERROR: SSH did not return; Wi-Fi did not survive $MODE" >&2
	echo "hint: reboot to fastboot and read /var/log/pecm30-wifi-resume.log" >&2
	echo "      from the 'linux' partition via the initramfs shell." >&2
	exit 2
fi
