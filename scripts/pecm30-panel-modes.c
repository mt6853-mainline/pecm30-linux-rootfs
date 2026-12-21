// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/* Native KMS mode test. Restore the original scanout before releasing master. */
#include <drm.h>
#include <drm_mode.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#define PTR(p) ((uint64_t)(uintptr_t)(p))
#define MAX_OBJECTS 64

static int measure(int fd)
{
	union drm_wait_vblank v = { 0 };
	unsigned int first = 0;
	double start = 0, end;

	for (unsigned int i = 0; i <= 180; i++) {
		memset(&v, 0, sizeof(v));
		v.request.type = _DRM_VBLANK_RELATIVE;
		v.request.sequence = 1;
		if (ioctl(fd, DRM_IOCTL_WAIT_VBLANK, &v))
			return -1;
		if (!i) {
			first = v.reply.sequence;
			start = v.reply.tval_sec + v.reply.tval_usec / 1000000.0;
		}
	}
	end = v.reply.tval_sec + v.reply.tval_usec / 1000000.0;
	if (end <= start || v.reply.sequence - first < 180) {
		errno = EIO;
		return -1;
	}
	printf("%u vblanks in %.6f s: %.3f Hz\n", v.reply.sequence - first,
	       end - start, (v.reply.sequence - first) / (end - start));
	return 0;
}

int main(int argc, char **argv)
{
	uint32_t crtcs[MAX_OBJECTS], connectors[MAX_OBJECTS];
	struct drm_mode_modeinfo modes[MAX_OBJECTS], selected = { 0 };
	struct drm_mode_card_res res = {
		.crtc_id_ptr = PTR(crtcs), .count_crtcs = MAX_OBJECTS,
		.connector_id_ptr = PTR(connectors), .count_connectors = MAX_OBJECTS,
	};
	struct drm_mode_get_connector con = { 0 };
	struct drm_mode_get_encoder enc = { 0 };
	struct drm_mode_crtc saved = { 0 }, crtc;
	struct drm_mode_create_dumb dumb = { .width = 1080, .height = 2400, .bpp = 32 };
	struct drm_mode_map_dumb map = { 0 };
	struct drm_mode_fb_cmd fb = { .width = 1080, .height = 2400, .bpp = 32, .depth = 24 };
	struct drm_mode_destroy_dumb destroy = { 0 };
	uint32_t *pixels = MAP_FAILED;
	char name[32] = { 0 };
	struct drm_version ver = { .name = name, .name_len = sizeof(name) - 1 };
	int target, ret = 1, fd;
	bool changed = false;

	if (argc != 2 || (strcmp(argv[1], "60") && strcmp(argv[1], "90"))) {
		fprintf(stderr, "Usage: %s 60|90 (nominal BOE mode)\n", argv[0]);
		return 2;
	}
	target = atoi(argv[1]);
	fd = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
	if (fd < 0 || ioctl(fd, DRM_IOCTL_VERSION, &ver) || strcmp(name, "mediatek") ||
	    ioctl(fd, DRM_IOCTL_SET_MASTER, 0) ||
	    ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res))
		goto fail;
	if (res.count_crtcs > MAX_OBJECTS || res.count_connectors > MAX_OBJECTS)
		goto fail;

	for (unsigned int i = 0; i < res.count_connectors; i++) {
		memset(&con, 0, sizeof(con));
		con.connector_id = connectors[i];
		con.modes_ptr = PTR(modes);
		con.count_modes = MAX_OBJECTS;
		if (ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &con))
			goto fail;
		if (con.connection == 1 && con.connector_type == DRM_MODE_CONNECTOR_DSI)
			break;
	}
	if (con.connection != 1 || con.connector_type != DRM_MODE_CONNECTOR_DSI ||
	    con.count_modes > MAX_OBJECTS)
		goto fail;
	for (unsigned int i = 0; i < con.count_modes; i++) {
		printf("mode: %s clock=%u htotal=%u vtotal=%u refresh=%u\n",
		       modes[i].name, modes[i].clock, modes[i].htotal,
		       modes[i].vtotal, modes[i].vrefresh);
		if (modes[i].hdisplay == 1080 && modes[i].vdisplay == 2400 &&
		    modes[i].vtotal == (target == 90 ? 2468 : 3695))
			selected = modes[i];
	}
	if (!selected.clock)
		goto fail;
	enc.encoder_id = con.encoder_id;
	if (ioctl(fd, DRM_IOCTL_MODE_GETENCODER, &enc))
		goto fail;
	saved.crtc_id = enc.crtc_id;
	if (ioctl(fd, DRM_IOCTL_MODE_GETCRTC, &saved) || !saved.mode_valid)
		goto fail;
	if (ioctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &dumb))
		goto fail;
	map.handle = dumb.handle;
	if (ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map))
		goto fail;
	pixels = mmap(NULL, dumb.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
	if (pixels == MAP_FAILED)
		goto fail;
	for (unsigned int y = 0; y < dumb.height; y++)
		for (unsigned int x = 0; x < dumb.width; x++) {
			static const uint32_t colors[] = {
				0xff0000, 0x00ff00, 0x0000ff, 0xffffff, 0x808080, 0x000000,
			};
			pixels[y * (dumb.pitch / 4) + x] = colors[x * 6 / dumb.width];
		}
	fb.pitch = dumb.pitch;
	fb.handle = dumb.handle;
	if (ioctl(fd, DRM_IOCTL_MODE_ADDFB, &fb))
		goto fail;
	crtc = saved;
	crtc.set_connectors_ptr = PTR(&con.connector_id);
	crtc.count_connectors = 1;
	crtc.fb_id = fb.fb_id;
	crtc.x = 0;
	crtc.y = 0;
	crtc.mode = selected;
	if (ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &crtc))
		goto fail;
	changed = true;
	printf("native KMS selected nominal %d Hz\n", target);
	if (measure(fd))
		goto fail;
	ret = 0;
fail:
	if (ret)
		perror("native KMS test");
	if (changed) {
		saved.set_connectors_ptr = PTR(&con.connector_id);
		saved.count_connectors = 1;
		if (ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &saved)) {
			perror("restore KMS");
			ret = 1;
		} else {
			puts("restored original KMS scanout");
			if (measure(fd))
				ret = 1;
		}
	}
	if (fb.fb_id)
		ioctl(fd, DRM_IOCTL_MODE_RMFB, &fb.fb_id);
	if (pixels != MAP_FAILED)
		munmap(pixels, dumb.size);
	if (dumb.handle) {
		destroy.handle = dumb.handle;
		ioctl(fd, DRM_IOCTL_MODE_DESTROY_DUMB, &destroy);
	}
	if (fd >= 0)
		close(fd);
	return ret;
}
