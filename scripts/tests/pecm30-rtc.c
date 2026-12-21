// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Host harness for the actual RTC callbacks, including regmap failures. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <time.h>

typedef uint16_t u16;
typedef uint32_t u32;
struct mutex { bool held; };
struct regmap { u16 data[256]; };
struct device { void *data; };
struct rtc_device {
	struct { struct device *parent; } dev;
	int64_t range_min, range_max, start_secs;
	bool set_start_time;
};
struct rtc_time {
	int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday;
};
struct rtc_wkalrm { bool enabled, pending; struct rtc_time time; };
#define BIT(n) (1U << (n))
#define dev_err(dev, ...) ((void)0)
#define RTC_TIMESTAMP_BEGIN_1900 (-2208988800LL)
/* DRIVER_HEADER */

static int operations, fail_at, rollover;
static unsigned int bulk_reads;
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
static void mutex_lock(struct mutex *m) { assert(!m->held); m->held = true; }
static void mutex_unlock(struct mutex *m) { assert(m->held); m->held = false; }
static bool io_failed(void) { return ++operations == fail_at; }
static int regmap_read(struct regmap *map, unsigned int address, void *value)
{
	assert(!(address & 1) && address / 2 < 256);
	if (io_failed())
		return -EIO;
	*(u32 *)value = map->data[address / 2];
	return 0;
}
static int regmap_write(struct regmap *map, unsigned int address, u32 value)
{
	assert(!(address & 1) && address / 2 < 256);
	if (io_failed())
		return -EIO;
	map->data[address / 2] = value;
	return 0;
}
static int regmap_bulk_read(struct regmap *map, unsigned int address,
			   void *data, unsigned int count)
{
	assert(!(address & 1) && address / 2 + count <= 256);
	if (io_failed())
		return -EIO;
	bulk_reads++;
	memcpy(data, map->data + address / 2, count * sizeof(u16));
	if (rollover && address == 0x40 + RTC_TC_SEC) {
		/* 2026-12-31 23:59:59 -> 2027-01-01 00:00:00 */
		u16 next[] = {0, 0, 0, 1, 6, 1, 59};
		memcpy(map->data + address / 2, next, sizeof(next));
		rollover = 0;
	}
	return 0;
}
static int regmap_bulk_write(struct regmap *map, unsigned int address,
			    const void *data, unsigned int count)
{
	assert(!(address & 1) && address / 2 + count <= 256);
	if (io_failed())
		return -EIO;
	memcpy(map->data + address / 2, data, count * sizeof(u16));
	return 0;
}
static int regmap_update_bits(struct regmap *map, unsigned int address,
			      u32 mask, u32 value)
{
	if (io_failed())
		return -EIO;
	map->data[address / 2] = (map->data[address / 2] & ~mask) | (value & mask);
	return 0;
}
#define regmap_read_poll_timeout(map, address, value, cond, delay, timeout) \
	({ int result = regmap_read(map, address, &(value)); \
	   result ? result : ((cond) ? 0 : -ETIMEDOUT); })
/* DRIVER_FUNCTIONS */

static int64_t mktime64(unsigned int year, unsigned int mon, unsigned int day,
			unsigned int hour, unsigned int min, unsigned int sec)
{
	struct tm tm = { .tm_year = year - 1900, .tm_mon = mon - 1,
		.tm_mday = day, .tm_hour = hour, .tm_min = min, .tm_sec = sec };
	return timegm(&tm);
}
static void setup_range(struct mt6397_rtc *rtc)
{
/* DRIVER_RANGE_SETUP */
}
static void same_time(const struct rtc_time *a, const struct rtc_time *b)
{
	assert(a->tm_sec == b->tm_sec && a->tm_min == b->tm_min);
	assert(a->tm_hour == b->tm_hour && a->tm_mday == b->tm_mday);
	assert(a->tm_mon == b->tm_mon && a->tm_year == b->tm_year);
}
static void roundtrip(struct device *dev, struct rtc_time expected)
{
	struct mt6397_rtc *rtc = dev->data;
	struct rtc_time input = expected, read = {0};
	struct rtc_wkalrm alarm = {.enabled = true, .time = expected}, got = {0};
	u16 *regs = rtc->regmap->data;
	assert(!mtk_rtc_set_time(dev, &input));
	assert(!memcmp(&input, &expected, sizeof(input)));
	assert(regs[(rtc->addr_base + RTC_TC_SEC) / 2 + RTC_OFFSET_YEAR] ==
	       expected.tm_year - rtc->data->year_offset);
	assert(!mtk_rtc_read_time(dev, &read));
	same_time(&read, &expected);
	assert(read.tm_wday == expected.tm_wday);
	for (int i = 0; i < RTC_OFFSET_COUNT; i++)
		regs[(rtc->addr_base + RTC_AL_SEC) / 2 + i] = 0x8000;
	assert(!mtk_rtc_set_alarm(dev, &alarm));
	assert(!memcmp(&alarm.time, &expected, sizeof(expected)));
	assert(regs[(rtc->addr_base + RTC_AL_SEC) / 2 + RTC_OFFSET_YEAR] ==
	       (0x8000 | (expected.tm_year - rtc->data->year_offset)));
	assert(!mtk_rtc_read_alarm(dev, &got));
	same_time(&got.time, &expected);
	assert(got.enabled && !got.pending);
	assert(regs[(rtc->addr_base + RTC_AL_MASK) / 2] == RTC_AL_MASK_DOW);
	alarm.enabled = false;
	assert(!mtk_rtc_set_alarm(dev, &alarm));
	assert(!mtk_rtc_read_alarm(dev, &got));
	assert(!got.enabled);
	assert(!rtc->lock.held);
}
static void faults(struct device *dev)
{
	struct mt6397_rtc *rtc = dev->data;
	struct rtc_time input = {.tm_year = 126, .tm_mon = 10, .tm_mday = 3};
	struct rtc_wkalrm alarm = {.enabled = true, .time = input};
	for (int callback = 0; callback < 4; callback++) {
		int total = 0;
		for (int failure = 0; failure <= total; failure++) {
			struct rtc_time time = input;
			struct rtc_wkalrm a = alarm;
			int ret;
			operations = 0;
			fail_at = failure;
			switch (callback) {
			case 0: ret = mtk_rtc_read_time(dev, &time); break;
			case 1: ret = mtk_rtc_set_time(dev, &time); break;
			case 2: ret = mtk_rtc_read_alarm(dev, &a); break;
			default: ret = mtk_rtc_set_alarm(dev, &a); break;
			}
			assert(ret == (failure ? -EIO : 0));
			if (!failure)
				total = operations;
			assert(!rtc->lock.held);
		}
	}
	fail_at = 0;
}
int main(void)
{
	struct regmap map = {0};
	struct rtc_device rdev = {0};
	struct mt6397_rtc rtc = {.regmap = &map, .addr_base = 0x40,
		.rtc_dev = &rdev, .data = &mt6359_rtc_data};
	struct device dev = {.data = &rtc};
	setup_range(&rtc);
	assert(rdev.range_min == mktime64(1968, 1, 1, 0, 0, 0));
	assert(rdev.range_max == mktime64(2095, 12, 31, 23, 59, 59));
	assert(!rdev.set_start_time);
	/* Cover every raw year, including all leap days and both boundaries. */
	for (int raw = 0; raw < 128; raw++) {
		struct rtc_time time = {.tm_year = raw + 68, .tm_mon = 1,
			.tm_mday = (raw % 4 == 0) ? 29 : 28,
			.tm_hour = 23, .tm_min = 59, .tm_sec = 59, .tm_wday = 4};
		roundtrip(&dev, time);
	}
	roundtrip(&dev, (struct rtc_time){.tm_year=126, .tm_mon=10,
		.tm_mday=3, .tm_hour=23, .tm_min=47, .tm_sec=19, .tm_wday=2});
	roundtrip(&dev, (struct rtc_time){.tm_year=68, .tm_mon=0, .tm_mday=1});
	roundtrip(&dev, (struct rtc_time){.tm_year=195, .tm_mon=11, .tm_mday=31,
		.tm_hour=23, .tm_min=59, .tm_sec=59});
	struct rtc_time last = {.tm_year=126, .tm_mon=11, .tm_mday=31,
		.tm_hour=23, .tm_min=59, .tm_sec=59};
	assert(!mtk_rtc_set_time(&dev, &last));
	rollover = 1;
	bulk_reads = 0;
	assert(!mtk_rtc_read_time(&dev, &last));
	assert(bulk_reads == 2 && last.tm_year == 127 && last.tm_mon == 0);
	assert(last.tm_mday == 1 && last.tm_sec == 0);
	faults(&dev);
	/* Older compatibles retain their existing raw year and range semantics. */
	const struct mtk_rtc_data *legacy[] = {&mt6358_rtc_data, &mt6397_rtc_data};
	for (unsigned int i = 0; i < 2; i++) {
		rtc.data = legacy[i];
		memset(&rdev, 0, sizeof(rdev));
		setup_range(&rtc);
		assert(rdev.range_min == RTC_TIMESTAMP_BEGIN_1900);
		assert(rdev.range_max == mktime64(2027, 12, 31, 23, 59, 59));
		assert(rdev.start_secs == mktime64(1968, 1, 2, 0, 0, 0));
		assert(rdev.set_start_time);
		roundtrip(&dev, (struct rtc_time){.tm_year=58, .tm_mon=10, .tm_mday=3});
	}
	puts("PASS: RTC time/alarm callbacks, 128 years, leap days, 2026 regression, rollover, legacy ranges, all regmap error paths");
	return 0;
}
