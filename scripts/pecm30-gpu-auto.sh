#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

export PATH=/bin:/sbin:/usr/bin:/usr/sbin

log()
{
	printf '[pecm30-gpu-auto] %s\n' "$*"
	printf '<6>[pecm30-gpu-auto] %s\n' "$*" > /dev/kmsg
}

for attempt in $(seq 1 60); do
	[ -c /dev/dri/card0 ] && break
	sleep 1
done
[ -c /dev/dri/card0 ] || { log 'native DRM card not ready'; exit 1; }
# Let the initial native console modeset finish before taking DRM master.
sleep 2

for module in clk-mt6853-gpu drm_shmem_helper gpu-sched panfrost; do
	if ! insmod "/bin/$module.ko"; then
		log "failed to load $module"
		exit 1
	fi
done
log 'Panfrost loaded; AFBC enabled by default'

mkdir -p /tmp/pecm30-gpu
cd /tmp/pecm30-gpu || exit 1
if /opt/pecm30-gpu/bin/pecm30-gpu-render-run > /run/pecm30-gpu-afbc.log 2>&1; then
	log 'AFBC shader pixel check passed'
else
	log 'AFBC shader pixel check failed; see /run/pecm30-gpu-afbc.log'
	exit 1
fi

log 'GPU ready; keeping the native DRM console active'
