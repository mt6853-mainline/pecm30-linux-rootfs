#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(index) (1U << (index))
#define GENMASK(high, low) ((UINT32_MAX >> (31 - (high))) & (UINT32_MAX << (low)))
#define __iomem

struct regmap {
	u32 values[0x1000 / 4];
};

static struct regmap spm, infra;
static u32 core_values[2][2];
static void *cores[2] = { core_values[0], core_values[1] };
static bool cold_checked, stopped;
static unsigned int release_before[2], assert_before[2];
static unsigned int reads, fail_read, writes, polls, fail_poll, barriers, cases;

static int regmap_read(struct regmap *map, unsigned int offset, u32 *value)
{
	assert(offset < 0x1000 && !(offset & 3));
	if (++reads == fail_read)
		return -EIO;
	*value = map->values[offset / 4];
	return 0;
}

static int regmap_write(struct regmap *map, unsigned int offset, u32 value)
{
	(void)map;
	(void)offset;
	(void)value;
	assert(false);
	return -EPERM;
}

static int regmap_set_bits(struct regmap *map, unsigned int offset, u32 value)
{
	return regmap_write(map, offset, value);
}

static int regmap_clear_bits(struct regmap *map, unsigned int offset, u32 value)
{
	return regmap_write(map, offset, value);
}

#define regmap_read_poll_timeout(map, offset, value, condition, interval, limit) ({ \
	int result = regmap_read(map, offset, &(value)); \
	if (!result && !(condition)) result = -ETIMEDOUT; \
	result; \
})

static u32 readl(void *address)
{
	return *(u32 *)address;
}

static void writel(u32 value, void *address)
{
	assert(cold_checked && value == 1 && writes < 2);
	assert(address == cores[writes] + 4);
	core_values[writes][0] &= ~BIT(0);
	core_values[writes][1] &= ~BIT(0);
	writes++;
}

#define mb() do { assert(writes == 2); barriers++; } while (0)
#define readl_poll_timeout(address, value, condition, interval, limit) ({ \
	assert(writes == 2 && barriers == 1 && (interval) == 1000 && (limit) == 1000000); \
	(value) = readl(address); \
	int result = ++polls == fail_poll || !(condition) ? -ETIMEDOUT : 0; \
	result; \
})

#include "md-power.inc"
#include "scp-stop.inc"

static void reset(void)
{
	memset(&spm, 0, sizeof(spm));
	memset(&infra, 0, sizeof(infra));
	spm.values[0x398 / 4] = 3;
	infra.values[0x228 / 4] = BIT(7);
	infra.values[0xb90 / 4] = BIT(2) | BIT(12) | BIT(20);
	core_values[0][0] = core_values[1][0] = 0xff01;
	core_values[0][1] = core_values[1][1] = 0xff01;
	cold_checked = stopped = false;
	reads = fail_read = writes = polls = fail_poll = barriers = 0;
}

int main(void)
{
	reset();
	assert(!stop_cores(&spm, &infra, cores));
	assert(cold_checked && stopped && writes == 2 && polls == 4 && barriers == 1);
	assert(release_before[0] == 0xff01 && release_before[1] == 0xff01);
	assert(assert_before[0] == 0xff01 && assert_before[1] == 0xff01);
	assert(core_values[0][0] == 0xff00 && core_values[1][0] == 0xff00);
	cases++;
	for (unsigned int field = 0; field < 10; field++) {
		reset();
		switch (field) {
		case 0: spm.values[0x16c / 4] = BIT(0); break;
		case 1: spm.values[0x300 / 4] = BIT(0); break;
		case 2: spm.values[0x300 / 4] = BIT(2); break;
		case 3: spm.values[0x398 / 4] = 0; break;
		case 4: spm.values[0x398 / 4] = 1; break;
		case 5: spm.values[0x398 / 4] = 2; break;
		case 6: infra.values[0x228 / 4] = 0; break;
		default: infra.values[0xb90 / 4] &= ~BIT(field == 7 ? 2 : field == 8 ? 12 : 20); break;
		}
		assert(stop_cores(&spm, &infra, cores) == -EBUSY);
		assert(!cold_checked && !writes && !stopped);
		cases++;
	}
	for (unsigned int failure = 1; failure <= 5; failure++) {
		reset();
		fail_read = failure;
		assert(stop_cores(&spm, &infra, cores) == -EIO);
		assert(!cold_checked && !writes && !stopped);
		cases++;
	}
	for (unsigned int core = 0; core < 2; core++) {
		reset();
		core_values[core][1] &= ~BIT(0);
		assert(stop_cores(&spm, &infra, cores) == -EBUSY);
		assert(cold_checked && !writes && !stopped);
		cases++;
	}
	reset();
	core_values[0][0] = core_values[1][0] = 0xff00;
	core_values[0][1] = core_values[1][1] = 0xff00;
	assert(stop_cores(&spm, &infra, cores) == -EALREADY);
	assert(!writes && !stopped);
	cases++;
	for (unsigned int failure = 1; failure <= 4; failure++) {
		reset();
		fail_poll = failure;
		assert(stop_cores(&spm, &infra, cores) == -ETIMEDOUT);
		assert(writes == 2 && !stopped && polls == failure);
		cases++;
	}
	printf("actual MD-cold-gated SCP stop: %u cases passed; no hardware accessed\n", cases);
	return 0;
}
