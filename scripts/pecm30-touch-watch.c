// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Observe real evdev multitouch frames without injecting input. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

struct contact {
	int id, x, y, pressure;
};

static volatile sig_atomic_t stopped;

static void stop(int signal_number)
{
	(void)signal_number;
	stopped = 1;
}

static long long milliseconds(void)
{
	struct timespec now;
	if (clock_gettime(CLOCK_MONOTONIC, &now))
		exit(2);
	return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

int main(int argc, char **argv)
{
	struct contact contacts[10];
	struct input_absinfo x_range, y_range, slots;
	char path[256], name[256], *end;
	unsigned int frames = 0, begins = 0, ends = 0, peak = 0, active = 0;
	bool dropped = false, invalid = false;
	int fd = -1, slot = 0;
	long duration;

	if (argc != 2)
		return 2;
	errno = 0;
	duration = strtol(argv[1], &end, 10);
	if (errno || *end || duration < 5 || duration > 900)
		return 2;
	setvbuf(stdout, NULL, _IOLBF, 0);
	for (unsigned int i = 0; i < 10; i++)
		contacts[i] = (struct contact){.id = -1};
	DIR *directory = opendir("/sys/class/input");
	if (!directory) {
		perror("opendir input");
		return 2;
	}
	struct dirent *entry;
	while ((entry = readdir(directory))) {
		if (strncmp(entry->d_name, "event", 5))
			continue;
		if (snprintf(path, sizeof(path), "/sys/class/input/%s/device/name",
			     entry->d_name) >= (int)sizeof(path))
			continue;
		FILE *file = fopen(path, "r");
		if (!file)
			continue;
		bool match = fgets(name, sizeof(name), file) &&
			!strcmp(name, "Novatek NT36672C touchscreen\n");
		fclose(file);
		if (!match)
			continue;
		if (snprintf(path, sizeof(path), "/dev/input/%s", entry->d_name)
		    >= (int)sizeof(path))
			break;
		printf("{\"kind\":\"opening\",\"device\":\"%s\"}\n", path);
		fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
		break;
	}
	closedir(directory);
	if (fd < 0) {
		fprintf(stderr, "Touch evdev unavailable: %s\n", strerror(errno));
		return 2;
	}
	if (ioctl(fd, EVIOCGABS(ABS_MT_SLOT), &slots) || slots.minimum != 0 ||
	    slots.maximum != 9 || ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x_range) ||
	    ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y_range)) {
		fprintf(stderr, "Unexpected multitouch capabilities\n");
		close(fd);
		return 2;
	}
	printf("{\"kind\":\"ready\",\"x\":[%d,%d],\"y\":[%d,%d],\"slots\":10}\n",
	       x_range.minimum, x_range.maximum, y_range.minimum, y_range.maximum);
	signal(SIGINT, stop);
	signal(SIGTERM, stop);
	long long start = milliseconds();
	while (!stopped && milliseconds() - start < duration * 1000) {
		struct pollfd poll_fd = {.fd = fd, .events = POLLIN};
		int result = poll(&poll_fd, 1, 250);
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0 || poll_fd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
			invalid = true;
			break;
		}
		if (!result)
			continue;
		struct input_event events[64];
		ssize_t bytes = read(fd, events, sizeof(events));
		if (bytes < 0 && (errno == EINTR || errno == EAGAIN))
			continue;
		if (bytes <= 0 || bytes % sizeof(events[0])) {
			invalid = true;
			break;
		}
		for (unsigned int i = 0; i < (unsigned int)bytes / sizeof(events[0]); i++) {
			struct input_event *event = &events[i];
			if (event->type == EV_SYN && event->code == SYN_DROPPED) {
				dropped = true;
				stopped = 1;
				break;
			}
			if (event->type == EV_ABS) {
				if (event->code == ABS_MT_SLOT) {
					slot = event->value;
					if (slot < 0 || slot > 9) {
						invalid = true;
						stopped = 1;
						break;
					}
				} else if (event->code == ABS_MT_TRACKING_ID) {
					if (event->value >= 0 && contacts[slot].id < 0)
						begins++;
					if (event->value < 0 && contacts[slot].id >= 0)
						ends++;
					contacts[slot].id = event->value;
				} else if (event->code == ABS_MT_POSITION_X) {
					contacts[slot].x = event->value;
				} else if (event->code == ABS_MT_POSITION_Y) {
					contacts[slot].y = event->value;
				} else if (event->code == ABS_MT_PRESSURE) {
					contacts[slot].pressure = event->value;
				}
			}
			if (event->type != EV_SYN || event->code != SYN_REPORT)
				continue;
			frames++;
			active = 0;
			printf("{\"kind\":\"frame\",\"ms\":%lld,\"contacts\":[", milliseconds() - start);
			for (unsigned int j = 0; j < 10; j++) {
				struct contact *contact = &contacts[j];
				if (contact->id < 0)
					continue;
				if (contact->x < x_range.minimum || contact->x > x_range.maximum ||
				    contact->y < y_range.minimum || contact->y > y_range.maximum)
					invalid = true;
				printf("%s{\"slot\":%u,\"id\":%d,\"x\":%d,\"y\":%d,\"pressure\":%d}",
				       active ? "," : "", j, contact->id, contact->x,
				       contact->y, contact->pressure);
				active++;
			}
			puts("]}");
			if (active > peak)
				peak = active;
		}
	}
	close(fd);
	printf("{\"kind\":\"summary\",\"frames\":%u,\"begins\":%u,\"ends\":%u,"
	       "\"peak_contacts\":%u,\"final_active\":%u,\"syn_dropped\":%s,\"invalid\":%s}\n",
	       frames, begins, ends, peak, active, dropped ? "true" : "false",
	       invalid ? "true" : "false");
	return frames && begins && begins == ends && !active && !dropped && !invalid ? 0 : 1;
}
