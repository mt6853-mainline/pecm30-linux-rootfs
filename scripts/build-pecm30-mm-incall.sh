#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
reference=reference/ModemManager-1.24.2
work=$root/out/pecm30-ims-incall-20261214
voice_digest=4154ac9fd4b55363c9efe54686505e7092c00d450a1be48cfd4761eeaf7b26c0
cutoff=no
if [[ ${1:-} == --cutoff ]]; then
    work=$root/out/pecm30-ims-cutoff-20261214
    voice_digest=d08e73902f07b360d205c883d9fbc41a78e924605db4c1e105cf8ac146895a04
    cutoff=yes
    shift
fi
sysroot=$root/out/pecm30-rootfs/staging
source=$work/source
build=$work/build
target=$work/ModemManager
tests=false
if [[ $# == 1 && $1 == --guest ]]; then
    build=$work/guest-build
    target=$work/ModemManager.guest
    tests=true
elif [[ $# != 0 ]]; then
    exit 2
fi
voice=src/mm-iface-modem-voice.c
test "$(sha256sum "$reference/$voice" |cut -d' ' -f1)" = 4e1b97e311c69df10afcb821095c7fa479a1e96a1b46bf2bc60180c6d9d7f05e
test -e "$sysroot/usr/lib/pkgconfig/mm-glib.pc"
mkdir -p "$work"
if [[ ! -e $source ]]; then
    cp -a "$reference" "$source"
    patch --batch --fuzz=0 "$source/$voice" scripts/pecm30-mm-incall.patch
    if [[ $cutoff == yes ]]; then
        patch --batch --fuzz=0 "$source/$voice" scripts/pecm30-mm-cutoff.patch
    fi
fi
test "$(sha256sum "$source/$voice" |cut -d' ' -f1)" = "$voice_digest"
diff -qr -x mm-iface-modem-voice.c "$reference" "$source"
export TMPDIR=$work
cat >"$work/cross.ini" <<CROSS
[binaries]
c = 'aarch64-linux-gnu-gcc'
ar = 'aarch64-linux-gnu-ar'
strip = 'aarch64-linux-gnu-strip'
pkg-config = 'pkg-config'

[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'

[properties]
needs_exe_wrapper = true
sys_root = '$sysroot'
pkg_config_libdir = ['$sysroot/usr/lib/pkgconfig', '$sysroot/usr/share/pkgconfig']

[built-in options]
c_args = ['--sysroot=$sysroot', '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2']
c_link_args = ['--sysroot=$sysroot', '-L$sysroot/usr/lib', '-Wl,-z,relro,-z,now', '-Wl,-rpath-link,$sysroot/usr/lib']
CROSS
meson setup --cross-file "$work/cross.ini" --wrap-mode=nodownload --buildtype=release --prefix=/usr --libdir=lib \
    --sbindir=bin --sysconfdir=/etc --localstatedir=/var -Db_pie=true -Dpolkit=strict -Dtests="$tests" -Dexamples=false \
    -Dbash_completion=false -Dintrospection=false -Dman=false -Dudevdir=/usr/lib/udev -Dsystemdsystemunitdir=/usr/lib/systemd/system \
    "$build" "$source"
ninja -C "$build" -j6 src/ModemManager
aarch64-linux-gnu-strip -o "$target" "$build/src/ModemManager"
patchelf --remove-rpath "$target"
test -z "$(patchelf --print-rpath "$target")"
sha256sum "$target"
