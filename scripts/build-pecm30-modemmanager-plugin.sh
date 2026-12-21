#!/bin/sh
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
output=${OUTPUT:-$root/out/pecm30-modemmanager}
source=${MM_SOURCE:-$root/reference/ModemManager-1.24.2}
sysroot=${MM_HEADERS:-$output/sysroot}
compiler=${CC:-aarch64-linux-gnu-gcc}
test -r "$source/src/mm-plugin.h"
test -r "$sysroot/usr/include/libmm-glib/libmm-glib.h"

"$compiler" -shared -fPIC -O2 -Wall -Wextra -Werror -Wno-unused-parameter \
    -I"$output" -I"$source/src" -I"$source/src/plugins" -I"$source/libmm-glib" \
    -I"$source/src/kerneldevice" -I"$source/libqcdm/src" \
    -I"$sysroot/usr/include/ModemManager" -I"$sysroot/usr/include/libmm-glib" \
    -I"$sysroot/usr/include/glib-2.0" -I"$sysroot/usr/lib/glib-2.0/include" \
    -I"$sysroot/usr/include/gudev-1.0" \
    "$output/mm-plugin-pecm30.c" "$output/mm-bearer-pecm30.c" "$output/mm-sms-pecm30.c" \
    "$output/mm-sms-receive-pecm30.c" \
    "$output/mm-radio-pecm30.c" \
    -o "$output/libmm-plugin-pecm30.so"
