#!/bin/sh
set -eu

output=${1:?usage: collect-pecm30.sh <local-output-directory>}
remote=/data/local/tmp/pecm30-info

adb shell "rm -rf $remote; mkdir -p $remote" >/dev/null

cat <<'REMOTE_SCRIPT' > /tmp/pecm30-collect.sh
#!/system/bin/sh
set -u

out=$1
mkdir -p "$out"
umask 022

adb_summary() {
  id
  uname -a
  getprop ro.build.fingerprint
  getprop ro.board.platform
  getprop ro.hardware
  getprop ro.boot.bootreason
  getprop ro.bootmode
  getprop sys.usb.config
  getprop sys.usb.state
}

adb_summary > "$out/summary.txt" 2>&1
getprop > "$out/getprop-all.txt" 2>&1

remote_text_files='
/proc/cmdline
/proc/consoles
/proc/cpuinfo
/proc/crypto
/proc/devices
/proc/diskstats
/proc/interrupts
/proc/iomem
/proc/meminfo
/proc/misc
/proc/modules
/proc/mounts
/proc/partitions
/proc/swaps
/proc/uptime
/proc/version
/proc/vmallocinfo
/proc/zoneinfo
/proc/bootconfig
/proc/device-tree/model
/proc/device-tree/compatible
/proc/device-tree/chosen/bootargs
/proc/device-tree/chosen/stdout-path
'

: > "$out/proc-files.txt"
for file in $remote_text_files; do
  printf '\n===== %s =====\n' "$file" >> "$out/proc-files.txt"
  cat "$file" >> "$out/proc-files.txt" 2>&1 || true
done

cp /sys/firmware/fdt "$out/runtime-fdt" > "$out/runtime-fdt.copy.log" 2>&1 || true
tar -C /sys/firmware -cf "$out/runtime-devicetree.tar" devicetree \
  > "$out/runtime-devicetree.tar.log" 2>&1 || true

: > "$out/block-layout.txt"
{
  ls -la /dev/block
  ls -la /dev/block/by-name
} >> "$out/block-layout.txt" 2>&1

for link in /dev/block/by-name/*; do
  [ -e "$link" ] || [ -L "$link" ] || continue
  target=$(readlink "$link" 2>/dev/null || true)
  size=$(blockdev --getsize64 "$link" 2>/dev/null || true)
  printf '%s\t%s\t%s\n' "${link##*/}" "$target" "$size"
done > "$out/partitions-by-name.txt" 2>&1

dmesg > "$out/dmesg.txt" 2>&1 || true
logcat -d -b all -t 3000 > "$out/logcat-tail.txt" 2>&1 || true

{
  dumpsys battery
  dumpsys usb
} > "$out/dumpsys.txt" 2>&1 || true

service list > "$out/services.txt" 2>&1 || true

mkdir -p "$out/pstore"
ls -laR /sys/fs/pstore > "$out/pstore/listing.txt" 2>&1 || true
tar -C /sys/fs -cf "$out/pstore/pstore.tar" pstore \
  > "$out/pstore/tar.log" 2>&1 || true

REMOTE_SCRIPT

adb push /tmp/pecm30-collect.sh "$remote/collect.sh" >/dev/null

adb shell chmod 755 "$remote/collect.sh"
adb shell "$remote/collect.sh $remote/out"
adb pull "$remote/out" "$output" >/dev/null

find "$output" -type f -exec sha256sum {} + | sort > "$output/SHA256SUMS"
adb shell "rm -rf $remote" >/dev/null

echo "collected $output"
