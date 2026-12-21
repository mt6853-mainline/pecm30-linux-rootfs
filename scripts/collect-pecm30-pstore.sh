#!/bin/bash
# Pull the previous mainline boot's pstore/dmesg from Android over adb.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
stamp=$(date +%Y%m%d-%H%M%S)
out="$root/artifacts/pstore-android-$stamp"
mkdir -p "$out"

adb wait-for-device
serial=$(adb get-serialno)
echo "device: $serial" | tee "$out/identity.txt"

adb shell 'getprop ro.boot.bootreason; getprop sys.boot_completed; uname -a' \
    > "$out/android-boot.txt" 2>&1 || true

adb shell su -c 'ls -laR /sys/fs/pstore 2>&1' > "$out/pstore-listing.txt" 2>&1 || true
for node in /sys/fs/pstore/console-ramoops-0 /sys/fs/pstore/console-ramoops \
            /sys/fs/pstore/pmsg-ramoops-0 /sys/fs/pstore/dmesg-ramoops-0; do
    name=$(basename "$node")
    adb shell su -c "cat '$node' 2>/dev/null" > "$out/$name.txt" 2>/dev/null || true
done

adb shell su -c 'dmesg' > "$out/android-dmesg.txt" 2>&1 || true
adb shell su -c 'ls -l /dev/block/by-name 2>/dev/null | grep -E "linux|nvdata|userdata"' \
    > "$out/partitions.txt" 2>&1 || true

echo "saved to $out"
