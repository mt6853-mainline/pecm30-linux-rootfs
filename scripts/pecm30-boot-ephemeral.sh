#!/bin/bash
# Boot an ephemeral PECM30 boot image from the currently running mainline
# Linux (WLAN SSH): TOPRGU soft reset -> Android adb -> fastboot boot.
set -euo pipefail
SERIAL=PECM30TEST000001
IP=${IP:-192.0.2.159}
IMG=$1

ssh -o ConnectTimeout=3 alarm@$IP 'sudo -n python3 -c "import mmap,os,struct; fd=os.open(\"/dev/mem\", os.O_RDWR|os.O_SYNC); m=mmap.mmap(fd,4096,offset=0x10007000); m[0x14:0x18]=struct.pack(\"<I\",0x1209)"' || true
for i in $(seq 1 90); do
  if adb devices | grep -q "^$SERIAL"; then
    adb -s $SERIAL reboot bootloader
    break
  fi
  if fastboot devices | grep -q "^$SERIAL"; then break; fi
  sleep 2
done
for i in $(seq 1 60); do
  if fastboot devices | grep -q "^$SERIAL"; then break; fi
  sleep 2
done
fastboot devices | grep -q "^$SERIAL"
fastboot boot "$IMG"
