#!/bin/bash
#
# Cross-build the tiny nl80211 client and install it into the initramfs.
#
# The handset's initramfs is busybox-only and has no 'iw'; without a
# nl80211 client there is no way to verify the Wi-Fi port (wiphy listing,
# scan results) from the serial console.
#
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"

SRC="$PROJECT_ROOT/tools/pecm30-wlan/pecm30-wlan.c"
OUT="$PROJECT_ROOT/initramfs/bin/pecm30-wlan"
CC="${CC:-aarch64-linux-gnu-gcc}"


echo "[wlan-tool] Cross-compiling $(basename "$SRC") with $CC"
"$CC" -static -O2 -Wall -Wextra -Werror -o "$OUT.tmp" "$SRC"
mv -f -- "$OUT.tmp" "$OUT"
echo "[wlan-tool] installed $(stat -c %s "$OUT") bytes at ${OUT#$PROJECT_ROOT/}"
