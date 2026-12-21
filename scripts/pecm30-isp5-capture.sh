#!/bin/bash
# Reload the camera module stack in the proven order and run an ISP5 capture.
# Usage: pecm30-isp5-capture.sh [frames] [out.raw] [extra insmod args]
set -e
HOST=${HOST:-alarm@192.0.2.159}
FRAMES=${1:-3}
OUT=${2:-/home/alarm/isp5-t.raw}
EXTRA=${3:-debug=1}
KO=${KO:-linux/drivers/media/platform/mediatek/isp/mtk-isp5.ko}
[ -f "$KO" ] && scp -q "$KO" "$HOST:/home/alarm/mtk-isp5.ko"
ssh "$HOST" "sudo -n bash -s" <<RS
M=/usr/lib/modules/7.3.0-00055-g3eb8974ab7f6-dirty/kernel/drivers/media
rmmod mtk_isp5 2>/dev/null; rmmod mtk_camsv 2>/dev/null; rmmod dw9719 2>/dev/null
rmmod ov16a10 2>/dev/null; rmmod imx355 2>/dev/null
insmod /home/alarm/imx355.ko
insmod \$M/i2c/ov16a10.ko
insmod \$M/i2c/dw9719.ko
insmod \$M/platform/mediatek/mtk-camsv.ko
insmod /home/alarm/mtk-isp5.ko $EXTRA
sleep 1
# Default IMGO format is unpacked 16-bit RG10 (mtk-isp5 unpacked=1); pass
# PIXFMT=pRAA (and insmod unpacked=0) to get the old 10-bit packed le10.
timeout 25 v4l2-ctl -d /dev/video1 --set-fmt-video=width=3264,height=1840,pixelformat=${PIXFMT:-RG10} \
  --stream-mmap=4 --stream-count=$FRAMES --stream-to=$OUT || echo "capture rc=\$?"
ls -l $OUT 2>/dev/null || true
RS
