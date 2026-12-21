#!/bin/bash
# Fetch the ramoops/PSTORE records from a booted PECM30 rootfs.  These survive
# a forced reboot after a failed deep-suspend attempt, unlike /var/log.
set -euo pipefail

REMOTE_USER="${REMOTE_USER:-alarm}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
IPS="${IPS:-192.0.2.145 192.0.2.111 192.168.42.1}"
ROOT="${PROJECT_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUTDIR="$ROOT/artifacts/pecm30-pstore-$STAMP"

DEVICE_IP="${DEVICE_IP:-}"
if [ -z "$DEVICE_IP" ]; then
	for ip in $IPS; do
		if ssh -o BatchMode=yes -o StrictHostKeyChecking=no \
			-o ConnectTimeout=3 -o IdentitiesOnly=yes -i "$KEY" \
			"$REMOTE_USER@$ip" true 2>/dev/null; then
			DEVICE_IP="$ip"
			break
		fi
	done
fi
if [ -z "$DEVICE_IP" ]; then
	echo "ERROR: no reachable rootfs SSH endpoint in: $IPS" >&2
	exit 1
fi

SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=5
     -o IdentitiesOnly=yes -i "$KEY" "$REMOTE_USER@$DEVICE_IP")
mkdir -p "$OUTDIR"
result=0
if ! "${SSH[@]}" 'sudo -n sh -c "
	mkdir -p /sys/fs/pstore
	mountpoint -q /sys/fs/pstore || mount -t pstore pstore /sys/fs/pstore 2>/dev/null || true
	find /sys/fs/pstore -maxdepth 1 -type f -printf \"%f %s bytes\\n\"
"' >"$OUTDIR/index.txt" 2>"$OUTDIR/live-errors.log"; then
	echo "WARNING: live PSTORE index failed; see live-errors.log" >&2
	result=1
fi
cat "$OUTDIR/index.txt"

if files="$("${SSH[@]}" 'sudo -n find /sys/fs/pstore -maxdepth 1 -type f -printf "%f\n"' 2>>"$OUTDIR/live-errors.log")"; then
	files="${files//$'\r'/}"
	if [ -z "$files" ]; then
		echo "No live PSTORE records; checking systemd's archive." | tee -a "$OUTDIR/index.txt"
	else
		while IFS= read -r name; do
			if [[ ! $name =~ ^[[:alnum:]_.-]+$ || $name == . || $name == .. ]]; then
				echo "WARNING: refusing unexpected PSTORE filename: $name" >&2
				result=1
				continue
			fi
			if "${SSH[@]}" "sudo -n cat '/sys/fs/pstore/$name'" >"$OUTDIR/$name.partial" 2>>"$OUTDIR/live-errors.log"; then
				mv -- "$OUTDIR/$name.partial" "$OUTDIR/$name"
			else
				echo "WARNING: could not copy live record $name; checking archive too" >&2
				result=1
			fi
		done <<<"$files"
	fi
else
	echo "WARNING: live PSTORE listing failed; checking archive too" >&2
	result=1
fi

if "${SSH[@]}" 'sudo -n sh -c '\''
	if [ -d /var/lib/systemd/pstore ]; then
		find /var/lib/systemd/pstore -type f -printf "%P %s bytes\n"
	fi
'\''' >"$OUTDIR/archived-index.txt" 2>"$OUTDIR/archived-errors.log"; then
	cat "$OUTDIR/archived-index.txt"
	if [ -s "$OUTDIR/archived-index.txt" ]; then
		if "${SSH[@]}" 'sudo -n tar -C /var/lib/systemd/pstore -cf - .' >"$OUTDIR/systemd-pstore.tar.partial" 2>>"$OUTDIR/archived-errors.log"; then
			mv -- "$OUTDIR/systemd-pstore.tar.partial" "$OUTDIR/systemd-pstore.tar"
		else
			echo "WARNING: systemd PSTORE archive transfer failed; partial file retained" >&2
			result=1
		fi
	else
		echo "No archived PSTORE records. An empty live directory alone does not establish boot progress." | tee -a "$OUTDIR/index.txt"
	fi
else
	echo "WARNING: systemd PSTORE archive index failed; see archived-errors.log" >&2
	result=1
fi

if [ "$result" -ne 0 ]; then
	echo "PSTORE collection incomplete; available evidence retained in $OUTDIR" >&2
	exit "$result"
fi
echo "PSTORE collection completed in $OUTDIR"
