// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Execute the actual MT6853 tables and MediaTek helpers with simulated MMIO. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define U16_MAX UINT16_MAX
#define ENOTSUPP 524
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
/* DEFINITIONS */
struct mtk_pinctrl {
	void *base[9];
	u8 nbase;
	const struct mtk_pin_soc *soc;
	void *dev;
	int lock;
	bool rsel_si_unit;
};
/* PIN_TABLE */
static unsigned int writes;
static u32 mmio[9][1024], expected_mmio[9][1024];
static const unsigned int debounce_time_mt6878[] = {1};
static u32 readl_relaxed(void *address) { return *(u32 *)address; }
static void writel_relaxed(u32 value, void *address)
{
	*(u32 *)address = value;
	writes++;
}
static unsigned int get_count_order(unsigned int value)
{
	return value < 2 ? 0 : 32 - __builtin_clz(value - 1);
}
/* FUNCTIONS */
/* SOC_DATA */
struct reference_field {
	bool present;
	unsigned int base, offset, bit, width;
};
/* REFERENCE */

static void seed(void)
{
	memset(mmio, 0xa5, sizeof(mmio));
	memcpy(expected_mmio, mmio, sizeof(mmio));
	writes = 0;
}

static void expect_field(int field, unsigned int pin, u32 value)
{
	const struct reference_field *ref = &reference[field][pin];
	u32 mask = ((1U << ref->width) - 1) << ref->bit;
	u32 *reg = &expected_mmio[ref->base][ref->offset / 4];
	assert(ref->present);
	*reg = (*reg & ~mask) | (value << ref->bit);
}

static void test_fields(struct mtk_pinctrl *hw)
{
	unsigned int checks = 0;
	for (int field = 0; field < PINCTRL_PIN_REG_MAX; field++) {
		for (unsigned int pin = 0; pin < ARRAY_SIZE(mtk_pins_mt6853); pin++) {
			const struct mtk_pin_desc *desc = &mtk_pins_mt6853[pin];
			const struct reference_field *ref = &reference[field][pin];
			int result;
			seed();
			if (!ref->present) {
				assert(mtk_hw_set_value(hw, desc, field, 0) == -ENOTSUPP);
				assert(mtk_hw_get_value(hw, desc, field, &result) == -ENOTSUPP);
				assert(!writes);
				continue;
			}
			for (u32 value = 0; value < (1U << ref->width); value++) {
				seed();
				assert(!mtk_hw_set_value(hw, desc, field, value));
				expect_field(field, pin, value);
				assert(!memcmp(mmio, expected_mmio, sizeof(mmio)));
				assert(writes == 1);
				assert(!mtk_hw_get_value(hw, desc, field, &result));
				assert(result == (int)value);
				checks++;
			}
			seed();
			assert(mtk_hw_set_value(hw, desc, field, -1) == -EINVAL);
			assert(mtk_hw_set_value(hw, desc, field, 1U << ref->width) == -EINVAL);
			assert(!writes && !memcmp(mmio, expected_mmio, sizeof(mmio)));
		}
	}
	assert(mtk_hw_set_value(hw, &mtk_pins_mt6853[0], -1, 0) == -EINVAL);
	assert(mtk_hw_set_value(hw, &mtk_pins_mt6853[0], PINCTRL_PIN_REG_MAX, 0) == -EINVAL);
	printf("PASS: %u field/value cases, vendor addresses, neighbour bits, missing and virtual pads\n", checks);
}

static void test_bias(struct mtk_pinctrl *hw)
{
	for (unsigned int pin = 0; pin < ARRAY_SIZE(mtk_pins_mt6853); pin++) {
		const struct mtk_pin_desc *desc = &mtk_pins_mt6853[pin];
		bool special = reference[PINCTRL_PIN_REG_PUPD][pin].present;
		u32 up, enable;
		if (pin >= 203) {
			seed();
			assert(hw->soc->bias_set_combo(hw, desc, 1, 1) == -ENOTSUPP);
			assert(hw->soc->bias_get_combo(hw, desc, &up, &enable) == -ENOTSUPP);
			assert(!writes);
			continue;
		}
		assert(hw->soc->pull_type[pin] == (special ? MTK_PULL_PUPD_R1R0_TYPE : MTK_PULL_PU_PD_TYPE));
		for (u32 pullup = 0; pullup < 2; pullup++) {
			for (u32 arg = 0; arg <= 104; arg++) {
				bool valid = arg == 0 || (special ? (arg >= 100 && arg <= 103) : arg == 1);
				seed();
				int result = hw->soc->bias_set_combo(hw, desc, pullup, arg);
				if (!valid) {
					assert(result == -EINVAL && !writes);
					assert(!memcmp(mmio, expected_mmio, sizeof(mmio)));
					continue;
				}
				assert(!result);
				if (special) {
					u32 code = arg ? arg - 100 : 0;
					expect_field(PINCTRL_PIN_REG_PUPD, pin, code ? !pullup : 1);
					expect_field(PINCTRL_PIN_REG_R0, pin, code & 1);
					expect_field(PINCTRL_PIN_REG_R1, pin, code >> 1);
					assert(writes == 3);
					assert(!hw->soc->bias_get_combo(hw, desc, &up, &enable));
					assert(enable == 100 + code && up == (code ? pullup : 0));
				} else {
					expect_field(PINCTRL_PIN_REG_PU, pin, arg && pullup);
					expect_field(PINCTRL_PIN_REG_PD, pin, arg && !pullup);
					assert(writes == 2);
					assert(!hw->soc->bias_get_combo(hw, desc, &up, &enable));
					assert(enable == arg && up == (arg ? pullup : 0));
				}
				assert(!memcmp(mmio, expected_mmio, sizeof(mmio)));
			}
		}
	}
	puts("PASS: all physical pad bias modes, R1/R0 selectors, invalid arguments without writes");
}

static void test_drive(struct mtk_pinctrl *hw)
{
	for (unsigned int pin = 0; pin < ARRAY_SIZE(mtk_pins_mt6853); pin++) {
		const struct mtk_pin_desc *desc = &mtk_pins_mt6853[pin];
		const struct reference_field *ref = &reference[PINCTRL_PIN_REG_DRV][pin];
		for (u32 ma = 0; ma <= 18; ma++) {
			bool valid = ref->present && ma >= 2 && ma <= (2U << ref->width) && !(ma % 2);
			int result, value;
			seed();
			result = hw->soc->drive_set(hw, desc, ma);
			if (!valid) {
				assert(result < 0 && !writes);
				assert(!memcmp(mmio, expected_mmio, sizeof(mmio)));
				continue;
			}
			assert(!result && writes == 1);
			expect_field(PINCTRL_PIN_REG_DRV, pin, ma / 2 - 1);
			assert(!memcmp(mmio, expected_mmio, sizeof(mmio)));
			assert(!hw->soc->drive_get(hw, desc, &value) && value == (int)ma);
		}
		if (!ref->present) {
			int value;
			assert(hw->soc->drive_get(hw, desc, &value) == -ENOTSUPP);
		}
	}
	/* Shared pad fields must read back consistently. */
	int value;
	assert(!hw->soc->drive_set(hw, &mtk_pins_mt6853[14], 10));
	assert(!hw->soc->drive_get(hw, &mtk_pins_mt6853[15], &value) && value == 10);
	assert(!hw->soc->drive_set(hw, &mtk_pins_mt6853[119], 8));
	assert(!hw->soc->drive_get(hw, &mtk_pins_mt6853[120], &value) && value == 8);
	assert(!hw->soc->drive_get(hw, &mtk_pins_mt6853[121], &value) && value == 8);
	puts("PASS: drive current conversion, 2-bit limits, shared fields, GPIO151 and virtual pad rejection");
}

int main(void)
{
	struct mtk_pinctrl hw = {.nbase = ARRAY_SIZE(mmio), .soc = &mt6853_data};
	for (unsigned int base = 0; base < hw.nbase; base++)
		hw.base[base] = mmio[base];
	assert(hw.soc->npins == 212);
	test_fields(&hw);
	test_bias(&hw);
	test_drive(&hw);
	return 0;
}
