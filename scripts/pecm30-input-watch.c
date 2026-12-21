// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Read-only evdev capture for the three physical PECM30 keys. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#define MAX_DEVICES 32
#define BITS_PER_LONG (8 * sizeof(unsigned long))
static const unsigned int codes[] = {KEY_POWER, KEY_VOLUMEUP, KEY_VOLUMEDOWN};
static unsigned int presses[3], releases[3], repeats[3], unmatched[3];
static bool down[MAX_DEVICES][3], dropped;

static long long milliseconds(void)
{
	struct timespec now;
	if (clock_gettime(CLOCK_MONOTONIC, &now))
		exit(2);
	return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void string(const char *value)
{
	putchar('"');
	for (; *value; value++) {
		unsigned char ch = *value;
		if (ch == '"' || ch == '\\')
			printf("\\%c", ch);
		else if (ch < 32)
			printf("\\u%04x", ch);
		else
			putchar(ch);
	}
	putchar('"');
}

static bool complete(void)
{
	for (unsigned int key = 0; key < 3; key++)
		if (releases[key] < 3)
			return false;
	return true;
}

int main(int argc, char **argv)
{
	struct pollfd fds[MAX_DEVICES];
	char paths[MAX_DEVICES][128];
	unsigned int count = 0;
	char *end;
	long duration;
	long long start;
	if (argc != 2)
		return 2;
	errno = 0;
	duration = strtol(argv[1], &end, 10);
	if (errno || *end || duration < 10 || duration > 1200)
		return 2;
	setvbuf(stdout, NULL, _IOLBF, 0);
	DIR *directory = opendir("/dev/input");
	if (!directory) {
		perror("opendir /dev/input");
		return 2;
	}
	struct dirent *entry;
	while ((entry = readdir(directory)) && count < MAX_DEVICES) {
		unsigned long bits[(KEY_MAX + BITS_PER_LONG) / BITS_PER_LONG] = {};
		char name[256] = {};
		bool relevant = false;
		if (strncmp(entry->d_name, "event", 5))
			continue;
		if (snprintf(paths[count], sizeof(paths[count]), "/dev/input/%s", entry->d_name)
		    >= (int)sizeof(paths[count]))
			continue;
		int fd = open(paths[count], O_RDONLY | O_NONBLOCK | O_CLOEXEC);
		if (fd < 0)
			continue;
		if (ioctl(fd, EVIOCGBIT(EV_KEY, sizeof(bits)), bits) >= 0)
			for (unsigned int key = 0; key < 3; key++)
				relevant |= !!(bits[codes[key] / BITS_PER_LONG] &
					       (1UL << (codes[key] % BITS_PER_LONG)));
		if (!relevant) {
			close(fd);
			continue;
		}
		ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name);
		printf("{\"kind\":\"device\",\"path\":");
		string(paths[count]);
		printf(",\"name\":");
		string(name);
		puts("}");
		fds[count++] = (struct pollfd){.fd = fd, .events = POLLIN};
	}
	closedir(directory);
	if (!count)
		return 2;
	start = milliseconds();
	printf("{\"kind\":\"ready\",\"devices\":%u,\"duration\":%ld}\n", count, duration);
	while (!complete() && milliseconds() - start < duration * 1000) {
		int ready = poll(fds, count, 250);
		if (ready < 0) {
			if (errno == EINTR)
				continue;
			return 2;
		}
		for (unsigned int dev = 0; dev < count; dev++) {
			if (fds[dev].revents & (POLLERR | POLLHUP | POLLNVAL))
				return 2;
			if (!(fds[dev].revents & POLLIN))
				continue;
			struct input_event events[32];
			ssize_t size = read(fds[dev].fd, events, sizeof(events));
			if (size < 0 && (errno == EAGAIN || errno == EINTR))
				continue;
			if (size <= 0 || size % sizeof(events[0]))
				return 2;
			for (unsigned int i = 0; i < size / sizeof(events[0]); i++) {
				struct input_event *event = &events[i];
				if (event->type == EV_SYN && event->code == SYN_DROPPED) {
					dropped = true;
					puts("{\"kind\":\"syn_dropped\"}");
				}
				if (event->type != EV_KEY)
					continue;
				printf("{\"kind\":\"key\",\"ms\":%lld,\"device\":", milliseconds() - start);
				string(paths[dev]);
				printf(",\"code\":%u,\"value\":%d}\n", event->code, event->value);
				for (unsigned int key = 0; key < 3; key++) {
					if (event->code != codes[key])
						continue;
					if (event->value == 1) {
						if (down[dev][key])
							unmatched[key]++;
						else
							presses[key]++;
						down[dev][key] = true;
					} else if (!event->value) {
						if (down[dev][key])
							releases[key]++;
						else
							unmatched[key]++;
						down[dev][key] = false;
					} else if (event->value == 2) {
						repeats[key]++;
					}
				}
			}
		}
	}
	bool pass = complete() && !dropped;
	for (unsigned int key = 0; key < 3; key++) {
		for (unsigned int dev = 0; dev < count; dev++)
			pass &= !down[dev][key];
		pass &= !unmatched[key];
		printf("{\"kind\":\"summary\",\"code\":%u,\"presses\":%u,\"releases\":%u,\"repeats\":%u,\"unmatched\":%u}\n",
		       codes[key], presses[key], releases[key], repeats[key], unmatched[key]);
	}
	printf("{\"kind\":\"result\",\"pass\":%s}\n", pass ? "true" : "false");
	for (unsigned int dev = 0; dev < count; dev++)
		close(fds[dev].fd);
	return pass ? 0 : 1;
}
