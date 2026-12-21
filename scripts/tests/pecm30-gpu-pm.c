// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <errno.h>

#define BIT(n) (1U << (n))

struct clk { int id, prepared, enabled; };
struct panfrost_compatible { unsigned int pm_features; };
struct panfrost_device;
struct device { struct panfrost_device *pfdev; };
struct panfrost_device {
	struct { struct device *dev; } base;
	struct panfrost_compatible *comp;
	struct clk *clock, *bus_clock, *bus_ace_clock;
	void *rstc;
};

static struct clk clocks[3];
static bool powered, busy, reset_asserted;
static int fail_clock = -1, fail_reset;
static unsigned int shutdown_stage, reset_count, resume_count;

static struct panfrost_device *dev_get_drvdata(struct device *dev)
{
	return dev->pfdev;
}

static int reset_control_deassert(void *reset)
{
	(void)reset;
	if (fail_reset)
		return -EIO;
	reset_asserted = false;
	return 0;
}

static void reset_control_assert(void *reset)
{
	(void)reset;
	assert(!powered);
	reset_asserted = true;
}

static int clk_enable(struct clk *clk)
{
	if (!clk)
		return 0;
	assert(clk->prepared == 1 && clk->enabled == 0);
	if (clk->id == fail_clock)
		return -EIO;
	clk->enabled++;
	return 0;
}

static int clk_prepare_enable(struct clk *clk)
{
	if (!clk)
		return 0;
	assert(clk->prepared == 0 && clk->enabled == 0);
	if (clk->id == fail_clock)
		return -EIO;
	clk->prepared++;
	clk->enabled++;
	return 0;
}

static void clk_disable(struct clk *clk)
{
	if (!clk)
		return;
	assert(!powered && shutdown_stage == 5);
	assert(clk->prepared == 1 && clk->enabled == 1);
	clk->enabled--;
}

static void clk_disable_unprepare(struct clk *clk)
{
	if (!clk)
		return;
	clk_disable(clk);
	clk->prepared--;
}

static void panfrost_device_reset(struct panfrost_device *pfdev, bool irq)
{
	assert(irq);
	assert(pfdev->clock->enabled && pfdev->clock->prepared);
	if (pfdev->bus_clock)
		assert(pfdev->bus_clock->enabled && pfdev->bus_clock->prepared);
	if (pfdev->bus_ace_clock)
		assert(pfdev->bus_ace_clock->enabled && pfdev->bus_ace_clock->prepared);
	powered = true;
	reset_count++;
}

static void panfrost_devfreq_resume(struct panfrost_device *pfdev)
{
	(void)pfdev;
	assert(powered);
	resume_count++;
}

static bool panfrost_jm_is_idle(struct panfrost_device *pfdev)
{
	(void)pfdev;
	return !busy;
}

#define STAGE_FUNCTION(name, step) \
static void name(struct panfrost_device *pfdev) \
{ \
	(void)pfdev; \
	assert(shutdown_stage == (step) - 1); \
	shutdown_stage++; \
}

STAGE_FUNCTION(panfrost_devfreq_suspend, 1)
STAGE_FUNCTION(panfrost_jm_suspend_irq, 2)
STAGE_FUNCTION(panfrost_mmu_suspend_irq, 3)
STAGE_FUNCTION(panfrost_gpu_suspend_irq, 4)

static void panfrost_gpu_power_off(struct panfrost_device *pfdev)
{
	(void)pfdev;
	assert(shutdown_stage == 4);
	shutdown_stage++;
	powered = false;
}

#include "pm-body.inc"

static void check_refs(int prepared, int enabled, bool optional)
{
	for (unsigned int i = 0; i < (optional ? 1U : 3U); i++) {
		assert(clocks[i].prepared == prepared);
		assert(clocks[i].enabled == enabled);
	}
}

static void setup(struct panfrost_device *pfdev, unsigned int features, bool optional)
{
	for (unsigned int i = 0; i < 3; i++)
		clocks[i] = (struct clk){ .id = i, .prepared = 1, .enabled = 1 };
	pfdev->comp->pm_features = features;
	pfdev->clock = &clocks[0];
	pfdev->bus_clock = optional ? NULL : &clocks[1];
	pfdev->bus_ace_clock = optional ? NULL : &clocks[2];
	powered = true;
	busy = false;
	reset_asserted = false;
	fail_clock = -1;
	fail_reset = 0;
	shutdown_stage = 0;
	reset_count = 0;
	resume_count = 0;
}

int main(void)
{
	struct panfrost_compatible comp;
	struct panfrost_device pfdev = { .comp = &comp };
	struct device dev = { .pfdev = &pfdev };
	const unsigned int features[] = {
		0, BIT(GPU_PM_RT), BIT(GPU_PM_RT) | BIT(GPU_PM_CLK_UNPREPARE),
	};

	pfdev.base.dev = &dev;
	for (unsigned int v = 0; v < 3; v++) {
		int prepared = v == 2 ? 0 : 1;

		for (unsigned int optional = 0; optional < 2; optional++) {
			setup(&pfdev, features[v], optional);
			busy = true;
			assert(panfrost_device_runtime_suspend(&dev) == -EBUSY);
			check_refs(1, 1, optional);
			assert(powered && shutdown_stage == 0);
			busy = false;
			assert(!panfrost_device_runtime_suspend(&dev));
			check_refs(prepared, v ? 0 : 1, optional);
			assert(reset_asserted == (v != 0));
			assert(!panfrost_device_runtime_resume(&dev));
			check_refs(1, 1, optional);
			assert(powered && reset_count == 1 && resume_count == 1);
		}
		if (!v)
			continue;
		for (int failure = -1; failure < 3; failure++) {
			setup(&pfdev, features[v], false);
			assert(!panfrost_device_runtime_suspend(&dev));
			fail_reset = failure < 0;
			fail_clock = failure;
			assert(panfrost_device_runtime_resume(&dev) == -EIO);
			check_refs(prepared, 0, false);
			assert(!powered && reset_asserted);
			assert(reset_count == 0 && resume_count == 0);
		}
	}
	puts("PASS: actual Panfrost PM callbacks, legacy paths, optional clocks and busy rejection");
	puts("PASS: clock prepare/enable balance, shutdown order, reset and all clock-error rollbacks");
	return 0;
}
