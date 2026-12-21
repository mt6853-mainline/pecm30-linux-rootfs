// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Host harness for key setup, key events and firmware reset policy. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>

typedef uint32_t u32;
typedef int irqreturn_t;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define IRQ_HANDLED 1
#define IRQF_ONESHOT 1
#define IRQF_TRIGGER_HIGH 2
#define EV_KEY 1
#define fallthrough __attribute__((fallthrough))
#define dev_dbg(dev, ...) ((void)0)
#define dev_err(dev, ...) ((void)0)
/* DRIVER_REGISTERS */
/* DRIVER_TYPES */
struct input_dev { int code, pressed, syncs, capabilities; };
struct device { void *of_node; void *data; };
struct regmap { u32 data[0x1000]; };
static unsigned int property_reads, writes, requests;
static int lp_mode = -1, lp_timeout = -1;
static int of_property_read_u32(void *node, const char *name, u32 *value)
{
	int property = !strcmp(name, "power-off-time-sec") ? lp_timeout : lp_mode;
	property_reads++;
	if (property < 0)
		return -EINVAL;
	*value = property;
	return 0;
}
static int regmap_read(struct regmap *map, u32 reg, u32 *value)
{
	assert(reg < 0x1000);
	*value = map->data[reg];
	return 0;
}
static int regmap_update_bits(struct regmap *map, u32 reg, u32 mask, u32 value)
{
	assert(reg < 0x1000);
	map->data[reg] = (map->data[reg] & ~mask) | (value & mask);
	writes++;
	return 0;
}
static void input_report_key(struct input_dev *dev, int code, int pressed)
{
	dev->code = code;
	dev->pressed = pressed;
}
static void input_sync(struct input_dev *dev) { dev->syncs++; }
static void input_set_capability(struct input_dev *dev, int type, int code)
{
	assert(type == EV_KEY && (code == 115 || code == 116));
	dev->capabilities++;
}
static int devm_request_threaded_irq(struct device *dev, int irq, void *top,
				    irqreturn_t (*handler)(int, void *),
				    int flags, const char *name, void *info)
{
	assert(irq >= 48 && irq <= 51 && !top && handler && info);
	assert(flags == (IRQF_ONESHOT | IRQF_TRIGGER_HIGH));
	requests++;
	return 0;
}
/* DRIVER_FUNCTIONS */

static int wake_depth[64], wake_calls, wake_fail, disabled[4], disable_count;
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
static int enable_irq_wake(int irq)
{
	assert(irq >= 48 && irq <= 51);
	if (++wake_calls == wake_fail)
		return -EIO;
	assert(!wake_depth[irq]++);
	return 0;
}
static int disable_irq_wake(int irq)
{
	assert(irq >= 48 && irq <= 51);
	assert(wake_depth[irq]-- == 1);
	disabled[disable_count++] = irq;
	return 0;
}

DRIVER_PM_FUNCTIONS

static void test_wake(struct mtk_pmic_keys *keys, struct device *dev)
{
	dev->data = keys;
	for (int mask = 0; mask < 4; mask++) {
		for (int release = 0; release < 2; release++) {
			int expected[4], expected_count = 0;
			for (int index = 0; index < 2; index++) {
				keys->keys[index].wakeup = mask & BIT(index);
				keys->keys[index].irq_r = release ? 50 + index : 0;
				if (keys->keys[index].wakeup) {
					expected[expected_count++] = 48 + index;
					if (release)
						expected[expected_count++] = 50 + index;
				}
			}
			for (int fault = 0; fault <= expected_count; fault++) {
				wake_calls = disable_count = 0;
				wake_fail = fault;
				int result = mtk_pmic_keys_suspend(dev);
				if (fault) {
					assert(result == -EIO && wake_calls == fault);
					assert(disable_count == fault - 1);
					for (int index = 0; index < disable_count; index++)
						assert(disabled[index] == expected[fault - 2 - index]);
				} else {
					assert(!result && wake_calls == expected_count);
					assert(!disable_count);
					assert(!mtk_pmic_keys_resume(dev));
					assert(disable_count == expected_count);
				}
				for (int irq = 48; irq <= 51; irq++)
					assert(!wake_depth[irq]);
			}
		}
	}
}

int main(void)
{
	struct regmap map = {0};
	struct input_dev input = {0};
	struct device dev = {0};
	struct mtk_pmic_keys keys = {.input_dev = &input, .dev = &dev, .regmap = &map};
	/* Reset configuration must not be touched, even if invalid DT is supplied. */
	memset(map.data, 0xa5, sizeof(map.data));
	for (lp_mode = -1; lp_mode < 3; lp_mode++) {
		for (lp_timeout = -1; lp_timeout < 4; lp_timeout++) {
			mtk_pmic_keys_lp_reset_setup(&keys, &mt6359p_regs);
			assert(!writes && !property_reads);
			for (unsigned int reg = 0; reg < 0x1000; reg++)
				assert(map.data[reg] == 0xa5a5a5a5);
		}
	}
	assert(mt6359p_regs.key_release_irq);
	map.data[MT6359_PSC_TOP_INT_CON0] = 0x30;
	for (int index = 0; index < 2; index++) {
		struct mtk_pmic_keys_info *info = &keys.keys[index];
		info->regs = &mt6359p_regs.keys_regs[index];
		info->irq = 48 + index;
		info->irq_r = 50 + index;
		info->keycode = index ? 115 : 116;
		assert(!mtk_pmic_key_setup(&keys, info));
		assert(info->regs->deb_reg == MT6359_TOPSTATUS);
		for (u32 status = 0; status < 16; status++) {
			map.data[MT6359_TOPSTATUS] = status;
			for (int release = 0; release < 2; release++) {
				int irq = release ? info->irq_r : info->irq;
				assert(mtk_pmic_keys_irq_handler_thread(irq, info) == IRQ_HANDLED);
				assert(input.code == (index ? 115 : 116));
				assert(input.pressed == !(status & (index ? 8 : 2)));
			}
		}
	}
	assert(map.data[MT6359_PSC_TOP_INT_CON0] == 0x3f);
	assert(requests == 4 && input.capabilities == 2 && input.syncs == 64);
	/* The older compatible retains its existing long-press behavior. */
	lp_mode = -1;
	lp_timeout = -1;
	map.data[MT6359_TOP_RST_MISC] = 0xffff;
	writes = 0;
	mtk_pmic_keys_lp_reset_setup(&keys, &mt6359_regs);
	assert(writes == 1 && property_reads == 2);
	assert(map.data[MT6359_TOP_RST_MISC] == (0xffff & ~(0x300 | 0x60)));
	test_wake(&keys, &dev);
	puts("PASS: PMIC key events/reset policy; wake enable failures abort suspend and unwind only successfully armed IRQs");
	return 0;
}
