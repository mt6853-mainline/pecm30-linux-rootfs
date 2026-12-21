// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

#include <drm/drm.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(void)
{
	char name[32] = { 0 };
	struct drm_version version = { .name = name, .name_len = sizeof(name) - 1 };
	union drm_wait_vblank vblank = { 0 };
	unsigned int first, last;
	double start, end;
	int fd = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);

	if (fd < 0 || ioctl(fd, DRM_IOCTL_VERSION, &version)) {
		perror("DRM version");
		return 1;
	}
	if (strncmp(name, "mediatek", 8)) {
		fprintf(stderr, "Unexpected DRM driver: %s\n", name);
		return 2;
	}
	printf("DRM driver: %s\n", name);
	for (unsigned int i = 0; i <= 180; i++) {
		memset(&vblank, 0, sizeof(vblank));
		vblank.request.type = _DRM_VBLANK_RELATIVE;
		vblank.request.sequence = 1;
		if (ioctl(fd, DRM_IOCTL_WAIT_VBLANK, &vblank)) {
			perror("DRM wait vblank");
			return 3;
		}
		if (!i) {
			first = vblank.reply.sequence;
			start = vblank.reply.tval_sec + vblank.reply.tval_usec / 1000000.0;
		}
	}
	last = vblank.reply.sequence;
	end = vblank.reply.tval_sec + vblank.reply.tval_usec / 1000000.0;
	if (last - first < 180 || end <= start)
		return 4;
	printf("%u vblanks in %.6f s: %.3f Hz (sequence %u -> %u)\n",
	       last - first, end - start, (last - first) / (end - start), first, last);
	close(fd);
	return 0;
}
