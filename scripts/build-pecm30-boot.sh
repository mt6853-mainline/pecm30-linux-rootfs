#!/bin/bash
#
# Build and package script for OPPO PECM30 (MT6853) Mainline Boot Image
#
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"

LINUX_DIR="${LINUX_DIR:-$PROJECT_ROOT/linux}"
OUT_DIR="${KERNEL_OUT:-$LINUX_DIR/out/second}"
INITRAMFS_SRC="${INITRAMFS_SRC:-$PROJECT_ROOT/initramfs}"
INITRAMFS_OUT="$PROJECT_ROOT/out/pecm30-initramfs.cpio.gz"
ARTIFACTS_DIR="$PROJECT_ROOT/artifacts"
BOOT_IMG="$ARTIFACTS_DIR/boot-mainline.img"

ARCH="arm64"
CROSS_COMPILE="aarch64-linux-gnu-"
JOBS="$(nproc)"

# Stock boot parameters
BASE_ADDR="0x40000000"
RAMDISK_OFFSET="0x07c80000"
TAGS_OFFSET="0x0bc80000"
DTB_OFFSET="0x0bc80000"
PAGE_SIZE="2048"
HEADER_VERSION="2"

# log_buf_len: the gen4m driver now compiles its DBGLOG() calls in (dbg-mask
# in &wifi), and the Wi-Fi bring-up alone can emit thousands of lines -- a
# 128 KiB ring buffer would overwrite the interesting part before we read it.
CMDLINE="earlycon console=ttyS0,921600n1 console=tty0 rdinit=/init ignore_loglevel log_buf_len=8M clk_ignore_unused bootopt=64S3,32N2,64N2"

echo "=== Building MT6853 PECM30 Mainline Boot Artifacts ==="
mkdir -p "$OUT_DIR" "$PROJECT_ROOT/out" "$ARTIFACTS_DIR"

# 1. Compile DTB
echo "[1/5] Building Device Tree (mt6853-pecm30.dtb)..."
make -C "$LINUX_DIR" O="$OUT_DIR" ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" -j"$JOBS" mediatek/mt6853-pecm30.dtb
DTB_BIN="$OUT_DIR/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb"

if [ ! -f "$DTB_BIN" ]; then
    echo "ERROR: DTB file not found: $DTB_BIN" >&2
    exit 1
fi
echo "  Raw DTB size: $(stat -c %s "$DTB_BIN") bytes"

# 2. Compile Kernel Image if needed
if [ "${1:-}" != "--skip-kernel" ]; then
    echo "[2/5] Building Kernel (Image)..."
    make -C "$LINUX_DIR" O="$OUT_DIR" ARCH="$ARCH" CROSS_COMPILE="$CROSS_COMPILE" -j"$JOBS" Image
fi
KERNEL_BIN="$OUT_DIR/arch/arm64/boot/Image"

if [ ! -f "$KERNEL_BIN" ]; then
    echo "ERROR: Kernel image not found: $KERNEL_BIN" >&2
    exit 1
fi
echo "  Kernel size: $(stat -c %s "$KERNEL_BIN") bytes"
# ARM64 Image text_offset is relative to a 2 MiB aligned RAM base. Modern
# kernels use zero; using the stock kernel's 0x80000 causes an alignment warning.
KERNEL_OFFSET="$(python3 - "$KERNEL_BIN" <<'PY'
import struct
import sys
with open(sys.argv[1], 'rb') as image:
    header = image.read(64)
if len(header) != 64 or header[56:60] != b'ARM\x64':
    raise SystemExit('Expected an uncompressed ARM64 Image')
print(hex(struct.unpack_from('<Q', header, 8)[0]))
PY
)"

# 3. Build Initramfs
echo "[3/5] Packaging Initramfs..."
# The gen4m driver asks the firmware loader for mediatek/mt6853/WIFI, which is
# a byte-for-byte copy of /APCFG/APRDEB/WIFI from the nvdata partition (see
# scripts/extract-pecm30-nvdata.py).  Ship it when it has been extracted: it
# carries the per-unit MAC address and the RF calibration tables.
NVRAM_SRC="${NVRAM_WIFI:-}"
NVRAM_DST="$INITRAMFS_SRC/lib/firmware/mediatek/mt6853/WIFI"
if [ -n "$NVRAM_SRC" ] && [ -s "$NVRAM_SRC" ]; then
    mkdir -p "$(dirname -- "$NVRAM_DST")"
    cp -- "$NVRAM_SRC" "$NVRAM_DST"
    echo "  NVRAM: $(stat -c %s "$NVRAM_DST") bytes from NVRAM_WIFI"
else
    echo "  NVRAM: NVRAM_WIFI not set or empty, Wi-Fi will run on driver defaults"
fi
# busybox has no nl80211 client; ship our own so V
# (wiphy/scan) can be checked from the serial console.
"$SCRIPT_DIR/build-pecm30-wlan-tool.sh"
# kexec is how a new kernel gets tested without a USB round trip and without
# touching any partition, so the loader has to travel with the initramfs.
"$SCRIPT_DIR/build-pecm30-kexec-tool.sh"
"$SCRIPT_DIR/build-initramfs.sh" "$INITRAMFS_SRC" "$INITRAMFS_OUT"
echo "  Initramfs size: $(stat -c %s "$INITRAMFS_OUT") bytes"

# Package a copy so repeated builds keep the raw kbuild DTB untouched.
PACKAGED_DTB="$PROJECT_ROOT/out/mt6853-pecm30-boot.dtb"
cp -- "$DTB_BIN" "$PACKAGED_DTB"

# Inject initrd start and end into DTB /chosen
RAMDISK_START="0x47c80000"
RAMDISK_SIZE="$(stat -c %s "$INITRAMFS_OUT")"
RAMDISK_END="$(printf "0x%x" $((RAMDISK_START + RAMDISK_SIZE)))"
echo "  Injecting /chosen initrd into DTB: $RAMDISK_START .. $RAMDISK_END"
fdtput -t x "$PACKAGED_DTB" /chosen linux,initrd-start 0x0 "$RAMDISK_START"
fdtput -t x "$PACKAGED_DTB" /chosen linux,initrd-end 0x0 "$RAMDISK_END"

# Pad DTB with 128KB (0x20000) extra space
echo "  Padding DTB with 128KB free space..."
dtc -I dtb -O dtb -p 0x20000 -o "$PACKAGED_DTB.padded" "$PACKAGED_DTB"
mv -f "$PACKAGED_DTB.padded" "$PACKAGED_DTB"
echo "  Padded DTB size: $(stat -c %s "$PACKAGED_DTB") bytes"

# 4. Package Android Boot Image v2
echo "[4/5] Creating boot image with mkbootimg..."
mkbootimg \
    --header_version "$HEADER_VERSION" \
    --pagesize "$PAGE_SIZE" \
    --base "$BASE_ADDR" \
    --kernel "$KERNEL_BIN" \
    --kernel_offset "$KERNEL_OFFSET" \
    --ramdisk "$INITRAMFS_OUT" \
    --ramdisk_offset "$RAMDISK_OFFSET" \
    --tags_offset "$TAGS_OFFSET" \
    --dtb "$PACKAGED_DTB" \
    --dtb_offset "$DTB_OFFSET" \
    --cmdline "$CMDLINE" \
    --output "$BOOT_IMG"

echo "=== Generated $BOOT_IMG ==="
echo "Verifying header layout with unpack_bootimg:"
unpack_bootimg --boot_img "$BOOT_IMG" --out /tmp/boot-verify-tmp >/dev/null
echo "  Kernel load:  $BASE_ADDR + $KERNEL_OFFSET"
echo "  Ramdisk load: $BASE_ADDR + $RAMDISK_OFFSET"
echo "  DTB load:     $BASE_ADDR + $DTB_OFFSET"
rm -rf /tmp/boot-verify-tmp

# 5. Refresh the shipped .config and update SHA256SUMS
echo "[5/5] Refreshing exported kernel config..."
cp -- "$OUT_DIR/.config" "$ARTIFACTS_DIR/pecm30-v7.3.config"
(
    cd "$ARTIFACTS_DIR"
    sha256sum boot-mainline.img pecm30-v7.3.config > SHA256SUMS
)
echo "Updated $ARTIFACTS_DIR/SHA256SUMS:"
cat "$ARTIFACTS_DIR/SHA256SUMS"
echo "=== Done ==="
