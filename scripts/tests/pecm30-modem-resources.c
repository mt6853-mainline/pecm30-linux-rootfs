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
#define ERR_PTR(value) ((void *)(intptr_t)(value))
#define IS_ERR(value) ((uintptr_t)(value) >= (uintptr_t)-4095)
#define IS_ERR_OR_NULL(value) (!(value) || IS_ERR(value))
#define PTR_ERR(value) ((int)(intptr_t)(value))
#define EPROBE_DEFER 517

struct regmap {
	unsigned int id;
	u32 registers[0x1000 / 4];
};

struct regulator {
	unsigned int id;
	int microvolts;
	unsigned int users;
};

struct device {
	bool present[3];
	struct regulator *supplies[3];
};

struct event {
	char operation;
	unsigned int id;
	u32 offset;
	u32 mask;
	u32 value;
};

static struct regmap top, infra, spm;
static struct regulator rails[3];
static struct device device;
static struct event events[512];
static unsigned int accesses, fail_first, fail_second, checks;
static bool commit_failed_update, lose_cold_state, ignore_update, drift_voltage;

static int record(char operation, unsigned int id, u32 offset, u32 mask, u32 value)
{
	assert(accesses < ARRAY_SIZE(events));
	events[accesses++] = (struct event){operation, id, offset, mask, value};
	if (accesses == fail_first || accesses == fail_second) {
		if (lose_cold_state)
			spm.registers[0x16c / 4] |= BIT(0);
		return -EIO;
	}
	return 0;
}

static int regmap_read(struct regmap *map, u32 offset, u32 *value)
{
	int ret = record('r', map->id, offset, 0, 0);

	assert(offset < 0x1000 && !(offset & 3));
	if (!ret)
		*value = map->registers[offset / 4];
	return ret;
}

static int regmap_write(struct regmap *map, u32 offset, u32 value)
{
	int ret = record('w', map->id, offset, 0, value);

	if (ret)
		return ret;
	if (map == &spm) {
		assert(offset == 0 && value == 0x0b160001);
		map->registers[0] = value;
	} else {
		assert(map == &infra);
		switch (offset) {
		case 0x2a0: map->registers[0x228 / 4] |= value; break;
		case 0xb84: map->registers[0xb90 / 4] |= value; break;
		case 0x2a4: map->registers[0x228 / 4] &= ~value; break;
		case 0xb88: map->registers[0xb90 / 4] &= ~value; break;
		default: assert(false);
		}
	}
	return 0;
}

static int regmap_update_bits(struct regmap *map, u32 offset, u32 mask, u32 value)
{
	int ret = record('u', map->id, offset, mask, value);

	if ((!ret || commit_failed_update) && !ignore_update) {
		map->registers[offset / 4] &= ~mask;
		map->registers[offset / 4] |= value & mask;
		if (map == &spm && offset == 0x300 && mask == BIT(2)) {
			if (value)
				map->registers[0x16c / 4] |= BIT(0);
			else
				map->registers[0x16c / 4] &= ~BIT(0);
		}
	}
	return ret;
}

#define regmap_set_bits(map, offset, mask) regmap_update_bits(map, offset, mask, mask)
#define regmap_clear_bits(map, offset, mask) regmap_update_bits(map, offset, mask, 0)
#define regmap_read_poll_timeout(map, offset, value, condition, delay, timeout) ({ \
	int result = regmap_read(map, offset, &(value)); \
	assert((delay) == 10 && (timeout) == 1000000); \
	if (!result && !(condition)) result = -ETIMEDOUT; \
	result; \
})

static bool device_property_present(struct device *dev, const char *property)
{
	const char *names[] = { "vsram-md-supply", "vmodem-supply", "vrfdig-supply" };

	for (unsigned int index = 0; index < ARRAY_SIZE(names); index++)
		if (!strcmp(property, names[index]))
			return dev->present[index];
	assert(false);
	return false;
}

static struct regulator *regulator_get_optional(struct device *dev, const char *name)
{
	const char *names[] = { "vsram-md", "vmodem", "vrfdig" };

	for (unsigned int index = 0; index < ARRAY_SIZE(names); index++) {
		if (strcmp(name, names[index]))
			continue;
		if (record('g', index, 0, 0, 0))
			return ERR_PTR(-EPROBE_DEFER);
		return dev->supplies[index];
	}
	assert(false);
	return NULL;
}

static void regulator_put(struct regulator *regulator)
{
	record('p', regulator->id, 0, 0, 0);
}

static bool regulator_is_equal(struct regulator *first, struct regulator *second)
{
	return first == second;
}

static int regulator_get_voltage(struct regulator *regulator)
{
	int ret = record('v', regulator->id, 0, 0, 0);

	return ret ? ret : regulator->microvolts;
}

static int regulator_enable(struct regulator *regulator)
{
	int ret = record('e', regulator->id, 0, 0, 0);

	if (!ret) {
		regulator->users++;
		if (drift_voltage && regulator->id == 2)
			regulator->microvolts += 6250;
	}
	return ret;
}

static int regulator_disable(struct regulator *regulator)
{
	int ret = record('d', regulator->id, 0, 0, 0);

	assert(regulator->users);
	if (!ret)
		regulator->users--;
	return ret;
}

#include "md-power.inc"
#include "md-resources.inc"

static struct mt6853_md_resources reset(void)
{
	struct mt6853_md_resources resources = {
		.top = &top, .infra = &infra, .spm = &spm,
		.startup_uv = { 825000, 825000, 700000 },
	};

	memset(&top, 0, sizeof(top));
	memset(&infra, 0, sizeof(infra));
	memset(&spm, 0, sizeof(spm));
	top.id = 0;
	infra.id = 1;
	spm.id = 2;
	top.registers[0] = 0xa5000300;
	infra.registers[0xf0c / 4] = 0x01000000;
	spm.registers[8 / 4] = 0x04000000;
	spm.registers[0x398 / 4] = 3;
	infra.registers[0x228 / 4] = BIT(7);
	infra.registers[0xb90 / 4] = BIT(2) | BIT(12) | BIT(20);
	for (unsigned int index = 0; index < ARRAY_SIZE(rails); index++) {
		rails[index] = (struct regulator){index, resources.startup_uv[index], index != 2};
		resources.supplies[index] = &rails[index];
		device.present[index] = true;
		device.supplies[index] = &rails[index];
	}
	accesses = fail_first = fail_second = 0;
	commit_failed_update = lose_cold_state = ignore_update = drift_voltage = false;
	return resources;
}

static unsigned int mutations(void)
{
	unsigned int count = 0;

	for (unsigned int index = 0; index < accesses; index++)
		if (strchr("wued", events[index].operation))
			count++;
	return count;
}

static void restored(struct mt6853_md_resources *resources)
{
	assert(!resources->prepared && !resources->enabled && !resources->touched);
	assert(top.registers[0] == 0xa5000300);
	assert(infra.registers[0xf0c / 4] == 0x01000000);
	assert(spm.registers[8 / 4] == 0x04000000);
	for (unsigned int index = 0; index < ARRAY_SIZE(rails); index++)
		assert(rails[index].users == (index != 2));
	checks++;
}

static void locked(struct mt6853_md_resources *resources)
{
	unsigned int before = accesses;

	assert(resources->faulted);
	assert(mt6853_md_resources_prepare(resources) == -EIO);
	assert(mt6853_md_resources_unprepare(resources) == -EIO);
	assert(mt6853_md_resources_put(resources) == -EBUSY);
	assert(accesses == before);
	checks++;
}

int main(void)
{
	struct mt6853_md_resources resources;
	struct mt6853_md_power power = {};
	unsigned int prepare_accesses, restore_accesses, update_failure;

	for (unsigned int index = 0; index < ARRAY_SIZE(rails); index++) {
		resources = reset();
		memset(resources.supplies, 0, sizeof(resources.supplies));
		device.present[index] = false;
		assert(mt6853_md_resources_get(&device, &resources) == -ENODEV);
		assert(!accesses);
		checks++;
		resources = reset();
		memset(resources.supplies, 0, sizeof(resources.supplies));
		fail_first = index + 1;
		assert(mt6853_md_resources_get(&device, &resources) == -EPROBE_DEFER);
		assert(!mutations() && !resources.supplies[0]);
		checks++;
	}
	resources = reset();
	memset(resources.supplies, 0, sizeof(resources.supplies));
	device.supplies[2] = &rails[0];
	assert(mt6853_md_resources_get(&device, &resources) == -EINVAL);
	assert(!mutations());
	checks++;
	resources = reset();
	memset(resources.supplies, 0, sizeof(resources.supplies));
	assert(!mt6853_md_resources_get(&device, &resources));
	assert(mt6853_md_resources_get(&device, &resources) == -EBUSY);
	assert(!mutations());
	assert(!mt6853_md_resources_put(&resources));
	for (unsigned int index = 0; index < ARRAY_SIZE(rails); index++)
		assert(!resources.supplies[index]);
	checks++;

	resources = reset();
	spm.registers[0x16c / 4] = BIT(0);
	spm.registers[0x300 / 4] = 0xd;
	assert(mt6853_md_resources_prepare(&resources) == -EBUSY);
	assert(!mutations() && !resources.faulted);
	checks++;
	resources = reset();
	rails[1].microvolts = 775000;
	assert(mt6853_md_resources_prepare(&resources) == -ERANGE);
	assert(!mutations());
	checks++;
	resources = reset();
	resources.top = NULL;
	assert(mt6853_md_resources_prepare(&resources) == -ENODEV);
	assert(!accesses);
	checks++;
	resources = reset();
	resources.supplies[1] = ERR_PTR(-EPROBE_DEFER);
	assert(mt6853_md_resources_prepare(&resources) == -EINVAL);
	assert(!accesses);
	checks++;

	resources = reset();
	assert(!mt6853_md_resources_prepare(&resources));
	prepare_accesses = accesses;
	assert(resources.prepared && resources.enabled == 3 && resources.touched == 7);
	assert(mt6853_md_resources_put(&resources) == -EBUSY);
	assert(top.registers[0] == 0xa5000000);
	assert(infra.registers[0xf0c / 4] == 0x01000021);
	assert(spm.registers[8 / 4] == 0x04200000);
	for (unsigned int index = 0, enabled = 0; index < accesses; index++) {
		if (events[index].operation == 'e') {
			assert(events[index].id == enabled);
			enabled++;
		}
	}
	assert(mt6853_md_resources_prepare(&resources) == -EBUSY);
	assert(accesses == prepare_accesses);
	update_failure = 0;
	for (unsigned int index = 0; index < prepare_accesses; index++) {
		if (events[index].operation == 'u') {
			update_failure = index + 1;
			break;
		}
	}
	assert(update_failure);
	accesses = 0;
	assert(!mt6853_md_resources_unprepare(&resources));
	restore_accesses = accesses;
	assert(events[restore_accesses - 3].operation == 'd' && events[restore_accesses - 3].id == 2);
	assert(events[restore_accesses - 2].operation == 'd' && events[restore_accesses - 2].id == 1);
	assert(events[restore_accesses - 1].operation == 'd' && events[restore_accesses - 1].id == 0);
	restored(&resources);
	assert(mt6853_md_resources_unprepare(&resources) == -EPERM);
	checks++;

	for (unsigned int failure = 1; failure <= prepare_accesses; failure++) {
		for (unsigned int commit = 0; commit < 2; commit++) {
			resources = reset();
			fail_first = failure;
			commit_failed_update = commit;
			assert(mt6853_md_resources_prepare(&resources) == -EIO);
			assert(!resources.faulted);
			restored(&resources);
		}
	}
	for (unsigned int failure = 1; failure <= restore_accesses; failure++) {
		resources = reset();
		assert(!mt6853_md_resources_prepare(&resources));
		accesses = 0;
		fail_first = failure;
		assert(mt6853_md_resources_unprepare(&resources) == -EIO);
		locked(&resources);
		unsigned int remaining = resources.enabled;
		for (unsigned int index = 0; index < remaining; index++)
			assert(rails[index].users == (index != 2) + 1);
		checks++;
	}
	resources = reset();
	fail_first = update_failure;
	fail_second = update_failure + 1;
	assert(mt6853_md_resources_prepare(&resources) == -EIO);
	assert(resources.enabled == 3);
	locked(&resources);
	resources = reset();
	fail_first = update_failure;
	lose_cold_state = true;
	assert(mt6853_md_resources_prepare(&resources) == -EIO);
	assert(resources.enabled == 3);
	locked(&resources);
	resources = reset();
	ignore_update = true;
	assert(mt6853_md_resources_prepare(&resources) == -EIO);
	restored(&resources);
	resources = reset();
	drift_voltage = true;
	assert(mt6853_md_resources_prepare(&resources) == -ERANGE);
	restored(&resources);
	assert(rails[2].microvolts == 706250);

	resources = reset();
	assert(!mt6853_md_resources_prepare(&resources));
	assert(!mt6853_md_power_on(&power, &spm, &infra));
	accesses = 0;
	assert(mt6853_md_resources_unprepare(&resources) == -EBUSY);
	assert(resources.enabled == 3 && resources.prepared && !mutations());
	assert(!mt6853_md_power_off(&power, &spm, &infra));
	assert(!mt6853_md_resources_unprepare(&resources));
	restored(&resources);

	for (unsigned int index = 0; index < 2; index++) {
		resources = reset();
		assert(!mt6853_md_resources_prepare(&resources));
		struct regmap *map = mt6853_md_resource_map(&resources, index);
		u32 offset = mt6853_md_resource_offsets[index];
		map->registers[offset / 4] ^= index == 0 ? BIT(8) : BIT(2);
		accesses = 0;
		assert(mt6853_md_resources_unprepare(&resources) == -EBUSY);
		assert(resources.enabled == 3 && !mutations());
		locked(&resources);
	}

	resources = reset();
	assert(!mt6853_md_resources_prepare(&resources));
	top.registers[0] |= BIT(4);
	infra.registers[0xf0c / 4] |= BIT(16);
	spm.registers[8 / 4] |= BIT(12);
	assert(!mt6853_md_resources_unprepare(&resources));
	assert(top.registers[0] == 0xa5000310);
	assert(infra.registers[0xf0c / 4] == 0x01010000);
	assert(spm.registers[8 / 4] == 0x04001000);
	checks++;

	resources = reset();
	top.registers[0] &= ~(BIT(8) | BIT(9));
	infra.registers[0xf0c / 4] |= 0x21;
	spm.registers[8 / 4] |= BIT(21);
	assert(!mt6853_md_resources_prepare(&resources));
	assert(!resources.touched);
	assert(!mt6853_md_resources_unprepare(&resources));
	assert(top.registers[0] == 0xa5000000);
	assert(infra.registers[0xf0c / 4] == 0x01000021);
	assert(spm.registers[8 / 4] == 0x04200000);
	checks++;
	printf("PASS MD resource ownership: %u checks, %u prepare/%u release fault positions\n",
	       checks, prepare_accesses, restore_accesses);
	return 0;
}
