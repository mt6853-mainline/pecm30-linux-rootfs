#!/bin/bash
# Wait for the fixed PECM30 serial in fastboot, ephemerally boot an image, then
# wait for the rootfs SSH endpoint to come back.
#
#   scripts/pecm30-boot-wait.sh [image] [timeout-seconds]
#
# It never flashes a partition and never changes USB roles.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SERIAL="${SERIAL:-PECM30TEST000001}"
IMAGE="${1:-$ROOT/artifacts/boot-rootfs-desktop-powersupply6-vcn33-20261127.img}"
TIMEOUT="${2:-900}"
BOOT_CMDLINE="${BOOT_CMDLINE:-}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
REMOTE_USER="${REMOTE_USER:-alarm}"
IPS="${IPS:-192.0.2.145 192.0.2.111 192.168.42.1}"
WATCHDOG_GUARD="${WATCHDOG_GUARD:-1}"

if [ ! -f "$IMAGE" ]; then
	echo "ERROR: image not found: $IMAGE" >&2
	exit 1
fi

echo "== waiting for fastboot $SERIAL (up to ${TIMEOUT}s) =="
BOOTED=0
deadline=$((SECONDS + TIMEOUT))
while [ "$SECONDS" -lt "$deadline" ]; do
	if fastboot devices 2>/dev/null | grep -q "^$SERIAL"; then
		echo "== fastboot found, booting $(basename "$IMAGE") =="
		boot_args=(-s "$SERIAL")
		[ -z "$BOOT_CMDLINE" ] || boot_args+=(--cmdline "$BOOT_CMDLINE")
		if fastboot "${boot_args[@]}" boot "$IMAGE"; then
			BOOTED=1
			break
		fi
		echo "boot command failed, retrying"
	fi
	sleep 2
done

if [ "$BOOTED" -ne 1 ]; then
	echo "ERROR: $SERIAL never appeared in fastboot" >&2
	exit 1
fi

echo "== waiting for rootfs SSH =="
deadline=$((SECONDS + 240))
while [ "$SECONDS" -lt "$deadline" ]; do
	for ip in $IPS; do
		# The disarm runs in the same SSH connection as the reachability
		# probe: the bootloader-armed watchdog only leaves a few seconds
		# between sshd accepting connections and the 31s hardware reset.
		if out="$(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=1 \
			-o IdentitiesOnly=yes -i "$KEY" "$REMOTE_USER@$ip" \
			"sudo -n sh -c 'm=/run/pecm30-watchdog-disarmed; [ -e \"\$m\" ] || { exec 3>/dev/watchdog; printf V >&3; exec 3>&-; touch \"\$m\"; }' >/dev/null 2>&1 || true; echo PECM30_SSH_UP" \
			2>/dev/null)" && [ "$out" = "PECM30_SSH_UP" ]; then
			echo "SSH up at $REMOTE_USER@$ip"
			ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=2 \
				-o IdentitiesOnly=yes -i "$KEY" "$REMOTE_USER@$ip" \
				'sudo -n sh -c '\''for w in /sys/class/watchdog/watchdog*; do [ -e "$w" ] || continue; echo "== $w =="; for a in identity state status timeleft timeout nowayout; do [ -r "$w/$a" ] && printf "%s=" "$a" && cat "$w/$a"; done; done'\''; ls -l /dev/watchdog* 2>/dev/null' \
				2>/dev/null || true
			if [ "$WATCHDOG_GUARD" != 0 ]; then
				if IPS="$ip" "$ROOT/scripts/pecm30-watchdog-guard.sh" --install; then
					echo "watchdog keepalive installed on $REMOTE_USER@$ip"
				else
					echo "WARN: watchdog disarmed, but keepalive install failed" >&2
				fi
			fi
			exit 0
		fi
	done
	sleep 0.5
done

echo "ERROR: rootfs SSH did not come back" >&2
exit 2
