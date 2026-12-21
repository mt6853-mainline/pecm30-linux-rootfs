#!/bin/bash
set -euo pipefail
umask 077

if test "${1:-}" != --execute; then
    printf '%s\n' 'Dry-run: target-only Android radio logs; requires mobile data already disabled; no AT writes or radio changes.'
    exit 0
fi
output=${2:?usage: collect-pecm30-android-radio.sh --execute NEW_PRIVATE_DIRECTORY}
serial=PECM30TEST000001
test ! -e "$output"
test "$(adb -s "$serial" get-serialno | tr -d '\r')" = "$serial"
test "$(adb -s "$serial" shell getprop ro.serialno | tr -d '\r')" = "$serial"
settings=$(adb -s "$serial" shell settings list global | tr -d '\r')
data_settings=$(printf '%s\n' "$settings" | rg '^mobile_data[0-9]*=' || test "$?" = 1)
if ! printf '%s\n' "$data_settings" | rg -qx 'mobile_data=0' || \
        printf '%s\n' "$data_settings" | rg -qv '^mobile_data[0-9]*=0$'; then
    printf '%s\n' 'Mobile-data settings are enabled or unknown; stop without changing Android settings.' >&2
    exit 1
fi
mkdir -m 0700 -- "$output"
printf '%s\n' "$data_settings" > "$output/mobile-data-settings.txt"
printf '%s\n' "$serial" > "$output/serial.txt"
adb -s "$serial" shell date -u > "$output/device-time.txt"
adb -s "$serial" shell getprop > "$output/properties.txt"
adb -s "$serial" shell dumpsys telephony.registry > "$output/telephony-registry.txt"
adb -s "$serial" shell dumpsys phone > "$output/phone.txt"
adb -s "$serial" shell logcat -b radio -d -v threadtime > "$output/radio.log"
rg 'AT\+(EFUN|CFUN|ERAT|E5GOPT|EOPS|COPS|ECFGSET|EGTYPE|EDALLOW|ECNCFG|ESIMMAP|EIMS|EMULTIIMS|CIREG|C5GUSMS|CSMS|CNMI|CGDCONT|CGACT)' \
    "$output/radio.log" > "$output/original-at-lines.txt" || test "$?" = 1
(
    cd "$output"
    sha256sum -- mobile-data-settings.txt serial.txt device-time.txt properties.txt \
        telephony-registry.txt phone.txt radio.log original-at-lines.txt > SHA256SUMS
)
printf 'Collected read-only target radio evidence: %s\n' "$output"
