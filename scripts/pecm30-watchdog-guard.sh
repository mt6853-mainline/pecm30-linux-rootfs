#!/bin/bash
# Disarm the bootloader-armed TOPRGU watchdog as soon as SSH is reachable and
# optionally install a persistent systemd keepalive service.
set -euo pipefail

MODE="${1:---install}"
REMOTE_USER="${REMOTE_USER:-alarm}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
IPS="${IPS:-192.0.2.145 192.0.2.111 192.168.42.1}"
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

SSH_BASE=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=2
	  -o IdentitiesOnly=yes -i "$KEY")
SCP_BASE=(scp -q -o StrictHostKeyChecking=no -o IdentitiesOnly=yes -i "$KEY")

target=""
for ip in $IPS; do
	if "${SSH_BASE[@]}" "$REMOTE_USER@$ip" true 2>/dev/null; then
		target="$REMOTE_USER@$ip"
		break
	fi
done
if [ -z "$target" ]; then
	echo "ERROR: no reachable PECM30 SSH endpoint" >&2
	exit 1
fi

# Opening and closing /dev/watchdog with nowayout=0 stops an already-running
# watchdog.  Do this first so a slow service install cannot race the 31s reset.
"${SSH_BASE[@]}" "$target" \
	"sudo -n sh -c 'm=/run/pecm30-watchdog-disarmed; [ -e \"\$m\" ] || { exec 3>/dev/watchdog; printf V >&3; exec 3>&-; touch \"\$m\"; }'" 2>/dev/null || true

if [ "$MODE" = "--disarm-only" ]; then
	echo "watchdog disarmed on $target"
	exit 0
fi

"${SCP_BASE[@]}" "$ROOT/scripts/pecm30-watchdog" \
	"$ROOT/scripts/pecm30-watchdog.service" "$target:/tmp/"
"${SSH_BASE[@]}" "$target" '
	sudo -n install -m 755 /tmp/pecm30-watchdog /usr/local/sbin/pecm30-watchdog &&
	sudo -n install -m 644 /tmp/pecm30-watchdog.service /etc/systemd/system/pecm30-watchdog.service &&
	sudo -n systemctl daemon-reload &&
	sudo -n systemctl unmask pecm30-watchdog.service 2>/dev/null || true
	sudo -n systemctl enable pecm30-watchdog.service &&
	sudo -n systemctl restart pecm30-watchdog.service &&
	sudo -n systemctl --no-pager --full status pecm30-watchdog.service | head -12
'
