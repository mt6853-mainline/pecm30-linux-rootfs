#!/bin/bash
# Reload the camera module stack and capture the ISP5 RRZO node (/dev/video2,
# 2128x1200, stride 4000) — the downscaled second output of the same pipeline.
# Usage: pecm30-isp5-rrzo-capture.sh [frames] [out.raw] [extra insmod args]
set -e
HOST=${HOST:-alarm@192.0.2.159}
FRAMES=${1:-3}
OUT=${2:-/home/alarm/isp5-rrzo.raw}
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
timeout 25 v4l2-ctl -d /dev/video2 --set-fmt-video=width=2128,height=1200,pixelformat=pRAA \
  --stream-mmap=4 --stream-count=$FRAMES --stream-to=$OUT || echo "capture rc=\$?"
ls -l $OUT 2>/dev/null || true
RS
