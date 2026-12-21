// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/*
 * Mali-G57 JM bring-up through Panfrost's public UAPI, without shader code.
 * Job header and Write Value layout: Mesa 24.3.0, panfrost genxml/v7.xml.
 */
#include <drm.h>
#include <panfrost_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define PTR(p) ((uint64_t)(uintptr_t)(p))

static int param(int fd, unsigned int id, uint64_t *value)
{
	struct drm_panfrost_get_param p = { .param = id };
	int ret = ioctl(fd, DRM_IOCTL_PANFROST_GET_PARAM, &p);

	*value = p.value;
	return ret;
}

static int job(int fd, struct drm_panfrost_create_bo *bo, volatile uint32_t *cpu,
	       unsigned int type, uint64_t value)
{
	struct drm_panfrost_submit submit = {
		.jc = bo->offset, .bo_handles = PTR(&bo->handle), .bo_handle_count = 1,
	};
	struct drm_panfrost_wait_bo wait = { .handle = bo->handle };
	struct timespec now;
	volatile uint64_t *result = (volatile uint64_t *)(cpu + 64);

	memset((void *)cpu, 0, 4096);
	/* 64-bit descriptor, type, index 1. Payload starts at byte 32. */
	cpu[4] = 1 | (type << 1) | (1 << 16);
	if (type == 2) {
		uint64_t address = bo->offset + 256;

		cpu[8] = address;
		cpu[9] = address >> 32;
		cpu[10] = 7; /* Immediate 64 */
		cpu[12] = value;
		cpu[13] = value >> 32;
	}
	__sync_synchronize();
	if (ioctl(fd, DRM_IOCTL_PANFROST_SUBMIT, &submit))
		return -1;
	if (clock_gettime(CLOCK_MONOTONIC, &now))
		return -1;
	wait.timeout_ns = (int64_t)now.tv_sec * 1000000000 + now.tv_nsec + 5000000000;
	if (ioctl(fd, DRM_IOCTL_PANFROST_WAIT_BO, &wait))
		return -1;
	__sync_synchronize();
	printf("job type=%u status=0x%x result=0x%016" PRIx64 "\n", type, cpu[0], *result);
	if (cpu[0] != 1 || (type == 2 && *result != value)) {
		errno = EIO;
		return -1;
	}
	return 0;
}

int main(void)
{
	struct drm_panfrost_create_bo bo = { .size = 4096 };
	struct drm_panfrost_mmap_bo map = { 0 };
	struct drm_gem_close gem = { 0 };
	volatile uint32_t *cpu = MAP_FAILED;
	char path[64], name[32] = { 0 };
	uint64_t id, revision, shaders;
	int fd = -1, ret = 1;

	for (unsigned int i = 128; i < 136; i++) {
		struct drm_version ver = { .name = name, .name_len = sizeof(name) - 1 };

		snprintf(path, sizeof(path), "/dev/dri/renderD%u", i);
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;
		memset(name, 0, sizeof(name));
		if (!ioctl(fd, DRM_IOCTL_VERSION, &ver) && !strcmp(name, "panfrost"))
			break;
		close(fd);
		fd = -1;
	}
	if (fd < 0 || param(fd, DRM_PANFROST_PARAM_GPU_PROD_ID, &id) ||
	    param(fd, DRM_PANFROST_PARAM_GPU_REVISION, &revision) ||
	    param(fd, DRM_PANFROST_PARAM_SHADER_PRESENT, &shaders))
		goto fail;
	printf("%s: Panfrost GPU=0x%04" PRIx64 " revision=0x%04" PRIx64
	       " shaders=0x%" PRIx64 "\n", path, id, revision, shaders);
	if (id != 0x9093 || __builtin_popcountll(shaders) != 3) {
		fprintf(stderr, "Expected PECM30 Mali-G57 MC3\n");
		goto fail;
	}
	if (ioctl(fd, DRM_IOCTL_PANFROST_CREATE_BO, &bo))
		goto fail;
	map.handle = bo.handle;
	if (ioctl(fd, DRM_IOCTL_PANFROST_MMAP_BO, &map))
		goto fail;
	cpu = mmap(NULL, bo.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, map.offset);
	if (cpu == MAP_FAILED)
		goto fail;
	if (job(fd, &bo, cpu, 1, 0))
		goto fail;
	for (unsigned int i = 0; i < 10; i++) {
		if (job(fd, &bo, cpu, 2, UINT64_C(0xc0de000012345600) + i))
			goto fail;
		/* Leave enough idle time for runtime PM before the next submit. */
		sleep(1);
	}
	puts("PASS: NULL and 10 GPU Write Value jobs completed with exact readback");
	ret = 0;
fail:
	if (ret)
		perror("Panfrost smoke test");
	if (cpu != MAP_FAILED)
		munmap((void *)cpu, bo.size);
	if (bo.handle) {
		gem.handle = bo.handle;
		ioctl(fd, DRM_IOCTL_GEM_CLOSE, &gem);
	}
	if (fd >= 0)
		close(fd);
	return ret;
}
