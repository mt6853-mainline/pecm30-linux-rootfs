// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/* Exercise RTC alarm interrupts without setting the hardware clock. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/rtc.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;

static void stop(int signal_number)
{
	(void)signal_number;
	stopped = 1;
}

static time_t rtc_seconds(const struct rtc_time *rtc)
{
	struct tm tm = {
		.tm_sec = rtc->tm_sec, .tm_min = rtc->tm_min,
		.tm_hour = rtc->tm_hour, .tm_mday = rtc->tm_mday,
		.tm_mon = rtc->tm_mon, .tm_year = rtc->tm_year,
	};

	return timegm(&tm);
}

static struct rtc_time rtc_from_seconds(time_t seconds)
{
	struct tm tm;

	gmtime_r(&seconds, &tm);
	return (struct rtc_time) {
		.tm_sec = tm.tm_sec, .tm_min = tm.tm_min,
		.tm_hour = tm.tm_hour, .tm_mday = tm.tm_mday,
		.tm_mon = tm.tm_mon, .tm_year = tm.tm_year,
		.tm_wday = tm.tm_wday, .tm_yday = tm.tm_yday,
		.tm_isdst = 0,
	};
}

static void print_time(const char *label, const struct rtc_time *rtc)
{
	printf("%s%04d-%02d-%02dT%02d:%02d:%02d UTC\n", label,
	       rtc->tm_year + 1900, rtc->tm_mon + 1, rtc->tm_mday,
	       rtc->tm_hour, rtc->tm_min, rtc->tm_sec);
}

int main(int argc, char **argv)
{
	struct rtc_wkalrm original, alarm = {0}, readback;
	struct rtc_time now;
	struct timespec start, end;
	unsigned long event;
	int fd = -1, ret = 1, seconds = 5, iterations = 3;
	bool armed = false;
	const char *stage = "open RTC";

	setvbuf(stdout, NULL, _IONBF, 0);
	if (argc > 3 || (argc == 2 && !strcmp(argv[1], "--help"))) {
		printf("Usage: %s [delay-seconds:3..30] [iterations:1..5]\n", argv[0]);
		return argc > 3 ? 2 : 0;
	}
	if (argc > 1)
		seconds = atoi(argv[1]);
	if (argc > 2)
		iterations = atoi(argv[2]);
	if (seconds < 3 || seconds > 30 || iterations < 1 || iterations > 5)
		return 2;
	signal(SIGTERM, stop);
	signal(SIGINT, stop);
	fd = open("/dev/rtc0", O_RDWR | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0)
		goto cleanup;
	stage = "read existing alarm";
	if (ioctl(fd, RTC_WKALM_RD, &original))
		goto cleanup;
	if (original.enabled) {
		fprintf(stderr, "existing RTC alarm is active; leaving it unchanged\n");
		goto cleanup;
	}
	/* Discard an event left by a previous completed alarm. */
	while (read(fd, &event, sizeof(event)) == sizeof(event))
		printf("discarded old RTC event: 0x%lx\n", event);
	for (int iteration = 0; iteration < iterations && !stopped; iteration++) {
		stage = "read RTC time";
		if (ioctl(fd, RTC_RD_TIME, &now))
			goto cleanup;
		print_time("RTC now: ", &now);
		alarm.time = rtc_from_seconds(rtc_seconds(&now) + seconds);
		alarm.enabled = 1;
		print_time("alarm:   ", &alarm.time);
		stage = "set RTC alarm";
		clock_gettime(CLOCK_MONOTONIC, &start);
		if (ioctl(fd, RTC_WKALM_SET, &alarm))
			goto cleanup;
		armed = true;
		stage = "verify alarm readback";
		if (ioctl(fd, RTC_WKALM_RD, &readback) || !readback.enabled ||
		    rtc_seconds(&readback.time) != rtc_seconds(&alarm.time))
			goto cleanup;
		struct pollfd pollfd = {.fd = fd, .events = POLLIN};

		stage = "wait for RTC alarm interrupt";
		if (poll(&pollfd, 1, (seconds + 5) * 1000) != 1 ||
		    !(pollfd.revents & POLLIN))
			goto cleanup;
		if (read(fd, &event, sizeof(event)) != sizeof(event))
			goto cleanup;
		clock_gettime(CLOCK_MONOTONIC, &end);
		double elapsed = end.tv_sec - start.tv_sec +
			(end.tv_nsec - start.tv_nsec) / 1000000000.0;

		printf("alarm %d: event=0x%lx elapsed=%.3f seconds\n",
		       iteration, event, elapsed);
		if ((event & (RTC_IRQF | RTC_AF)) != (RTC_IRQF | RTC_AF) ||
		    elapsed < seconds - 2 || elapsed > seconds + 5)
			goto cleanup;
	}
	if (!stopped)
		ret = 0;
cleanup:
	if (ret)
		fprintf(stderr, "RTC test failed at %s: errno=%d (%s)\n",
			stage, errno, strerror(errno));
	if (armed) {
		alarm.enabled = 0;
		if (ioctl(fd, RTC_WKALM_SET, &alarm)) {
			perror("disable test alarm");
			ret = 1;
		} else {
			puts("test alarm disabled; hardware clock was not changed");
		}
	}
	if (fd >= 0)
		close(fd);
	if (!ret)
		printf("PASS: %d RTC alarm interrupts\n", iterations);
	return ret;
}
