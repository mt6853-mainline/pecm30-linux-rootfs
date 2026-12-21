// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/*
 * pecm30-vibrate - play a force-feedback rumble effect on the MT6359 VIBR
 * haptic device from the bring-up initramfs.
 *
 *   pecm30-vibrate [-t MS] [-m MAGNITUDE] [-d DEVICE]
 *
 * The vibrator is an ERM wired straight to the MT6359 "vibr" LDO, so the only
 * movable part is the rail voltage: the regulator-haptic driver maps the
 * effect magnitude onto min..max-microvolt. Defaults: 250 ms, magnitude 0xffff
 * (full strength), auto-detected input device.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static int has_rumble(int fd)
{
	unsigned long ff[8] = { 0 };

	if (ioctl(fd, EVIOCGBIT(EV_FF, sizeof(ff)), ff) < 0)
		return 0;
	return !!(ff[FF_RUMBLE / (8 * sizeof(unsigned long))] &
		  (1UL << (FF_RUMBLE % (8 * sizeof(unsigned long)))));
}

static int find_device(const char *want, char *path, size_t path_len)
{
	struct dirent *entry;
	DIR *dir = opendir("/dev/input");

	if (!dir)
		return -1;

	while ((entry = readdir(dir))) {
		char full[128], name[256] = "";
		int fd;

		if (strncmp(entry->d_name, "event", 5))
			continue;
		snprintf(full, sizeof(full), "/dev/input/%s", entry->d_name);
		fd = open(full, O_RDWR);
		if (fd < 0)
			continue;
		if (ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name) < 0)
			name[0] = '\0';
		if (want ? !strstr(name, want) : !has_rumble(fd)) {
			close(fd);
			continue;
		}
		close(fd);
		snprintf(path, path_len, "%s", full);
		printf("%s: \"%s\"\n", full, name);
		closedir(dir);
		return 0;
	}
	closedir(dir);
	return -1;
}

static int send_event(int fd, unsigned int type, unsigned int code, int value)
{
	struct input_event event = {
		.type = type,
		.code = code,
		.value = value,
	};

	return write(fd, &event, sizeof(event)) == sizeof(event) ? 0 : -1;
}

int main(int argc, char **argv)
{
	struct ff_effect effect = {
		.type = FF_RUMBLE,
		.id = -1,
	};
	unsigned int ms = 250, magnitude = 0xffff;
	char path[128] = "";
	const char *want = NULL;
	int fd, opt, ret = 1;

	while ((opt = getopt(argc, argv, "t:m:d:")) != -1) {
		switch (opt) {
		case 't':
			ms = strtoul(optarg, NULL, 0);
			break;
		case 'm':
			magnitude = strtoul(optarg, NULL, 0);
			break;
		case 'd':
			want = optarg;
			break;
		default:
			fprintf(stderr, "usage: %s [-t ms] [-m magnitude] [-d name]\n",
				argv[0]);
			return 2;
		}
	}

	if (find_device(want, path, sizeof(path))) {
		fprintf(stderr, "no force-feedback input device found\n");
		return 1;
	}

	fd = open(path, O_RDWR);
	if (fd < 0) {
		perror(path);
		return 1;
	}

	effect.replay.length = ms ? ms : 1;
	effect.replay.delay = 0;
	effect.u.rumble.strong_magnitude = magnitude;
	effect.u.rumble.weak_magnitude = magnitude;

	if (ioctl(fd, EVIOCSFF, &effect) < 0) {
		perror("EVIOCSFF");
		goto out;
	}

	printf("effect %d, %u ms, magnitude 0x%04x\n", effect.id, ms, magnitude);
	if (send_event(fd, EV_FF, effect.id, 1)) {
		perror("play");
		goto erase;
	}
	usleep((useconds_t)ms * 1000 + 200000);
	send_event(fd, EV_FF, effect.id, 0);
	ret = 0;

erase:
	ioctl(fd, EVIOCRMFF, effect.id);
out:
	close(fd);
	return ret;
}
