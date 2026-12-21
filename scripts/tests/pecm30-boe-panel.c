// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Host harness: compile the actual panel functions with observable bus/rail I/O. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
#define DRM_MODE_TYPE_DRIVER 1
#define DRM_MODE_TYPE_PREFERRED 2
#define dev_err(dev, ...) ((void)(dev))
#define dev_warn(dev, ...) ((void)(dev))
#define dev_info(dev, ...) ((void)(dev))

struct device { int unused; };
struct drm_panel { int unused; };
struct gpio_desc { int value; };
struct mutex { bool held; };
struct regulator { int id, enabled; };
struct regulator_bulk_data { const char *supply; struct regulator *consumer; };
struct mipi_dsi_device { struct device dev; };
struct mipi_dsi_multi_context { struct mipi_dsi_device *dsi; int accum_err; };
struct backlight_device { void *data; unsigned int brightness; };
struct drm_display_mode {
	int clock, hdisplay, hsync_start, hsync_end, htotal;
	int vdisplay, vsync_start, vsync_end, vtotal, width_mm, height_mm, type;
};

struct event { char type; unsigned int size, delay; u8 data[64]; };
static struct event events[256];
static unsigned int event_count, write_count;
static int fail_write = -1, fail_enable = -1;
static int power_read_error;
static u8 power_read_value = 0x9c;
static struct regulator rails[3];
static int rail_events[16], rail_event_count;
static int reset_events[16], reset_event_count;
static unsigned int reset_delays[16];
static bool after_reset;

static void mutex_lock(struct mutex *lock) { assert(!lock->held); lock->held = true; }
static void mutex_unlock(struct mutex *lock) { assert(lock->held); lock->held = false; }
static int regulator_enable(struct regulator *reg)
{
	rail_events[rail_event_count++] = reg->id + 1;
	if (reg->id == fail_enable)
		return -EIO;
	assert(!reg->enabled);
	reg->enabled++;
	return 0;
}
static int regulator_disable(struct regulator *reg)
{
	rail_events[rail_event_count++] = -(reg->id + 1);
	assert(reg->enabled == 1);
	reg->enabled--;
	return 0;
}
static void gpiod_set_value_cansleep(struct gpio_desc *gpio, int value)
{
	gpio->value = value;
	reset_events[reset_event_count++] = value;
	after_reset = true;
}
static void usleep_range(unsigned int low, unsigned int high)
{
	assert(high >= low);
	if (after_reset) {
		reset_delays[reset_event_count - 1] = low;
		after_reset = false;
	}
}
static void emit_write(struct mipi_dsi_multi_context *ctx, char type,
		       const u8 *data, unsigned int size)
{
	if (ctx->accum_err)
		return;
	if ((int)write_count++ == fail_write) {
		ctx->accum_err = -EIO;
		return;
	}
	assert(size <= sizeof(events[0].data));
	events[event_count].type = type;
	events[event_count].size = size;
	memcpy(events[event_count++].data, data, size);
}
#define write_seq(ctx, type, ...) do { \
	const u8 data[] = { __VA_ARGS__ }; \
	emit_write(ctx, type, data, sizeof(data)); \
} while (0)
#define mipi_dsi_dcs_write_seq_multi(ctx, ...) write_seq(ctx, 'd', __VA_ARGS__)
#define mipi_dsi_generic_write_seq_multi(ctx, ...) write_seq(ctx, 'g', __VA_ARGS__)
#define mipi_dsi_dcs_set_display_off_multi(ctx) write_seq(ctx, 'd', 0x28)
#define mipi_dsi_dcs_enter_sleep_mode_multi(ctx) write_seq(ctx, 'd', 0x10)
static void mipi_dsi_msleep(struct mipi_dsi_multi_context *ctx, unsigned int delay)
{
	if (!ctx->accum_err) {
		events[event_count].type = 't';
		events[event_count++].delay = delay;
	}
}
static void *bl_get_data(struct backlight_device *bl) { return bl->data; }
static unsigned int backlight_get_brightness(struct backlight_device *bl) { return bl->brightness; }
static int mipi_dsi_dcs_set_display_brightness_large(struct mipi_dsi_device *dsi, u16 level)
{
	struct mipi_dsi_multi_context ctx = { .dsi = dsi };
	u8 data[] = { 0x51, level >> 8, level & 0xff };
	emit_write(&ctx, 'd', data, sizeof(data));
	return ctx.accum_err;
}

static int mipi_dsi_dcs_get_power_mode(struct mipi_dsi_device *dsi, u8 *mode)
{
	(void)dsi;
	*mode = power_read_value;
	return power_read_error;
}

#include "panel-body.inc"

static void clear_io(void)
{
	event_count = 0;
	write_count = 0;
	rail_event_count = 0;
	reset_event_count = 0;
	after_reset = false;
	memset(reset_delays, 0, sizeof(reset_delays));
	fail_write = -1;
	fail_enable = -1;
	power_read_error = 0;
	power_read_value = 0x9c;
}
static void setup(struct boe_nt36672c *ctx, struct gpio_desc *gpio,
		  struct mipi_dsi_device *dsi)
{
	clear_io();
	memset(ctx, 0, sizeof(*ctx));
	ctx->reset_gpio = gpio;
	gpio->value = 1;
	ctx->dsi = dsi;
	for (int i = 0; i < 3; i++) {
		rails[i] = (struct regulator) { .id = i };
		ctx->supplies[i].consumer = &rails[i];
	}
}
static void print_events(const char *name)
{
	printf("\"%s\":[", name);
	for (unsigned int i = 0; i < event_count; i++) {
		if (i)
			printf(",");
		if (events[i].type == 't') {
			printf("{\"delay_ms\":%u}", events[i].delay);
		} else {
			printf("{\"type\":\"%s\",\"data\":\"", events[i].type == 'd' ? "dcs" : "generic");
			for (unsigned int j = 0; j < events[i].size; j++)
				printf("%02x", events[i].data[j]);
			printf("\"}");
		}
	}
	printf("]");
}

int main(void)
{
	struct boe_nt36672c ctx;
	struct gpio_desc gpio;
	struct mipi_dsi_device dsi = { 0 };
	struct backlight_device bl = { .data = &ctx };
	const int enabled[] = { 1, 2, 3 };
	const int disabled[] = { -3, -2, -1 };
	const int resets[] = { 1, 0, 1, 0 };
	const unsigned int reset_min_us[] = { 15000, 10000, 10000, 10000 };

	setup(&ctx, &gpio, &dsi);
	assert(!boe_nt36672c_backlight_update(&bl));
	assert(event_count == 0);
	assert(!boe_nt36672c_prepare(&ctx.panel));
	assert(ctx.prepared && gpio.value == 0 && !ctx.lock.held);
	assert(rail_event_count == 3 && !memcmp(rail_events, enabled, sizeof(enabled)));
	assert(reset_event_count == 4 && !memcmp(reset_events, resets, sizeof(resets)));
	assert(!memcmp(reset_delays, reset_min_us, sizeof(reset_min_us)));
	printf("{");
	print_events("init");
	unsigned int init_writes = write_count;
	clear_io();
	assert(!boe_nt36672c_unprepare(&ctx.panel));
	assert(!ctx.prepared && gpio.value == 1 && !ctx.lock.held);
	assert(rail_event_count == 3 && !memcmp(rail_events, disabled, sizeof(disabled)));
	printf(",");
	print_events("suspend");

	/* Every failed DSI init write must power down all rails and block brightness. */
	for (unsigned int failure = 0; failure < init_writes; failure++) {
		setup(&ctx, &gpio, &dsi);
		fail_write = failure;
		assert(boe_nt36672c_prepare(&ctx.panel) == -EIO);
		assert(!ctx.prepared && gpio.value == 1 && !ctx.lock.held);
		assert(write_count == failure + 1);
		for (int i = 0; i < 3; i++)
			assert(!rails[i].enabled);
		clear_io();
		assert(!boe_nt36672c_backlight_update(&bl));
		assert(!event_count);
	}
	/* A failed status read or missing display/sleep bits cannot mark it prepared. */
	for (int failure = 0; failure < 5; failure++) {
		const u8 modes[] = { 0x9c, 0, 0x80, 0x98, 0x1c };

		setup(&ctx, &gpio, &dsi);
		power_read_value = modes[failure];
		power_read_error = failure ? 0 : -ETIMEDOUT;
		assert(boe_nt36672c_prepare(&ctx.panel) == (failure ? -EIO : -ETIMEDOUT));
		assert(!ctx.prepared && gpio.value == 1 && !ctx.lock.held);
		for (int i = 0; i < 3; i++)
			assert(!rails[i].enabled);
		clear_io();
		assert(!boe_nt36672c_backlight_update(&bl));
		assert(!event_count);
	}
	/* Failing supply enables unwind only rails which actually enabled. */
	for (int failure = 0; failure < 3; failure++) {
		setup(&ctx, &gpio, &dsi);
		fail_enable = failure;
		assert(boe_nt36672c_prepare(&ctx.panel) == -EIO);
		assert(!ctx.prepared && gpio.value == 1 && !write_count && !reset_event_count);
		assert(rail_event_count == failure * 2 + 1);
		for (int i = 0; i < 3; i++)
			assert(!rails[i].enabled);
		for (int i = 0; i < failure; i++)
			assert(rail_events[failure + 1 + i] == -(failure - i));
	}

	setup(&ctx, &gpio, &dsi);
	assert(!boe_nt36672c_prepare(&ctx.panel));
	const unsigned int levels[] = { 0, 512, 4095 };
	printf(",\"brightness\":[");
	for (unsigned int i = 0; i < ARRAY_SIZE(levels); i++) {
		clear_io();
		bl.brightness = levels[i];
		assert(!boe_nt36672c_backlight_update(&bl));
		if (i)
			printf(",");
		printf("{");
		print_events("writes");
		printf("}");
	}
	printf("]");
	for (int failure = 0; failure < 3; failure++) {
		clear_io();
		fail_write = failure;
		assert(boe_nt36672c_backlight_update(&bl) == -EIO);
		assert(write_count == (unsigned int)failure + 1 && !ctx.lock.held);
	}

	/* Sleep command failures must still disable the supplies. */
	for (int failure = 0; failure < 3; failure++) {
		clear_io();
		fail_write = failure;
		assert(!boe_nt36672c_unprepare(&ctx.panel));
		assert(!ctx.prepared && gpio.value == 1);
		for (int i = 0; i < 3; i++)
			assert(!rails[i].enabled);
		clear_io();
		assert(!boe_nt36672c_prepare(&ctx.panel));
	}
	clear_io();
	assert(!boe_nt36672c_unprepare(&ctx.panel));
	print_dsc_and_mode();
	printf(",\"init_failures_tested\":%u,\"power_failures_tested\":3}", init_writes);
	return 0;
}
