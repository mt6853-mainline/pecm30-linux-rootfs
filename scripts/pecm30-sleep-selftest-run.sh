#!/bin/bash
# Host-side staged suspend self-test for PECM30.
#
#   scripts/pecm30-sleep-selftest-run.sh [--final [seconds]]
#
# First runs mem suspend with /sys/power/pm_test=devices/platform/processors/core.
# Those stages stop before deep sleep, but callbacks and CPU hotplug may hang.
# With --final it then asks for a real deep suspend and waits
# for the RTC alarm to bring Wi-Fi/SSH back.
set -euo pipefail

FINAL=0
FINAL_SECONDS=25
FREEZE_SECONDS="${FREEZE_SECONDS:-20}"
SKIP_FREEZE="${SKIP_FREEZE:-1}"
if [ "$#" -gt 2 ] || { [ -n "${1:-}" ] && [ "${1:-}" != --final ]; }; then
	echo "usage: $0 [--final [seconds]]" >&2
	exit 2
fi
if [ "${1:-}" = "--final" ]; then
	FINAL=1
	FINAL_SECONDS="${2:-25}"
fi
if ! [[ "$FINAL_SECONDS" =~ ^[1-9][0-9]{0,3}$ ]] || [ "$FINAL_SECONDS" -gt 3600 ]; then
	echo "ERROR: final sleep duration must be 1..3600 seconds" >&2
	exit 2
fi
if ! [[ "$FREEZE_SECONDS" =~ ^[1-9][0-9]{0,3}$ ]] || [ "$FREEZE_SECONDS" -gt 3600 ]; then
	echo "ERROR: freeze duration must be 1..3600 seconds" >&2
	exit 2
fi

DEVICE_IP="${DEVICE_IP:-}"
SERIAL="${SERIAL:-PECM30TEST000001}"
if ! [[ "$SERIAL" =~ ^[A-Za-z0-9_-]+$ ]]; then
	echo "ERROR: invalid target serial" >&2
	exit 2
fi
REMOTE_USER="${REMOTE_USER:-alarm}"
KEY="${KEY:-$HOME/.ssh/id_ed25519}"
IPS="${IPS:-192.0.2.159 192.168.42.1}"
ROOT="${PROJECT_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}"
STAMP="$(date +%Y%m%d-%H%M%S)-$$"
OUTDIR="$ROOT/artifacts/pecm30-sleep-selftest-$STAMP"
mkdir -p "$OUTDIR"

SSH_BASE=(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=3
          -o IdentitiesOnly=yes -i "$KEY")

verify_target() {
	"${SSH_BASE[@]}" "$REMOTE_USER@$1" "sh -s -- '$SERIAL'" <<'PECM30_IDENTITY'
set -eu
tr '\000' '\n' </sys/firmware/devicetree/base/compatible | grep -qx 'oppo,pecm30'
actual=""
for node in /sys/firmware/devicetree/base/firmware/android/serialno \
    /sys/firmware/devicetree/base/chosen/serialno \
    /sys/firmware/devicetree/base/serial-number; do
    [ -r "$node" ] || continue
    actual=$(tr -d '\000' <"$node")
    [ -z "$actual" ] || break
done
if [ -z "$actual" ]; then
    for token in $(cat /proc/cmdline); do
        case "$token" in
            androidboot.serialno=*|oplusboot.serialno=*) actual=${token#*=}; break ;;
        esac
    done
fi
[ "$actual" = "$1" ]
PECM30_IDENTITY
}

if [ -z "$DEVICE_IP" ]; then
	for ip in $IPS; do
		if verify_target "$ip" 2>/dev/null; then
			DEVICE_IP="$ip"
			break
		fi
	done
fi
if [ -z "$DEVICE_IP" ]; then
	echo "ERROR: no reachable rootfs SSH endpoint in: $IPS" >&2
	exit 1
fi
if ! verify_target "$DEVICE_IP"; then
	echo "ERROR: endpoint is not PECM30 serial $SERIAL; refusing upload or sleep" >&2
	exit 4
fi
echo "using $REMOTE_USER@$DEVICE_IP"

SSH=("${SSH_BASE[@]}" "$REMOTE_USER@$DEVICE_IP")
SCP=(scp -q -o StrictHostKeyChecking=no -o IdentitiesOnly=yes -i "$KEY")

echo "== upload device script =="
"${SCP[@]}" "$ROOT/scripts/pecm30-wifi-resume-device.sh" \
	"$REMOTE_USER@$DEVICE_IP:/tmp/pecm30-wifi-resume-device.sh"

wait_for_log() {
	local remote_log="$1" timeout="${2:-120}" offline="${3:-0}"
	local deadline=$((SECONDS + timeout)) failures=0
	local offline_until=$((SECONDS + offline))
	while [ "$SECONDS" -lt "$deadline" ]; do
		if "${SSH[@]}" \
			"grep -q 'RESULT: done' '$remote_log' 2>/dev/null"; then
			return 0
		elif [ "$?" -eq 255 ]; then
			failures=$((failures + 1))
			if [ "$failures" -ge 3 ] && [ "$SECONDS" -ge "$offline_until" ]; then
				echo "ERROR: device lost during $remote_log" >&2
				return 1
			fi
		else
			failures=0
		fi
		sleep 2
	done
	return 1
}

run_mode() {
	local name="$1" mode="$2" seconds="$3"
	local log="/var/log/pecm30-sleep-$STAMP-$name.log"
	local timeout=150 offline=0
	case "$mode" in
	pmtest:*) offline=60 ;;
	freeze|mem) timeout=$((seconds + 120)); offline=$((seconds + 60)) ;;
	esac
	echo "== $name ($mode ${seconds}s) =="
	"${SSH[@]}" "chmod +x /tmp/pecm30-wifi-resume-device.sh && \
		sudo -n env LOG='$log' nohup /tmp/pecm30-wifi-resume-device.sh \
		'$mode' '$seconds' >/tmp/pecm30-sleep-$name.out 2>&1 & echo started"
	if wait_for_log "$log" "$timeout" "$offline"; then
		"${SCP[@]}" "$REMOTE_USER@$DEVICE_IP:$log" "$OUTDIR/$name.log"
		if ! grep -qx 'RESULT: RUN EXIT 0' "$OUTDIR/$name.log"; then
			echo "ERROR: $name failed or state restoration did not finish successfully" >&2
			return 1
		fi
		grep -E 'RESULT:|PM:|Wakeup|active wakeup|last active|Triggering wakeup|suspend entry|suspend exit' \
			"$OUTDIR/$name.log" | tail -25 || true
	else
		echo "ERROR: $name did not report done; collecting partial log" >&2
		"${SCP[@]}" "$REMOTE_USER@$DEVICE_IP:$log" "$OUTDIR/$name.log" || true
		return 1
	fi
}

run_mode preflight preflight 0
if ! grep -q '^RESULT: POWER PASS' "$OUTDIR/preflight.log"; then
	echo "ERROR: power-supply preflight did not pass; refusing to enter suspend" >&2
	exit 3
fi
if ! grep -q '^RESULT: DEEP PASS' "$OUTDIR/preflight.log"; then
	echo "ERROR: deep suspend is not available; refusing to run mem tests" >&2
	exit 3
fi

run_mode rtcalarm rtcalarm 0
if grep -q 'RESULT: RTC ALARM PASS' "$OUTDIR/rtcalarm.log"; then
	RTC_ALARM_OK=1
else
	RTC_ALARM_OK=0
	echo "WARN: RTC alarm self-test did not pass; deep suspend will be skipped" >&2
fi

for stage in devices platform processors core; do
	run_mode "$stage" "pmtest:$stage" 8
	if ! grep -q "^RESULT: PM TEST $stage PASS:" "$OUTDIR/$stage.log"; then
		echo "ERROR: pm_test=$stage did not pass; stopping staged tests" >&2
		exit 3
	fi
done

if [ "$SKIP_FREEZE" -eq 0 ] && [ "$RTC_ALARM_OK" -eq 1 ]; then
	run_mode freeze freeze "$FREEZE_SECONDS"
	if ! grep -q '^RESULT: SUSPEND freeze PASS:' "$OUTDIR/freeze.log"; then
		echo "ERROR: freeze was not verified; refusing deep suspend" >&2
		exit 3
	fi
elif [ "$SKIP_FREEZE" -eq 0 ]; then
	echo "WARN: skipping freeze until the RTC alarm self-test passes" >&2
fi

echo "== staged self-test results: $OUTDIR =="
if [ -x "$ROOT/scripts/pecm30-sleep-summary.py" ]; then
	python3 "$ROOT/scripts/pecm30-sleep-summary.py" "$OUTDIR"/*.log || true
fi

if [ "$FINAL" -eq 1 ]; then
	if [ "$RTC_ALARM_OK" -ne 1 ]; then
		echo "ERROR: refusing real deep suspend until the RTC alarm self-test passes" >&2
		exit 3
	fi
	run_mode mem mem "$FINAL_SECONDS"
	if ! grep -q '^RESULT: SUSPEND mem PASS:' "$OUTDIR/mem.log"; then
		echo "ERROR: deep suspend was not verified; SSH availability alone is not a pass" >&2
		exit 3
	fi
	"${SSH[@]}" "sudo -n dmesg" >"$OUTDIR/mem.dmesg" 2>/dev/null || true
fi
