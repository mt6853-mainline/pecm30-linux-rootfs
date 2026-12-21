#!/bin/bash
#
# Cross-build the kexec_file_load helper and install it into the initramfs so
# the next iteration can be started from inside the running kernel.
#
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"

SRC="$PROJECT_ROOT/tools/pecm30-kexec/pecm30-kexec.c"
OUT="$PROJECT_ROOT/initramfs/bin/pecm30-kexec"
CC="${CC:-aarch64-linux-gnu-gcc}"

echo "[kexec-tool] Cross-compiling $(basename "$SRC") with $CC"
"$CC" -static -O2 -Wall -Wextra -Werror -o "$OUT.tmp" "$SRC"
mv -f -- "$OUT.tmp" "$OUT"
echo "[kexec-tool] installed $(stat -c %s "$OUT") bytes at ${OUT#$PROJECT_ROOT/}"
