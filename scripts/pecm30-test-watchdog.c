// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/* RAM-test failsafe: leave the watchdog armed when the deadline expires. */
#include <errno.h>
#include <fcntl.h>
#include <linux/watchdog.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	struct timespec start, now, delay = { .tv_sec = 1 };
	long seconds;
	char *end;
	int fd, timeout = 15;

	if (argc != 2)
		return 2;
	errno = 0;
	seconds = strtol(argv[1], &end, 10);
	if (errno || *end || seconds < 30 || seconds > 1800)
		return 2;
	fd = open("/dev/watchdog0", O_WRONLY | O_CLOEXEC);
	if (fd < 0) {
		perror("test watchdog open");
		return 1;
	}
	if (ioctl(fd, WDIOC_SETTIMEOUT, &timeout) || timeout <= 0) {
		perror("test watchdog timeout");
		/* Closing without the magic character keeps the watchdog running. */
		return 1;
	}
	if (clock_gettime(CLOCK_MONOTONIC, &start))
		return 1;
	printf("[pecm30-watchdog] armed: hardware timeout %d s, return deadline %ld s\n",
	       timeout, seconds);
	fflush(stdout);
	for (;;) {
		if (clock_gettime(CLOCK_MONOTONIC, &now))
			return 1;
		if (now.tv_sec - start.tv_sec >= seconds)
			break;
		if (ioctl(fd, WDIOC_KEEPALIVE, 0))
			return 1;
		nanosleep(&delay, NULL);
	}
	puts("[pecm30-watchdog] deadline reached; allowing hardware reset");
	fflush(stdout);
	/* Stay open: closing may let watchdog core resume automatic keepalives. */
	for (;;)
		pause();
}
