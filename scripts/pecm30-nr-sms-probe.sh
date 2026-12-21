#!/bin/bash
set -euo pipefail
umask 077

expected_boot=cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7
base=/var/lib/pecm30-nr-sms-20261210/query-v1
mask=/run/systemd/system/ModemManager.service
timer=pecm30-nr-sms-query-restore-v1
helper=/usr/local/lib/pecm30-cellular-mm/pecm30-modem-at.py
queries=(AT 'AT+C5GUSMS=?' 'AT+C5GUSMS?' 'AT+C5GSMS?' 'AT+CIREG?' 'AT+CSMS?' 'AT+CNMI?' 'AT+CPMS?' 'AT+CREG?' 'AT+CGREG?' 'AT+CEREG?' 'AT+CGATT?' 'AT+CEER')

if [[ $# == 0 ]]; then
    printf 'Read-only SMS queries on DLCI5, only after native MM lease restoration; no SMS, RF, RAT or NAS setter.\n'
    printf '%s\n' "${queries[@]}"
    exit 0
fi
[[ $# == 2 && $2 == "$expected_boot" ]]
restore_action=--restore
worker_options=()
case "$1" in
    --execute|--restore) ;;
    --request-nas|--restore-request)
        base=/var/lib/pecm30-nr-sms-20261210/request-v1
        timer=pecm30-nr-sms-request-restore-v1
        restore_action=--restore-request
        ;;
    --read-after-request|--restore-after)
        base=/var/lib/pecm30-nr-sms-20261210/after-request-v1
        timer=pecm30-nr-sms-after-restore-v1
        restore_action=--restore-after
        ;;
    --read-ims|--restore-ims)
        base=/var/lib/pecm30-nr-sms-20261210/ims-read-v1
        timer=pecm30-nr-sms-ims-read-restore-v1
        restore_action=--restore-ims
        queries=(AT 'AT+EIMS?' 'AT+EIMS=?' 'AT+EIMSCFG?' 'AT+EIMSCFG=?' 'AT+CIREG?' 'AT+CIREG=?' 'AT+CGACT?' 'AT+CGDCONT?')
        ;;
    --ims-register|--restore-registration)
        base=/var/lib/pecm30-nr-sms-20261210/ims-register-v1
        timer=pecm30-nr-sms-ims-register-restore-v1
        restore_action=--restore-registration
        ;;
    --read-ims-prerequisites|--restore-prerequisites)
        base=/var/lib/pecm30-ims-registration-20261211/read-v1
        timer=pecm30-ims-prerequisites-restore-v1
        restore_action=--restore-prerequisites
        ;;
    --ims-off-baseline|--restore-off-baseline)
        base=/var/lib/pecm30-ims-registration-20261211/off-v1
        timer=pecm30-ims-off-baseline-restore-v1
        restore_action=--restore-off-baseline
        worker_options=(--off-baseline)
        ;;
    *) exit 1 ;;
esac
if [[ $1 == --request-nas ]]; then
    queries+=('AT+C5GUSMS=0,0' 'AT+C5GUSMS?' 'AT+CIREG?')
fi
grep -Eq '(^| )androidboot.serialno=PECM30TEST000001( |$)' /proc/cmdline
[[ $(cat /proc/sys/kernel/random/boot_id) == "$expected_boot" && $(id -u) == 0 ]]

restore() {
    [[ -f $base/probe-started ]] || return 0
    [[ ! -e $base/ims-configuration-intent || -f $base/ims-off-confirmed ]] || return 1
    if [[ -e $mask || -L $mask ]]; then
        [[ -L $mask && $(readlink "$mask") == /dev/null && -f $base/mask-identity ]] || return 1
        [[ $(stat -c '%d:%i:%u' "$mask") == "$(cat "$base/mask-identity")" ]] || return 1
        systemctl unmask --runtime ModemManager || return 1
    fi
    systemctl start ModemManager || return 1
    mmcli -G INFO || return 1
    touch "$base/restored"
}

if [[ $1 == --restore || $1 == --restore-request || $1 == --restore-after || $1 == --restore-ims || $1 == --restore-registration || $1 == --restore-prerequisites || $1 == --restore-off-baseline ]]; then
    restore
    exit 0
fi

[[ $(sha256sum "$helper" | cut -d ' ' -f 1) == 6f2be257e3228368500944aa7caa223d02a04e773a0fed2617004ece13527394 ]]
[[ $(cat /sys/module/pecm30_md_loader/parameters/md_exceptions) == 0 ]]
[[ ! -e /sys/module/pecm30_dpmaif && ! -e /sys/class/net/ccmni0 ]]
[[ $(systemctl is-active pecm30-gsm-mux) == active ]]
[[ $(busctl get-property org.freedesktop.ModemManager1 /org/freedesktop/ModemManager1/Modem/0 org.freedesktop.ModemManager1.Modem Bearers) == 'ao 0' ]]
[[ $(busctl get-property org.freedesktop.ModemManager1 /org/freedesktop/ModemManager1/Modem/0 org.freedesktop.ModemManager1.Modem.Voice Calls) == 'ao 0' ]]
for candidate in "$mask" /etc/systemd/system.control/ModemManager.service /run/systemd/system.control/ModemManager.service; do
    [[ ! -e $candidate && ! -L $candidate ]]
done
[[ -f /run/pecm30-ereg/lease ]]
install -d -m 700 "$(dirname "$base")"
mkdir -m 700 "$base"
mmcli -m 0 -J > "$base/modem-before.json"
python - <<'PY' > "$base/messages-before.json"
import json
import subprocess

paths = json.loads(subprocess.check_output(['mmcli', '-m', '0', '--messaging-list-sms', '-J'], text=True))['modem.messaging.sms']
print(json.dumps([json.loads(subprocess.check_output(['mmcli', '-s', path, '-J'], text=True)) for path in paths], indent=2))
PY
tar -czf "$base/received-pdus-before.tar.gz" -C /var/lib/ModemManager pecm30-received-pdus
old_pid=$(systemctl show ModemManager -p MainPID --value)
[[ $old_pid =~ ^[1-9][0-9]*$ ]]
cursor=$(journalctl -b -u ModemManager -n 0 --show-cursor --no-pager | sed -n 's/^-- cursor: //p')
[[ -n $cursor ]]
printf '%s\n' "$cursor" > "$base/journal-cursor"
touch "$base/probe-started"
finish() {
    result=$?
    trap - EXIT
    if restore; then
        systemctl stop "$timer.timer" || result=1
    else
        result=1
    fi
    exit "$result"
}
trap finish EXIT
systemd-run --quiet --unit="$timer" --on-active=180s --timer-property=AccuracySec=1s /bin/bash "$(readlink -f "$0")" "$restore_action" "$expected_boot"
systemctl mask --runtime ModemManager
stat -c '%d:%i:%u' "$mask" > "$base/mask-identity"
[[ $(systemctl show ModemManager -p LoadState --value) == masked ]]
systemctl stop ModemManager
[[ $(systemctl show ModemManager -p MainPID --value) == 0 && ! -e /run/pecm30-ereg/lease ]]
journalctl -b -u ModemManager _PID="$old_pid" --after-cursor="$cursor" -o cat --no-pager > "$base/native-stop.log"
grep -Fq 'native EREG original mode 0 restored on network DLCI3' "$base/native-stop.log"
[[ $(cat /sys/module/pecm30_md_loader/parameters/md_exceptions) == 0 ]]
if [[ $1 == --read-ims-prerequisites || $1 == --ims-off-baseline ]]; then
    ims_helper="$(dirname "$(readlink -f "$0")")/pecm30-ims-prerequisites.py"
    [[ $(sha256sum "$ims_helper" | cut -d ' ' -f 1) == 3613834055d4e108d1586acfa3ba2438a505d7b8a00398b12cd7c85cf0868442 ]]
    timeout --signal=TERM --kill-after=5s 110s python "$ims_helper" --execute --expect-boot-id="$expected_boot" "${worker_options[@]}" > "$base/queries.jsonl" 2>&1
elif [[ $1 == --ims-register ]]; then
    ims_helper="$(dirname "$(readlink -f "$0")")/pecm30-ims-register-once.py"
    [[ $(sha256sum "$ims_helper" | cut -d ' ' -f 1) == 361bdf021c96bfd0808e65b094b6d324797f4274f1119dadaa94ab6c61864012 ]]
    python "$ims_helper" --execute --expect-boot-id="$expected_boot" > "$base/queries.jsonl" 2>&1
else
    query_result=0
    python "$helper" --device=/dev/gsmtty5 --timeout=8 "${queries[@]}" > "$base/queries.jsonl" || query_result=$?
    if [[ $query_result != 0 ]]; then
        [[ $1 == --read-ims && $query_result == 1 ]]
        [[ $(cat /sys/module/pecm30_md_loader/parameters/md_exceptions) == 0 ]]
        python - "$base/queries.jsonl" "${queries[@]}" <<'PY'
import json
from pathlib import Path
import sys

rows = [row for row in map(json.loads, Path(sys.argv[1]).read_text().splitlines()) if 'command' in row]
assert [row['command'] for row in rows] == sys.argv[2:]
assert all(row['terminal'] is not None for row in rows)
PY
    fi
fi
printf 'Native EREG restoration and bounded NR SMS diagnostic completed.\n'
