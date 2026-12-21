#!/bin/bash
set -euo pipefail
umask 077

BOOT_ID=5521dcea-a22d-451d-85cf-b0f0ea8f848a
BASE=/var/lib/pecm30-creg-state-20261210
EVIDENCE=$BASE/MM-init-wire-network-state-only-$BOOT_ID
PARAMETERS=/sys/module/pecm30_md_loader/parameters
PARAMETER=$PARAMETERS/at_rx_dump
TIMER=pecm30-creg-init-rx-restore-5521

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
		test "$(cat "$PARAMETERS/resource_generation")" = 2 || return 1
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
'') printf '%s\n' '{"hardware_access":false,"commands_sent":false,"sleep_requested":false}'; exit ;;
*) exit 2 ;;
esac
test "$#" = 1
identity
exec 9>"/var/lib/pecm30-radio-pm-test-20261210/$BOOT_ID/test.lock"
flock -n 9
test "$(cat "$PARAMETER")" = 0
before=$(python3 - <<'PY'
import hashlib
import importlib.util
import json
from pathlib import Path

path = Path('/var/lib/pecm30-creg-state-20261210/observe-tools-v2/pecm30-creg-network-live.py')
if hashlib.sha256(path.read_bytes()).hexdigest() != 'df36cc9e804928af18a368b79de83e72e3af4faa30c5d8e824efc4360874e323':
    raise ValueError('accepted observer guard changed')
specification = importlib.util.spec_from_file_location('creg_state_rx_guard', path)
factory = importlib.util.module_from_spec(specification)
specification.loader.exec_module(factory)
core, device, pm, hardware = factory.hardware()
print(json.dumps(hardware.snapshot(), indent=2, sort_keys=True))
PY
)
mkdir -m 700 "$EVIDENCE"
printf '%s\n' "$before" > "$EVIDENCE/before.json"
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
systemd-run --unit="$TIMER" --on-active=90s --timer-property=AccuracySec=1s /usr/bin/bash "$0" --restore
printf '1\n' > "$PARAMETER"
test "$(cat "$PARAMETER")" = 1
printf '%s\n' 'Only ModemManager is restarted; MD/SCP/MUX stay live.' > "$EVIDENCE/MM-restart-attempt"
test "$(systemctl show pecm30-gsm-mux -p MainPID --value)" = 21362
timeout 35 systemctl restart ModemManager.service
test "$(systemctl show pecm30-gsm-mux -p MainPID --value)" = 21362
sleep 20
