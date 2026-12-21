#!/bin/sh
# Run the md1rom loader / HS1 / HS2 handover from the initramfs, without any
# userspace.  Everything md-loader needs is looked up by GPT partition name:
#   md1img  -> /dev/disk/by-partlabel/md1img   (MD image container)
#   nvdata  -> /mnt/nvdata                     (NVRAM/APRDEB files, read-only)
#   vendor  -> /vendor                         (vendor firmware files, read-only)

LOG=${LOG:-/run/md-early.log}
mkdir -p /dev/disk/by-partlabel /mnt/nvdata /vendor /mnt/protect1 /mnt/protect2 /mnt/nvcfg

log() { echo "[md-early] $*" | tee -a "$LOG" >/dev/console; }

part_dev() {
	label=$1
	for uevent in /sys/class/block/*/uevent; do
		[ -r "$uevent" ] || continue
		devname=$(sed -n 's/^DEVNAME=//p' "$uevent")
		partname=$(sed -n 's/^PARTNAME=//p' "$uevent")
		[ -n "$devname" ] && [ "$partname" = "$label" ] || continue
		[ -b "/dev/$devname" ] || continue
		echo "/dev/$devname"
		return 0
	done
	return 1
}

link_part() {
	label=$1
	dev=$(part_dev "$label") || { log "partition $label not found"; return 1; }
	ln -sf "$dev" "/dev/disk/by-partlabel/$label"
	log "partition $label -> $dev"
	echo "$dev"
}

mount_ro() {
	dev=$1
	dir=$2
	for fs in ext4 f2fs; do
		if mount -t "$fs" -o ro "$dev" "$dir" 2>/dev/null; then
			log "mounted $dev ($fs, ro) on $dir"
			return 0
		fi
	done
	log "failed to mount $dev on $dir"
	return 1
}

link_part md1img >/dev/null

nv=$(link_part nvdata 2>/dev/null | tail -n 1)
[ -n "$nv" ] && mount_ro "$nv" /mnt/nvdata

vd=$(link_part vendor 2>/dev/null | tail -n 1)
[ -n "$vd" ] && mount_ro "$vd" /vendor

# MD asks for X:\ (protect1), Y:\ (protect2) and S:\ (nvcfg) during the
# runtime/NV phase; without them it retries forever and then asserts
# (exception/clearq).  Mount them read-only like nvdata.
for pair in protect1:/mnt/protect1 protect2:/mnt/protect2 nvcfg:/mnt/nvcfg; do
	label=${pair%%:*}
	dir=${pair#*:}
	dev=$(link_part "$label" 2>/dev/null | tail -n 1)
	[ -n "$dev" ] && mount_ro "$dev" "$dir"
done

if [ -r /mnt/nvdata/md/NVRAM ] && [ -r /mnt/protect1/md ]; then
	log "nvdata/protect1 look sane (NVRAM + MTCS present)"
	fs_skip=0
else
	log "WARN: /mnt/nvdata/md/NVRAM or /mnt/protect1/md missing, running with fs_skip_nvram=1"
	fs_skip=1
fi

log "loading md-loader"
dmesg -C
insmod /lib/firmware/pecm30-md-loader.ko \
	inspect=1 release=1 hs1_action=2 poll_ms=180000 \
	service=1 service_ms=0 service_poll_ms=2 sys_done_force=0 \
	fs_seq_mode=2 fs_stream_chunk=3456 fs_read_cap=0 fs_skip_nvram=$fs_skip \
	ccif_kick_mode=1 ccif_kick_wait_us=0 ccb_init=1 ccb_guard=0 \
	ctl4_reply=1
log "insmod returned $?"
dmesg > /run/md-early-dmesg.log
grep -E "pecm30-md-loader|scp-pwr|pecm30-scp-probe" /run/md-early-dmesg.log | tail -n 120 | tee -a "$LOG" > /dev/console
log "md-early done"
