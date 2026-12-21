// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((UINT32_MAX >> (31 - (h))) & (UINT32_MAX << (l)))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define PWR_SRAM_CLKISO_BIT BIT(5)
#define PWR_SRAM_ISOINT_B_BIT BIT(6)
#define MTK_POLL_DELAY_US 10
#define MTK_POLL_TIMEOUT 1000000

/* Include the production data and types without replacing their definitions. */
#include "mt6853-pm-domains.h"

enum map_id { MAP_SPM, MAP_INFRA, MAP_INFRA_BCRM };
struct regmap { enum map_id id; };
struct scpsys {
	struct regmap *base;
	u8 bus_prot_index[BUS_PROT_BLOCK_COUNT];
	struct regmap **bus_prot;
};
struct scpsys_domain {
	const struct scpsys_domain_data *data;
	const struct scpsys_hwv_domain_data *hwv_data;
	struct scpsys *scpsys;
};
struct event {
	char op;
	enum map_id block;
	u32 offset, mask, ack;
};
enum operation { OP_BUS_OFF, OP_BUS_ON, OP_SRAM_OFF, OP_SRAM_ON };
struct test {
	const char *name;
	unsigned int id;
	enum operation operation;
	const struct event *events;
	size_t count;
};
struct metadata {
	const char *name;
	u32 control, status;
};
#include "stock-expectations.inc"

static struct regmap maps[] = {{MAP_SPM}, {MAP_INFRA}, {MAP_INFRA_BCRM}};
static struct regmap *bus_maps[] = {&maps[1], &maps[2]};
static struct scpsys scpsys = { .base = &maps[0], .bus_prot = bus_maps };
static const struct test *current;
static size_t cursor, fail_at;
static bool failed;
static unsigned int cases;

static const struct event *next(char op, struct regmap *map, u32 offset)
{
	assert(!failed); /* No further accesses after a timeout. */
	assert(cursor < current->count);
	const struct event *event = &current->events[cursor++];
	assert(event->op == op && event->block == map->id && event->offset == offset);
	return event;
}

static int access_reg(char op, struct regmap *map, u32 offset, u32 mask)
{
	assert(next(op, map, offset)->mask == mask);
	return 0;
}

#define regmap_write(m, o, v) access_reg('w', m, o, v)
#define regmap_set_bits(m, o, v) access_reg('s', m, o, v)
#define regmap_clear_bits(m, o, v) access_reg('c', m, o, v)
#define udelay(us) assert((us) == 1)

/* Exercise the real predicate with every ACK bit missing or spuriously set. */
#define regmap_read_poll_timeout(m, o, val, condition, delay, timeout) ({ \
	const struct event *event = next('p', m, o); \
	assert((delay) == MTK_POLL_DELAY_US && (timeout) == MTK_POLL_TIMEOUT); \
	assert(event->mask); \
	for (unsigned int bit = 0; bit < 32; bit++) { \
		if (!(event->mask & BIT(bit))) \
			continue; \
		(val) = event->ack ^ BIT(bit); \
		assert(!(condition)); \
	} \
	(val) = event->ack | ~event->mask; \
	assert(condition); /* Unrelated bits must not affect the result. */ \
	failed = cursor - 1 == fail_at; \
	failed ? -ETIMEDOUT : 0; \
})

/* These are extracted verbatim from mtk-pm-domains.c on every test run. */
#include "scpsys-helpers.inc"

static void run(const struct test *test, size_t failure, u8 flags)
{
	struct scpsys_domain pd = {
		.data = &scpsys_domain_data_mt6853[test->id], .scpsys = &scpsys,
	};
	int ret;

	current = test;
	cursor = 0;
	fail_at = failure;
	failed = false;
	switch (test->operation) {
	case OP_BUS_OFF: ret = scpsys_bus_protect_enable(&pd, flags); break;
	case OP_BUS_ON: ret = scpsys_bus_protect_disable(&pd, flags); break;
	case OP_SRAM_OFF: ret = scpsys_sram_disable(&pd); break;
	case OP_SRAM_ON: ret = scpsys_sram_enable(&pd); break;
	default: assert(false); return;
	}
	if (failure == SIZE_MAX) {
		assert(ret == 0 && !failed);
		assert(cursor == (flags ? 0 : test->count));
	} else {
		assert(ret == -ETIMEDOUT && failed && cursor == failure + 1);
	}
	cases++;
}

static void legacy_release(void)
{
	/* NULL bp_clr_cfg must keep reverse order, clear ACKs, and flag filtering. */
	const struct scpsys_domain_data data = {
		.bp_cfg = {
			BUS_PROT_WR(INFRA, BIT(1), 0x100, 0x104, 0x108),
			BUS_PROT_WR_IGN_SUBCLK(INFRA, BIT(2), 0x200, 0x204, 0x208),
			BUS_PROT_WR(INFRA, BIT(3), 0x300, 0x304, 0x308),
		},
	};
	const struct event events[] = {
		{'w', MAP_INFRA, 0x304, BIT(3), 0},
		{'p', MAP_INFRA, 0x308, BIT(3), 0},
		{'w', MAP_INFRA, 0x104, BIT(1), 0},
		{'p', MAP_INFRA, 0x108, BIT(1), 0},
		{'w', MAP_INFRA, 0x204, BIT(2), 0},
	};
	const struct test test = { .events = events, .count = ARRAY_SIZE(events) };
	struct scpsys_domain pd = { .data = &data, .scpsys = &scpsys };

	current = &test;
	cursor = 0;
	fail_at = SIZE_MAX;
	failed = false;
	assert(scpsys_bus_protect_disable(&pd, 0) == 0);
	assert(cursor == 4);
	assert(scpsys_bus_protect_disable(&pd, BUS_PROT_IGNORE_SUBCLK) == 0);
	assert(cursor == test.count);
	cases++;
}

int main(void)
{
	assert(mt6853_scpsys_data.num_domains == ARRAY_SIZE(metadata));
	assert(mt6853_scpsys_data.num_bus_prot_blocks == ARRAY_SIZE(bus_maps));
	for (size_t i = 0; i < ARRAY_SIZE(bus_maps); i++)
		scpsys.bus_prot_index[mt6853_scpsys_data.bus_prot_blocks[i]] = i;
	for (size_t i = 0; i < ARRAY_SIZE(metadata); i++) {
		const struct scpsys_domain_data *data = &scpsys_domain_data_mt6853[i];

		assert(strcmp(data->name, metadata[i].name) == 0);
		assert(data->ctl_offs == (int)metadata[i].control);
		assert(data->sta_mask == metadata[i].status);
		assert(data->pwr_sta_offs == 0x16c && data->pwr_sta2nd_offs == 0x170);
		assert(data->caps == (i == MT6853_POWER_DOMAIN_DISP ?
				     MTK_SCPD_ALWAYS_ON : MTK_SCPD_KEEP_DEFAULT_OFF));
	}
	for (size_t i = 0; i < ARRAY_SIZE(tests); i++) {
		const struct test *test = &tests[i];

		run(test, SIZE_MAX, 0);
		for (size_t j = 0; j < test->count; j++)
			if (test->events[j].op == 'p')
				run(test, j, 0);
		if (test->operation == OP_BUS_ON || test->operation == OP_BUS_OFF)
			run(test, SIZE_MAX, BUS_PROT_IGNORE_SUBCLK);
	}
	legacy_release();
	printf("PASS: %u bus/SRAM sequence, timeout, and legacy cases (six domains)\n", cases);
	return 0;
}
