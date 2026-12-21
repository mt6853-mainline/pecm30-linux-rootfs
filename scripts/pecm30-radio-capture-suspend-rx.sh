#!/bin/bash
set -euo pipefail
umask 077

BOOT_ID=0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f
BASE=/var/lib/pecm30-radio-suspend-rx-20261210
EVIDENCE=$BASE/$BOOT_ID
PARAMETER=/sys/module/pecm30_md_loader/parameters/at_rx_dump
TIMER=pecm30-radio-suspend-rx-trace-restore-0e02

identity()
{
	test "$(id -u)" = 0 || return 1
	test "$(cat /proc/sys/kernel/random/boot_id)" = "$BOOT_ID" || return 1
	case " $(cat /proc/cmdline) " in
	*' androidboot.serialno=PECM30TEST000001 '*) ;;
	*) return 1 ;;
	esac
}

restore_trace()
{
	identity || return 1
	[ ! -f "$EVIDENCE/restored" ] || return 0
	test "$(cat "$EVIDENCE/original-value")" = 0 || return 1
	if [ -f "$PARAMETER" ]; then
		current=$(cat "$PARAMETER") || return 1
		case "$current" in
		1) printf '0\n' > "$PARAMETER" || return 1 ;;
		0) ;;
		*) return 1 ;;
		esac
		test "$(cat "$PARAMETER")" = 0 || return 1
	fi
	(set -C; : > "$EVIDENCE/restored")
}

case "${1:-}" in
--restore) restore_trace; exit ;;
--execute) ;;
'') printf '%s\n' '{"hardware_access":false,"commands_sent":false}'; exit ;;
*) exit 2 ;;
esac
test "$#" = 1
identity
exec 9>"/var/lib/pecm30-radio-pm-test-20261210/$BOOT_ID/test.lock"
flock -n 9
test "$(cat "$PARAMETER")" = 0
python3 - <<'PY'
import hashlib
import importlib.util
from pathlib import Path
path = Path('/var/lib/pecm30-scp-template-20261210/pm-test.py')
if hashlib.sha256(path.read_bytes()).hexdigest() != '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055':
    raise ValueError('accepted no-data/identity verifier changed')
specification = importlib.util.spec_from_file_location('rx_trace_guard', path)
pm = importlib.util.module_from_spec(specification)
specification.loader.exec_module(pm)
pm.Hardware().snapshot()
PY
mkdir -m 700 "$EVIDENCE"
printf '0\n' > "$EVIDENCE/original-value"
cat /proc/uptime > "$EVIDENCE/uptime-before"

finish_capture()
{
	result=$?
	trap - EXIT
	if ! restore_trace; then result=1; fi
	if [ -f "$EVIDENCE/restored" ]; then systemctl stop "$TIMER.timer" || result=1; fi
	dmesg > "$EVIDENCE/dmesg-after.log" || result=1
	cat /proc/uptime > "$EVIDENCE/uptime-after" || result=1
	printf '%s\n' "$result" > "$EVIDENCE/exit-status"
	exit "$result"
}
trap finish_capture EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP
systemd-run --unit="$TIMER" --on-active=150s --timer-property=AccuracySec=1s "$0" --restore
printf '1\n' > "$PARAMETER"
test "$(cat "$PARAMETER")" = 1
python3 "$BASE/suspend-once.py" --execute --boot="$BOOT_ID"
