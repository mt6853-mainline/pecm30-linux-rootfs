#!/bin/bash
# Run on the PECM30 rootfs (root) to exercise one system-suspend cycle and
# capture the Wi-Fi/CONNSYS state across it.  Detach it before calling:
#
#   sudo nohup /usr/local/sbin/pecm30-wifi-resume-device.sh freeze 20 \
#       >/var/log/pecm30-wifi-resume.out 2>&1 &
#
# It never changes USB roles and never reboots the phone.
set -u

MODE="${1:-freeze}"
SECONDS_TO_SLEEP="${2:-20}"
LOG="${LOG:-/var/log/pecm30-wifi-resume.log}"
ISOLATE_RTC="${ISOLATE_RTC:-auto}"
RTC_DEV=/sys/class/rtc/rtc0
USB_WAKE=/sys/devices/platform/soc/11201000.usb/power/wakeup
REG_SUMMARY=/sys/kernel/debug/regulator/regulator_summary
CMDLINE=/proc/cmdline
OLD_PM_TEST=""
PM_TEST_CHANGED=0
OLD_RTC_WAKE=""
OLD_USB_WAKE=""
OLD_PM_DEBUG=""
RTC_ALARM_OWNED=0
DMESG_PID=""
CYCLE_LOG=""
LOG_STARTED=0

# "pmtest:devices/platform/processors/core" run a mem cycle with
# /sys/power/pm_test set.  They stop before the firmware actually enters deep
# sleep, but device callbacks and CPU hotplug can still hang. Use them first
# when a real mem cycle is suspected of hanging.
PM_TEST=""
PREFLIGHT=0
RTC_ALARM_TEST=0
SYSTEMD_SLEEP=0
case "$MODE" in
pmtest:devices|pmtest:platform|pmtest:processors|pmtest:core)
	PM_TEST="${MODE#pmtest:}"
	MODE="mem"
	;;
preflight)
	PREFLIGHT=1
	MODE=""
	;;
rtcalarm)
	RTC_ALARM_TEST=1
	MODE=""
	;;
systemd:mem)
	SYSTEMD_SLEEP=1
	MODE=mem
	;;
freeze|mem) ;;
*)
	echo "ERROR: unsupported sleep mode: $MODE" >&2
	exit 2
	;;
esac
case "$SECONDS_TO_SLEEP" in
''|*[!0-9]*) echo "ERROR: sleep duration must be a non-negative integer" >&2; exit 2 ;;
esac
GATEWAY="$(ip route 2>/dev/null | awk '/^default/ {print $3; exit}')"

regulator_parent() {
	awk -v consumer="$1" '
		BEGIN { depth = 0 }
		{
			match($0, /^ */)
			indent = RLENGTH
			if ($1 == "" || $1 ~ /^-+$/)
				next
			while (depth > 0 && stack_indent[depth - 1] >= indent)
				depth--
			if (depth > 0 && $1 == consumer)
				print stack_name[depth - 1], $1
			stack_indent[depth] = indent
			stack_name[depth] = $1
			depth++
		}
	' "$REG_SUMMARY" 2>/dev/null
}

imu_supply_parent() {
	regulator_parent spi2.0-vdd
	regulator_parent spi2.0-vddio
}

gpu_supply_check() {
	local parents
	parents="$(regulator_parent 10006000.syscon:power-controller-domain)"
	if ! printf '%s\n' "$parents" | grep -qx 'vproc1 10006000.syscon:power-controller-domain' ||
	   ! printf '%s\n' "$parents" | grep -qx 'vsram_md 10006000.syscon:power-controller-domain'; then
		echo "RESULT: POWER FAIL: MFG0/MFG1 must own vproc1/vsram_md (stale kernel or DTB?)"
		return 1
	fi
	echo "RESULT: POWER PASS: MFG domains own GPU core and SRAM supplies"
}

regulator_row() {
	awk -v name="$1" '$1 == name { print; exit }' "$REG_SUMMARY" 2>/dev/null
}

strip_mv() {
	local value="${1%mV}"
	case "$value" in
	''|*[!0-9]*) echo "" ;;
	*) echo "$value" ;;
	esac
}

vcn33_check() {
	local name="$1" expected="$2" row voltage minimum maximum use
	row="$(regulator_row "$name")"
	if [ -z "$row" ]; then
		echo "RESULT: POWER FAIL: $name missing from regulator_summary (stale DTB/image?)"
		return 1
	fi
	set -- $row
	if [ "$#" -lt 9 ]; then
		echo "RESULT: POWER FAIL: malformed regulator row for $name"
		return 1
	fi
	use="$2"
	voltage="$(strip_mv "$6")"
	minimum="$(strip_mv "$8")"
	maximum="$(strip_mv "$9")"
	echo "RESULT: POWER INFO: $name ${voltage:-?}mV use=$use open=$3 constraints ${minimum:-?}..${maximum:-?}mV"
	if [ "$minimum" != 2800 ] || [ "$maximum" != 3500 ]; then
		echo "RESULT: POWER FAIL: $name constraints ${minimum:-?}..${maximum:-?}mV; DTB override not applied"
		return 1
	fi
	if [ -z "$voltage" ] || [ "$voltage" -lt 2800 ] || [ "$voltage" -gt 3500 ]; then
		echo "RESULT: POWER FAIL: $name at ${voltage:-?}mV, outside 2800..3500mV"
		return 1
	fi
	if [ "$use" -gt 0 ] && [ "$voltage" != "$expected" ]; then
		echo "RESULT: POWER FAIL: $name enabled at ${voltage}mV, expected ${expected}mV"
		return 1
	fi
	return 0
}

power_check() {
	local parents
	if grep -qw regulator_ignore_unused "$CMDLINE"; then
		echo "RESULT: POWER FAIL: regulator_ignore_unused still set; consumer ownership is not verified"
		return 1
	fi
	if dmesg | grep -qE 'vcn33_[12]: voltage operation not allowed'; then
		echo "RESULT: POWER FAIL: PMIC rejected vcn33 voltage change (missing DT constraints, stale DTB/image?)"
		return 1
	fi
	parents="$(imu_supply_parent)"
	if dmesg | grep -qE 'st_lsm6dsx.*supply (vdd|vddio) not found, using dummy regulator'; then
		echo "RESULT: POWER FAIL: IMU still uses regulator-dummy (stale DTB/image?)"
		return 1
	fi
	if printf '%s\n' "$parents" | grep -q '^regulator-dummy '; then
		echo "RESULT: POWER FAIL: regulator summary still parents an IMU rail on regulator-dummy"
		return 1
	fi
	if printf '%s\n' "$parents" | grep -qx 'vio18 spi2.0-vdd' &&
	   printf '%s\n' "$parents" | grep -qx 'vio18 spi2.0-vddio'; then
		vcn33_check vcn33_1 3300 || return 1
		vcn33_check vcn33_2 2800 || return 1
		gpu_supply_check || return 1
		echo "RESULT: POWER PASS: spi2.0 vdd/vddio are parented by vio18; vcn33 rails match DT constraints"
	else
		echo "RESULT: POWER FAIL: both spi2.0 supplies must be visible under vio18"
		return 1
	fi
}

deep_check() {
	local states mem_sleep
	states="$(cat /sys/power/state 2>/dev/null)"
	mem_sleep="$(cat /sys/power/mem_sleep 2>/dev/null)"
	if ! printf '%s\n' $states | grep -qx 'mem'; then
		echo "RESULT: DEEP FAIL: mem missing from /sys/power/state (${states:-unreadable})"
		return 1
	fi
	if ! printf '%s\n' "$mem_sleep" | grep -q '\[deep\]'; then
		echo "RESULT: DEEP FAIL: mem_sleep has no [deep] (${mem_sleep:-unreadable})"
		return 1
	fi
	echo "RESULT: DEEP PASS: mem/deep available (${mem_sleep})"
}

rtc_irq_count() {
	awk '/mt6397-rtc/ {for (column = 2; column <= NF && $column ~ /^[0-9]+$/; column++) {sum += $column; found = 1}} END {print found ? sum : -1}' /proc/interrupts 2>/dev/null
}

wowlan_show() {
	local wiphy
	wiphy="$(readlink -f "/sys/class/net/$1/phy80211")" || return 1
	[ -d "$wiphy" ] || return 1
	iw phy "${wiphy##*/}" wowlan show
}

network_check() {
	local deadline=$(( $(date +%s) + 45 ))
	[ -n "$GATEWAY" ] || return 0
	while [ "$(date +%s)" -lt "$deadline" ]; do
		if ping -c 1 -W 2 "$GATEWAY" >/dev/null 2>&1; then
			echo "RESULT: network alive via $GATEWAY"
			return 0
		fi
		sleep 2
	done
	echo "RESULT: network DEAD (gateway $GATEWAY unreachable)"
	return 1
}

real_sleep_check() {
	local status="$1" elapsed="$2" before="$3" after="$4" alarm="$5"
	local expected=deep minimum=$((SECONDS_TO_SLEEP - 2)) reason=""
	[ "$MODE" != freeze ] || expected=s2idle
	[ "$minimum" -ge 1 ] || minimum=1
	if [ "$status" -ne 0 ]; then
		reason="rtcwake rc=$status"
	elif ! grep -qF "PM: suspend entry ($expected)" "$CYCLE_LOG" ||
	     ! grep -qF 'PM: suspend exit' "$CYCLE_LOG"; then
		reason="missing entry/exit for this cycle"
	elif grep -qE 'Wakeup pending|Some devices failed to suspend|PM:.*failed to suspend' "$CYCLE_LOG"; then
		reason="suspend aborted"
	elif [ "$elapsed" -lt "$minimum" ]; then
		reason="early wake after ${elapsed}s, requested ${SECONDS_TO_SLEEP}s"
	elif [ "$before" -lt 0 ] || [ "$after" -le "$before" ] || [ -n "$alarm" ]; then
		reason="RTC alarm firing not confirmed ($before -> $after, alarm=$alarm)"
	fi
	if [ -n "$reason" ]; then
		echo "RESULT: SUSPEND $MODE FAIL: $reason"
		return 1
	fi
	echo "RESULT: SUSPEND $MODE PASS: ${elapsed}s, RTC child IRQ $before -> $after"
}

snapshot() {
	local tag="$1"
	if ! mountpoint -q /sys/kernel/debug 2>/dev/null; then
		mount -t debugfs none /sys/kernel/debug 2>/dev/null || true
	fi
	{
		echo "===== $tag $(date -Is) ====="
		echo "--- uptime ---"; uptime
		echo "--- cmdline ---"; cat "$CMDLINE" 2>&1
		echo "--- suspend stats ---"
		cat /sys/kernel/debug/suspend_stats 2>&1
		echo "--- pm debug ---"
		cat /sys/power/state 2>&1
		cat /sys/power/mem_sleep 2>&1
		cat /sys/power/pm_debug_messages 2>&1
		cat /sys/power/pm_test 2>&1
		cat /sys/power/pm_wakeup_irq 2>&1
		echo "--- rtc ---"
		echo "name: $(cat "$RTC_DEV/name" 2>&1)"
		echo "wakealarm: $(cat "$RTC_DEV/wakealarm" 2>&1)"
		echo "device irq: $(cat "$RTC_DEV/device/irq" 2>&1)"
		echo "device wakeup: $(cat "$RTC_DEV/device/power/wakeup" 2>&1)"
		echo "device wakeup_count: $(cat "$RTC_DEV/device/power/wakeup_count" 2>&1)"
		echo "device wakeup_active: $(cat "$RTC_DEV/device/power/wakeup_active" 2>&1)"
		echo "device wakeup_abort_count: $(cat "$RTC_DEV/device/power/wakeup_abort_count" 2>&1)"
		echo "usb wakeup: $(cat "$USB_WAKE" 2>&1)"
		echo "wowlan:"
		wowlan_show wlan0 2>&1 || true
		wowlan_show wlan1 2>&1 || true
		echo "--- systemd sleep policy ---"
		systemctl is-enabled sleep.target suspend.target hibernate.target \
			hybrid-sleep.target 2>&1 || true
		echo "--- wakeup sources ---"
		cat /sys/kernel/debug/wakeup_sources 2>&1
		echo "--- wakeup irqs ---"
		grep -E 'mt6358|mt6397|wlan|wifi|consys|usb|tcpci|mt6360|key|touch|novatek' /proc/interrupts 2>&1
		echo "--- regulators ---"
		cat "$REG_SUMMARY" 2>&1
		echo "--- clocks ---"
		cat /sys/kernel/debug/clk/clk_summary 2>&1
		echo "--- power domains ---"
		cat /sys/kernel/debug/pm_genpd/pm_genpd_summary 2>&1
		echo "--- deferred devices ---"
		cat /sys/kernel/debug/devices_deferred 2>&1
		echo "--- regulator errors ---"
		dmesg | grep -iE 'supply .* not found|failed to get|regulator.*error' | tail -30
		echo "--- consys debugfs ---"
		cat /sys/kernel/debug/mtk_wlan_consys/state 2>&1
		echo "--- mtk_consys regs ---"
		cat /sys/kernel/debug/mtk_consys/regs 2>&1
		echo "--- links ---"
		ip -o link show 2>&1
		echo "--- addrs ---"
		ip -o -4 addr show 2>&1
		echo "--- routes ---"
		ip route 2>&1
		echo "--- nmcli ---"
		nmcli -t device 2>&1
		echo "--- cfg80211 ---"
		ls /sys/class/ieee80211 2>&1
		echo "--- wlan dmesg ---"
		dmesg | grep -iE 'wlan|wifi|consys|connsys|suspend|resume|HIF|WOW|firmware|timeout|wakeup|PM:' | tail -120
		echo
	} >>"$LOG" 2>&1
}

restore_test_state() {
	local status=$?
	trap - EXIT
	if [ -n "$DMESG_PID" ]; then
		kill "$DMESG_PID" 2>/dev/null || true
		wait "$DMESG_PID" 2>/dev/null || true
	fi
	if [ "$PM_TEST_CHANGED" -eq 1 ]; then
		printf '%s\n' "$OLD_PM_TEST" >/sys/power/pm_test || status=1
	fi
	if [ "$RTC_ALARM_OWNED" -eq 1 ]; then
		rtcwake -m disable >>"$LOG" 2>&1 || status=1
	fi
	if [ -n "$OLD_RTC_WAKE" ]; then
		printf '%s\n' "$OLD_RTC_WAKE" >"$RTC_DEV/device/power/wakeup" || status=1
	fi
	if [ -n "$OLD_USB_WAKE" ]; then
		printf '%s\n' "$OLD_USB_WAKE" >"$USB_WAKE" || status=1
	fi
	if [ -n "$OLD_PM_DEBUG" ]; then
		printf '%s\n' "$OLD_PM_DEBUG" >/sys/power/pm_debug_messages || status=1
	fi
	[ -z "$CYCLE_LOG" ] || rm -f "$CYCLE_LOG"
	if [ "$LOG_STARTED" -eq 1 ]; then
		sync || status=1
		exec 8>&-
		printf 'RESULT: RUN EXIT %s\n' "$status" >>"$LOG"
		printf 'RESULT: done; log at %s\n' "$LOG" >>"$LOG"
	fi
	exit "$status"
}

trap restore_test_state EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

acquire_test_lock() {
	exec 8>/run/lock/pecm30-sleep.lock
	if ! flock -n 8; then
		echo "RESULT: FAIL: another PECM30 sleep test is running" >&2
		exit 2
	fi
}

acquire_test_lock
: >"$LOG"
LOG_STARTED=1
if [ "$PREFLIGHT" -eq 1 ]; then
	snapshot "BEFORE"
	RC=0
	power_check >>"$LOG" || RC=1
	deep_check >>"$LOG" || RC=1
	echo "RESULT: preflight complete; RTC and wake-source state captured" >>"$LOG"
	sync
	exit "$RC"
fi

if [ -z "$PM_TEST" ] && [ "$RTC_ALARM_TEST" -eq 0 ]; then
	if ! [[ "$SECONDS_TO_SLEEP" =~ ^[1-9][0-9]{0,3}$ ]] || [ "$SECONDS_TO_SLEEP" -gt 3600 ]; then
		echo "RESULT: FAIL: real sleep duration must be 1..3600 seconds; refusing suspend" >>"$LOG"
		exit 2
	fi
	if ! grep -q '\[none\]' /sys/power/pm_test; then
		echo "RESULT: FAIL: pm_test must be none before real sleep; refusing suspend" >>"$LOG"
		exit 1
	fi
	if [ -n "$(cat "$RTC_DEV/wakealarm" 2>/dev/null)" ]; then
		echo "RESULT: FAIL: existing alarm is armed; refusing suspend" >>"$LOG"
		exit 1
	fi
	if [ "$SYSTEMD_SLEEP" -eq 1 ]; then
		for unit in sleep.target suspend.target systemd-suspend.service; do
			if [ "$(systemctl show "$unit" -p LoadState --value)" != loaded ]; then
				echo "RESULT: FAIL: $unit is not loaded; refusing systemd suspend" >>"$LOG"
				exit 1
			fi
		done
	fi
fi

if [ ! -e /run/pecm30-watchdog-disarmed ]; then
	# A RAM boot inherits an already-running TOPRGU watchdog from LK.  Stop it
	# before the long snapshot so this test is not interrupted by a reset if the
	# persistent keepalive service is missing from an older rootfs image.
	exec 9>/dev/watchdog
	printf V >&9
	exec 9>&-
	touch /run/pecm30-watchdog-disarmed
	echo "--- TOPRGU watchdog stopped before test ---" >>"$LOG"
fi
snapshot "BEFORE"
if [ "$RTC_ALARM_TEST" -eq 1 ]; then
	if [ -n "$(cat "$RTC_DEV/wakealarm" 2>/dev/null)" ]; then
		echo "RESULT: RTC ALARM FAIL: existing alarm is armed; leaving it unchanged" >>"$LOG"
		exit 1
	fi
	OLD_RTC_WAKE="$(cat "$RTC_DEV/device/power/wakeup" 2>/dev/null || true)"
	if [ "$OLD_RTC_WAKE" != enabled ]; then
		echo enabled >"$RTC_DEV/device/power/wakeup" 2>>"$LOG" || true
	fi
	IRQ_BEFORE="$(rtc_irq_count)"
	echo "--- RTC alarm self-test: 8s, no suspend ---" >>"$LOG"
	RTC_ALARM_OWNED=1
	rtcwake -m no -s 8 >>"$LOG" 2>&1
	RC=$?
	for _ in $(seq 1 12); do
		[ -z "$(cat "$RTC_DEV/wakealarm" 2>/dev/null)" ] && break
		sleep 1
	done
	IRQ_AFTER="$(rtc_irq_count)"
	WAKEALARM="$(cat "$RTC_DEV/wakealarm" 2>/dev/null || true)"
	if [ "$RC" -ne 0 ]; then
		echo "RESULT: RTC ALARM FAIL: rtcwake rc=$RC" >>"$LOG"
	elif [ -n "$WAKEALARM" ]; then
		echo "RESULT: RTC ALARM FAIL: wakealarm still armed ($WAKEALARM)" >>"$LOG"
		RC=1
	elif [ "$IRQ_BEFORE" -lt 0 ] || [ "$IRQ_AFTER" -le "$IRQ_BEFORE" ]; then
		echo "RESULT: RTC ALARM FAIL: RTC child IRQ count did not increase ($IRQ_BEFORE -> $IRQ_AFTER)" >>"$LOG"
		RC=1
	else
		echo "RESULT: RTC ALARM PASS: alarm fired, RTC child IRQ count $IRQ_BEFORE -> $IRQ_AFTER" >>"$LOG"
	fi
	if [ -n "$WAKEALARM" ]; then
		rtcwake -m disable >>"$LOG" 2>&1 || RC=1
	else
		RTC_ALARM_OWNED=0
	fi
	if [ -n "$OLD_RTC_WAKE" ] && [ "$OLD_RTC_WAKE" != enabled ]; then
		echo "$OLD_RTC_WAKE" >"$RTC_DEV/device/power/wakeup" 2>/dev/null || true
	fi
	snapshot "AFTER RTC ALARM"
	sync
	exit "$RC"
fi
if [ -n "$PM_TEST" ]; then
	echo "--- pm_test=$PM_TEST ---" >>"$LOG"
	OLD_PM_TEST="$(sed -n 's/.*\[\([^]]*\)\].*/\1/p' /sys/power/pm_test 2>/dev/null)"
	if [ -z "$OLD_PM_TEST" ]; then
		echo "RESULT: PM TEST $PM_TEST FAIL: cannot read current stage; refusing suspend" >>"$LOG"
		exit 1
	fi
	PM_TEST_CHANGED=1
	echo "$PM_TEST" >/sys/power/pm_test || {
		echo "RESULT: PM TEST $PM_TEST FAIL: cannot set test stage; refusing suspend" >>"$LOG"
		exit 1
	}
	if ! grep -q "\[$PM_TEST\]" /sys/power/pm_test; then
		echo "${OLD_PM_TEST:-none}" >/sys/power/pm_test
		echo "RESULT: PM TEST $PM_TEST FAIL: stage readback mismatch; refusing suspend" >>"$LOG"
		exit 1
	fi
fi

# A real mem cycle must wake from the RTC alarm, not from routine Wi-Fi or USB
# traffic.  Keep those wake sources out of the first deep test so an early
# resume is unambiguous.  freeze and pm_test still leave them untouched.
if [ "$MODE" = mem ] && [ -z "$PM_TEST" ] && [ "$ISOLATE_RTC" != 0 ]; then
	OLD_USB_WAKE="$(cat "$USB_WAKE" 2>/dev/null || true)"
	for dev in wlan0 wlan1; do
		if [ -e "/sys/class/net/$dev" ]; then
			WOWLAN="$(wowlan_show "$dev" 2>>"$LOG")" || {
				echo "RESULT: FAIL: cannot read WoWLAN for $dev; refusing isolation" >>"$LOG"
				exit 1
			}
			if ! printf '%s\n' "$WOWLAN" | grep -q 'WoWLAN is disabled'; then
				echo "RESULT: FAIL: WoWLAN on $dev must be disabled explicitly before RTC isolation" >>"$LOG"
				exit 1
			fi
		fi
	done
	if [ -n "$OLD_USB_WAKE" ]; then
		echo "--- disabling USB system wake (was $OLD_USB_WAKE) ---" >>"$LOG"
		echo disabled >"$USB_WAKE" 2>>"$LOG" || true
	fi
fi

if [ -z "$PM_TEST" ] && [ -e "$RTC_DEV/device/power/wakeup" ]; then
	OLD_RTC_WAKE="$(cat "$RTC_DEV/device/power/wakeup" 2>/dev/null || true)"
	if [ "$OLD_RTC_WAKE" != enabled ]; then
		echo "--- enabling RTC wakeup (was $OLD_RTC_WAKE) ---" >>"$LOG"
		echo enabled >"$RTC_DEV/device/power/wakeup" 2>>"$LOG" || true
	fi
fi

echo "--- arming ${MODE} for ${SECONDS_TO_SLEEP}s ---" >>"$LOG"
if [ -e /sys/power/pm_debug_messages ]; then
	OLD_PM_DEBUG="$(cat /sys/power/pm_debug_messages)"
	echo 1 >/sys/power/pm_debug_messages 2>>"$LOG" || true
fi
sync

# Keep a live dmesg stream across the suspend: the file survives even when the
# SSH session does not.
CYCLE_LOG="/run/pecm30-sleep-cycle-$$.log"
( dmesg -W >"$CYCLE_LOG" 2>&1 ) &
DMESG_PID=$!
sleep 1

START_EPOCH="$(date +%s)"
RTC_IRQ_BEFORE="$(rtc_irq_count)"
if [ "$SYSTEMD_SLEEP" -eq 1 ]; then
	SUSPEND_SUCCESS_BEFORE="$(cat /sys/power/suspend_stats/success)"
	SUSPEND_FAIL_BEFORE="$(cat /sys/power/suspend_stats/fail)"
	RTC_ALARM_OWNED=1
	rtcwake -m no -s "$SECONDS_TO_SLEEP" >>"$LOG" 2>&1
	RC=$?
	if [ "$RC" -eq 0 ]; then
		systemctl suspend >>"$LOG" 2>&1
		RC=$?
	fi
	if [ "$RC" -eq 0 ]; then
		DEADLINE=$((START_EPOCH + SECONDS_TO_SLEEP + 30))
		while [ "$(cat /sys/power/suspend_stats/success)" = "$SUSPEND_SUCCESS_BEFORE" ] &&
		      [ "$(cat /sys/power/suspend_stats/fail)" = "$SUSPEND_FAIL_BEFORE" ] &&
		      [ "$(date +%s)" -lt "$DEADLINE" ]; do
			sleep 1
		done
		if [ "$(cat /sys/power/suspend_stats/success)" -le "$SUSPEND_SUCCESS_BEFORE" ] ||
		   [ "$(cat /sys/power/suspend_stats/fail)" != "$SUSPEND_FAIL_BEFORE" ]; then
			echo "RESULT: SYSTEMD SUSPEND FAIL: no successful kernel cycle" >>"$LOG"
			RC=1
		else
			echo "RESULT: SYSTEMD SUSPEND PASS: successful kernel cycle after logind request" >>"$LOG"
		fi
	fi
elif [ -n "$PM_TEST" ]; then
	if ! grep -q "\[$PM_TEST\]" /sys/power/pm_test; then
		echo "RESULT: PM TEST $PM_TEST FAIL: stage changed before entry; refusing suspend" >>"$LOG"
		exit 1
	fi
	echo mem >/sys/power/state 2>>"$LOG"
	RC=$?
else
	RTC_ALARM_OWNED=1
	rtcwake -m "$MODE" -s "$SECONDS_TO_SLEEP" >>"$LOG" 2>&1
	RC=$?
fi
END_EPOCH="$(date +%s)"
RTC_IRQ_AFTER="$(rtc_irq_count)"
WAKEALARM="$(cat "$RTC_DEV/wakealarm" 2>/dev/null || true)"
[ -n "$WAKEALARM" ] || RTC_ALARM_OWNED=0
if [ -n "$PM_TEST" ]; then
	if printf '%s\n' "$OLD_PM_TEST" >/sys/power/pm_test; then
		PM_TEST_CHANGED=0
	else
		RC=1
	fi
fi
if [ -n "${OLD_USB_WAKE:-}" ]; then
	echo "$OLD_USB_WAKE" >"$USB_WAKE" 2>/dev/null || true
fi
ELAPSED=$((END_EPOCH - START_EPOCH))
sleep 5

kill "$DMESG_PID" 2>/dev/null
wait "$DMESG_PID" 2>/dev/null
DMESG_PID=""
cat "$CYCLE_LOG" >>"$LOG"
if [ -n "$PM_TEST" ]; then
	if [ "$RC" -eq 0 ] && grep -q 'suspend debug: Waiting for' "$CYCLE_LOG"; then
		echo "RESULT: PM TEST $PM_TEST PASS: test stage reached and returned" >>"$LOG"
	else
		echo "RESULT: PM TEST $PM_TEST FAIL: rc=$RC or test stage was not reached" >>"$LOG"
		RC=1
	fi
else
	real_sleep_check "$RC" "$ELAPSED" "$RTC_IRQ_BEFORE" "$RTC_IRQ_AFTER" "$WAKEALARM" >>"$LOG" || RC=1
fi
rm -f "$CYCLE_LOG"

snapshot "AFTER (rtcwake rc=$RC)"
echo "RESULT: wall elapsed ${ELAPSED}s (requested ${SECONDS_TO_SLEEP}s)" >>"$LOG"
if [ "$RC" -eq 0 ] && [ "$ELAPSED" -lt $((SECONDS_TO_SLEEP - 5)) ]; then
	if [ -n "$PM_TEST" ]; then
		echo "RESULT: PM TEST $PM_TEST returned after ${ELAPSED}s (expected ~5s)" >>"$LOG"
	else
		echo "RESULT: EARLY WAKE" >>"$LOG"
	fi
fi

network_check >>"$LOG" || RC=1

sync
exit "$RC"
