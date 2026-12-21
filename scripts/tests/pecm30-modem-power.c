#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(bit) (1U << (bit))
#define GENMASK(high, low) ((UINT32_MAX >> (31 - (high))) & (UINT32_MAX << (low)))
#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))

struct regmap {
	unsigned int id;
	u32 registers[0x1000 / 4];
};

struct event {
	char operation;
	unsigned int map;
	u32 offset;
	u32 mask;
};

static struct regmap spm, infra;
static struct event events[256];
static unsigned int accesses, fail_first, fail_second, checks;
static bool hold_on_ack, hold_off_ack, hold_bus_ack, fail_persistent;
static u32 held_vdnr_mask;

static int record(char operation, struct regmap *map, u32 offset, u32 mask)
{
	assert(offset < 0x1000 && !(offset & 3));
	assert(accesses < ARRAY_SIZE(events));
	events[accesses++] = (struct event){operation, map->id, offset, mask};
	if (accesses == fail_first || accesses == fail_second ||
	    (fail_persistent && accesses >= fail_first))
		return -EIO;
	return 0;
}

static int regmap_read(struct regmap *map, u32 offset, u32 *value)
{
	int ret = record('r', map, offset, 0);

	if (!ret)
		*value = map->registers[offset / 4];
	return ret;
}

static int regmap_write(struct regmap *map, u32 offset, u32 value)
{
	int ret = record('w', map, offset, value);

	assert(map == &infra);
	if (ret)
		return ret;
	switch (offset) {
	case 0x2a0:
		if (!hold_bus_ack)
			map->registers[0x228 / 4] |= value;
		break;
	case 0xb84:
		if (!hold_bus_ack)
			map->registers[0xb90 / 4] |= value & ~held_vdnr_mask;
		break;
	case 0x2a4:
		map->registers[0x228 / 4] &= ~value;
		break;
	case 0xb88:
		map->registers[0xb90 / 4] &= ~value;
		break;
	default:
		assert(false);
	}
	return 0;
}

static int update(struct regmap *map, u32 offset, u32 mask, bool set)
{
	int ret = record(set ? 's' : 'c', map, offset, mask);

	assert(map == &spm && (offset == 0x300 || offset == 0x398));
	if (ret)
		return ret;
	if (set)
		map->registers[offset / 4] |= mask;
	else
		map->registers[offset / 4] &= ~mask;
	if (offset == 0x300 && mask == BIT(2)) {
		if (set && !hold_on_ack)
			map->registers[0x16c / 4] |= BIT(0);
		if (!set && !hold_off_ack)
			map->registers[0x16c / 4] &= ~BIT(0);
	}
	return 0;
}

#define regmap_set_bits(map, offset, mask) update(map, offset, mask, true)
#define regmap_clear_bits(map, offset, mask) update(map, offset, mask, false)
#define regmap_read_poll_timeout(map, offset, value, condition, delay, timeout) ({ \
	int result = -ETIMEDOUT; \
	assert((delay) == 10 && (timeout) == 1000000); \
	for (unsigned int attempt = 0; attempt < 3; attempt++) { \
		result = regmap_read(map, offset, &(value)); \
		if (result || (condition)) \
			break; \
		result = -ETIMEDOUT; \
	} \
	result; \
})

#include "md-power.inc"

static void reset(void)
{
	memset(&spm, 0, sizeof(spm));
	memset(&infra, 0, sizeof(infra));
	spm.id = 0;
	infra.id = 1;
	spm.registers[0x398 / 4] = 0xa5000003;
	spm.registers[0x300 / 4] = 0xa5000000;
	spm.registers[0x16c / 4] = 0xa5000000;
	infra.registers[0x228 / 4] = 0xa5000080;
	infra.registers[0xb90 / 4] = 0xa5101004;
	accesses = fail_first = fail_second = 0;
	hold_on_ack = hold_off_ack = hold_bus_ack = fail_persistent = false;
	held_vdnr_mask = 0;
}

static void cold(void)
{
	assert(spm.registers[0x398 / 4] == 0xa5000003);
	assert(spm.registers[0x300 / 4] == 0xa5000000);
	assert(spm.registers[0x16c / 4] == 0xa5000000);
	assert(infra.registers[0x228 / 4] == 0xa5000080);
	assert(infra.registers[0xb90 / 4] == 0xa5101004);
}

static void expect(const struct event *expected, unsigned int count)
{
	assert(accesses == count);
	for (unsigned int index = 0; index < count; index++) {
		assert(events[index].operation == expected[index].operation);
		assert(events[index].map == expected[index].map);
		assert(events[index].offset == expected[index].offset);
		assert(events[index].mask == expected[index].mask);
	}
	checks++;
}

static void locked(struct mt6853_md_power *power)
{
	unsigned int before = accesses;

	assert(power->faulted);
	assert(mt6853_md_power_on(power, &spm, &infra) == -EIO);
	assert(mt6853_md_power_off(power, &spm, &infra) == -EIO);
	assert(accesses == before);
	checks++;
}

int main(void)
{
	const struct event on[] = {
		{'r', 0, 0x16c, 0}, {'r', 0, 0x300, 0}, {'r', 0, 0x398, 0},
		{'r', 1, 0x228, 0}, {'r', 1, 0xb90, 0},
		{'c', 0, 0x398, BIT(0)}, {'c', 0, 0x398, BIT(1)},
		{'s', 0, 0x300, BIT(0)}, {'s', 0, 0x300, BIT(2)},
		{'r', 0, 0x16c, 0}, {'w', 1, 0xb88, 0x101004}, {'w', 1, 0x2a4, BIT(7)},
	};
	const struct event off[] = {
		{'w', 1, 0x2a0, BIT(7)}, {'r', 1, 0x228, 0},
		{'w', 1, 0xb84, 0x101004}, {'r', 1, 0xb90, 0},
		{'c', 0, 0x300, BIT(2)}, {'r', 0, 0x16c, 0},
		{'s', 0, 0x398, BIT(0)}, {'s', 0, 0x398, BIT(1)}, {'c', 0, 0x300, BIT(0)},
	};
	struct mt6853_md_power power = {};

	reset();
	assert(mt6853_md_power_on(&power, &spm, &infra) == 0 && power.owned);
	expect(on, ARRAY_SIZE(on));
	accesses = 0;
	assert(mt6853_md_power_on(&power, &spm, &infra) == -EBUSY && !accesses);
	assert(mt6853_md_power_off(&power, &spm, &infra) == 0 && !power.owned);
	expect(off, ARRAY_SIZE(off));
	cold();
	accesses = 0;
	assert(mt6853_md_power_off(&power, &spm, &infra) == -EPERM && !accesses);
	checks++;
	reset();
	power = (struct mt6853_md_power){};
	spm.registers[0x300 / 4] |= BIT(3) | BIT(4) | BIT(8);
	assert(mt6853_md_power_on(&power, &spm, &infra) == 0);
	assert(mt6853_md_power_off(&power, &spm, &infra) == 0);
	assert(spm.registers[0x300 / 4] == (0xa5000000 | BIT(3) | BIT(4) | BIT(8)));
	checks++;

	for (unsigned int failure = 1; failure <= ARRAY_SIZE(on); failure++) {
		reset();
		power = (struct mt6853_md_power){};
		fail_first = failure;
		assert(mt6853_md_power_on(&power, &spm, &infra) == -EIO);
		assert(!power.owned && !power.faulted);
		cold();
		if (failure <= 5)
			assert(accesses == failure);
		else
			assert(accesses == failure + ARRAY_SIZE(off));
		checks++;
	}
	for (unsigned int failure = 6; failure <= ARRAY_SIZE(on); failure++) {
		for (unsigned int cleanup = 1; cleanup <= ARRAY_SIZE(off); cleanup++) {
			reset();
			power = (struct mt6853_md_power){};
			fail_first = failure;
			fail_second = failure + cleanup;
			assert(mt6853_md_power_on(&power, &spm, &infra) == -EIO);
			assert(accesses == fail_second && !power.owned);
			locked(&power);
		}
	}
	for (unsigned int failure = 1; failure <= ARRAY_SIZE(off); failure++) {
		reset();
		power = (struct mt6853_md_power){};
		assert(mt6853_md_power_on(&power, &spm, &infra) == 0);
		accesses = 0;
		fail_first = failure;
		assert(mt6853_md_power_off(&power, &spm, &infra) == -EIO);
		assert(accesses == failure && power.owned);
		locked(&power);
	}
	for (unsigned int state = 0; state < 6; state++) {
		reset();
		power = (struct mt6853_md_power){};
		switch (state) {
		case 0: spm.registers[0x16c / 4] |= BIT(0); break;
		case 1: spm.registers[0x300 / 4] |= BIT(2); break;
		case 2: spm.registers[0x300 / 4] |= BIT(0); break;
		case 3: spm.registers[0x398 / 4] &= ~BIT(0); break;
		case 4: infra.registers[0x228 / 4] &= ~BIT(7); break;
		case 5: infra.registers[0xb90 / 4] &= ~BIT(12); break;
		}
		assert(mt6853_md_power_on(&power, &spm, &infra) == -EBUSY);
		for (unsigned int index = 0; index < accesses; index++)
			assert(events[index].operation == 'r');
		checks++;
	}
	reset();
	power = (struct mt6853_md_power){};
	spm.registers[0x16c / 4] = 0xf83d0b43;
	spm.registers[0x300 / 4] = 0xd;
	spm.registers[0x398 / 4] = 0;
	infra.registers[0x228 / 4] = 0xe768100e;
	infra.registers[0xb90 / 4] = 0xf0000000;
	assert(mt6853_md_power_on(&power, &spm, &infra) == -EBUSY);
	assert(accesses == 1 && events[0].operation == 'r');
	checks++;
	reset();
	power = (struct mt6853_md_power){};
	hold_on_ack = true;
	assert(mt6853_md_power_on(&power, &spm, &infra) == -ETIMEDOUT);
	assert(!power.faulted && !power.owned);
	cold();
	checks++;
	reset();
	power = (struct mt6853_md_power){};
	assert(mt6853_md_power_on(&power, &spm, &infra) == 0);
	accesses = 0;
	hold_off_ack = true;
	assert(mt6853_md_power_off(&power, &spm, &infra) == -ETIMEDOUT);
	assert(spm.registers[0x398 / 4] == 0xa5000000);
	assert(spm.registers[0x300 / 4] & BIT(0));
	locked(&power);
	for (unsigned int bit = 0; bit < 32; bit++) {
		if (!(MT6853_MD_VDNR_MASK & BIT(bit)))
			continue;
		reset();
		power = (struct mt6853_md_power){};
		assert(mt6853_md_power_on(&power, &spm, &infra) == 0);
		accesses = 0;
		held_vdnr_mask = BIT(bit);
		assert(mt6853_md_power_off(&power, &spm, &infra) == -ETIMEDOUT);
		assert(spm.registers[0x300 / 4] & BIT(2));
		locked(&power);
	}
	reset();
	power = (struct mt6853_md_power){};
	assert(mt6853_md_power_on(&power, &spm, &infra) == 0);
	accesses = 0;
	hold_bus_ack = true;
	assert(mt6853_md_power_off(&power, &spm, &infra) == -ETIMEDOUT);
	assert(spm.registers[0x300 / 4] & BIT(2));
	locked(&power);
	reset();
	power = (struct mt6853_md_power){};
	fail_first = 6;
	fail_persistent = true;
	assert(mt6853_md_power_on(&power, &spm, &infra) == -EIO);
	locked(&power);
	printf("PASS MT6853 MD power: %u trace, ownership, rollback and fault checks\n", checks);
	return 0;
}
