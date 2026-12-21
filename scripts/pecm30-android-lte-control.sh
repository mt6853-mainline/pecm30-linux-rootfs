#!/system/bin/sh
set -eu
umask 077
base=/data/local/pecm30-lte-control-20261209
expected='GPRS|EDGE|UMTS|CDMA|CDMA - EvDo rev. 0|CDMA - EvDo rev. A|CDMA - 1xRTT|HSDPA|HSUPA|HSPA|CDMA - EvDo rev. B|LTE|CDMA - eHRPD|HSPA+|GSM|TD_SCDMA|LTE_CA|NR'
original=11011111101111111111
rejection='cmd: Failure calling service phone: Failed transaction (2147483646)'
test "$(id -u)" = 0
test "$(getprop ro.serialno)" = PECM30TEST000001
phone_capture() {
    capture_path=$1
    shift
    capture_status=0
    capture_output=$(cmd phone "$@" 2>&1) || capture_status=$?
    printf '%s\n' "$capture_output" > "$capture_path"
    return "$capture_status"
}
restore() {
    test -d "$base/needs-restore" || return 0
    test "$(cat /proc/sys/kernel/random/boot_id)" = "$(cat "$base/boot-id")"
    mkdir "$base/restore-lock" || return 1
    if ! phone_capture "$base/restored-types.txt" get-allowed-network-types-for-users -s 0; then
        rmdir "$base/restore-lock"
        return 1
    fi
    if test "$(cat "$base/restored-types.txt")" != "$expected"; then
        if ! phone_capture "$base/restore-command-fd-safe.txt" set-allowed-network-types-for-users -s 0 "$original"; then
            rmdir "$base/restore-lock"
            return 1
        fi
        if ! phone_capture "$base/restored-types.txt" get-allowed-network-types-for-users -s 0; then
            rmdir "$base/restore-lock"
            return 1
        fi
        if test "$(cat "$base/restored-types.txt")" != "$expected"; then
            rmdir "$base/restore-lock"
            return 1
        fi
    fi
    rmdir "$base/needs-restore"
    date -u > "$base/original-types-restored"
    rmdir "$base/restore-lock"
}
attempt_suffix=
case "${1:-}" in
--watchdog)
    sleep 180
    restore
    exit
    ;;
--restore)
    restore
    exit
    ;;
--execute) ;;
--resume-binder-rejection)
    test -d "$base/switch-attempted"
    test -f "$base/original-types-restored"
    test ! -e "$base/needs-restore"
    test ! -e "$base/lte-types.txt"
    test "$(cat "$base/lte-command.txt")" = "$rejection"
    test "$(cat "$base/getter-redirect-diagnostic.txt")" = "$rejection"
    test "$(cat "$base/getter-pipe-diagnostic.txt")" = "$expected"
    attempt_suffix=-fd-safe
    ;;
*) printf '%s\n' 'Requires explicit --execute, --restore or --resume-binder-rejection; no actions taken.'; exit 1 ;;
esac
test "$(cmd phone get-allowed-network-types-for-users -s 0)" = "$expected"
case "$(getprop gsm.sim.state)" in LOADED,ABSENT|READY,ABSENT) ;; *) exit 1 ;; esac
settings list global | grep '^mobile_data[0-9]*=' > "$base/data-settings.txt"
grep -qx 'mobile_data=0' "$base/data-settings.txt"
if grep -qv '^mobile_data[0-9]*=0$' "$base/data-settings.txt"; then
    exit 1
fi
if test -z "$attempt_suffix"; then
    test ! -e "$base/switch-attempted"
    mkdir "$base/switch-attempted"
else
    test ! -e "$base/binder-fd-retry-attempted"
    mkdir "$base/binder-fd-retry-attempted"
fi
cat /proc/sys/kernel/random/boot_id > "$base/boot-id"
printf '%s\n' "$expected" > "$base/original-types.txt"
mkdir "$base/needs-restore"
nohup sh "$base/control.sh" --watchdog > "$base/watchdog$attempt_suffix.log" 2>&1 < /dev/null &
watchdog=$!
printf '%s\n' "$watchdog" > "$base/watchdog.pid"
sleep 1
if ! kill -0 "$watchdog"; then
    restore
    exit 1
fi
if ! phone_capture "$base/lte-command$attempt_suffix.txt" set-allowed-network-types-for-users -s 0 01000001000000000000; then
    restore
    exit 1
fi
if ! phone_capture "$base/lte-types$attempt_suffix.txt" get-allowed-network-types-for-users -s 0; then
    restore
    exit 1
fi
case "$(cat "$base/lte-types$attempt_suffix.txt")" in LTE|LTE\|LTE_CA) ;; *) restore; exit 1 ;; esac
date -u > "$base/lte-selection-requested$attempt_suffix"
printf '%s\n' 'LTE-only requested through Android framework; device-local restore armed; no mobile data or SMS requested.'
