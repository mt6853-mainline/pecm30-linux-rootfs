#!/bin/bash
set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
version="5.79"
archive="$project_root/reference/bluez-$version.tar.xz"
source_dir="$project_root/reference/bluez-$version"
output_dir="$project_root/out/bluez-$version"
compiler="${CROSS_COMPILE:-aarch64-linux-gnu-}gcc"
archive_sha256="4164a5303a9f71c70f48c03ff60be34231b568d93a9ad5e79928d34e6aa0ea8a"

if [ ! -f "$archive" ]; then
    curl --fail --location --connect-timeout 10 \
        "https://www.kernel.org/pub/linux/bluetooth/bluez-$version.tar.xz" \
        --output "$archive"
fi
printf '%s  %s\n' "$archive_sha256" "$archive" | sha256sum --check -
if [ ! -f "$source_dir/tools/hcitool.c" ]; then
    tar -xJf "$archive" -C "$project_root/reference"
fi
mkdir -p "$output_dir"

for tool in hcitool hciconfig; do
    sources=("$source_dir/tools/$tool.c" "$source_dir/lib/bluetooth.c" "$source_dir/lib/hci.c")
    if [ "$tool" = hcitool ]; then
        sources+=("$source_dir/src/oui.c")
    fi
    "$compiler" -Os -static -s -ffunction-sections -fdata-sections \
        -Wl,--gc-sections '-DVERSION="5.79"' -I "$source_dir" \
        "${sources[@]}" -o "$output_dir/$tool"
    if command -v qemu-aarch64-static >/dev/null; then
        qemu-aarch64-static "$output_dir/$tool" --help >/dev/null
    fi
done

install -m 755 "$output_dir/hcitool" "$project_root/initramfs/bin/hcitool"
install -m 755 "$output_dir/hciconfig" "$project_root/initramfs/bin/hciconfig"
sha256sum "$output_dir/hcitool" "$output_dir/hciconfig"
