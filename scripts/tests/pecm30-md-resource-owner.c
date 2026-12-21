#include <limits.h>

#define main existing_resources_main
#include "pecm30-modem-resources.c"
#undef main

struct clk {
	unsigned int id;
	unsigned int users;
};

static struct clk clocks[12];
static unsigned int cases;

static int clk_prepare_enable(struct clk *clock)
{
	int result = record('c', clock->id, 0, 0, 0);

	if (!result)
		clock->users++;
	return result;
}

static void clk_disable_unprepare(struct clk *clock)
{
	assert(clock->users);
	record('x', clock->id, 0, 0, 0);
	clock->users--;
}

static int regulator_set_voltage(struct regulator *supply, int minimum, int maximum)
{
	int result = record('s', supply->id, 0, minimum, maximum);

	assert(minimum == maximum);
	if (!result)
		supply->microvolts = minimum;
	return result;
}

static int regulator_is_enabled(struct regulator *supply)
{
	int result = record('i', supply->id, 0, 0, 0);

	return result ? result : (int)supply->users;
}

#include "owner-api.inc"
#include "owner-core.inc"

static struct pecm30_md_owner owner_reset(void)
{
	struct pecm30_md_owner owner = { .resources = reset() };

	for (unsigned int index = 0; index < ARRAY_SIZE(clocks); index++) {
		clocks[index] = (struct clk){ index, index % 2 };
		owner.clocks[index] = &clocks[index];
	}
	return owner;
}

static void child_sources(void)
{
	top.registers[0] &= ~GENMASK(9, 8);
	infra.registers[0xf0c / 4] = (infra.registers[0xf0c / 4] & ~0xffU) | 0x21;
	spm.registers[8 / 4] |= BIT(21);
}

static int prepare_owner(struct pecm30_md_owner *owner)
{
	int result = pecm30_owner_begin(owner);

	if (result)
		return result;
	child_sources();
	result = pecm30_owner_gates(owner, owner->generation);
	if (!result)
		result = pecm30_owner_top(owner, owner->generation, 0);
	if (!result)
		result = pecm30_owner_top(owner, owner->generation, 1);
	if (!result)
		result = pecm30_owner_boot_rails(owner, owner->generation);
	if (!result)
		result = pecm30_owner_vrfdig(owner, owner->generation);
	return result;
}

static void fully_released(struct pecm30_md_owner *owner)
{
	assert(owner->stage == PECM30_OWNER_IDLE);
	assert(!owner->clocks_enabled);
	assert(!owner->resources.prepared && !owner->resources.touched && !owner->resources.enabled);
	assert(!owner->resources.faulted && !owner->release_attempted);
	for (unsigned int index = 0; index < ARRAY_SIZE(clocks); index++)
		assert(clocks[index].users == index % 2);
	restored(&owner->resources);
}

static unsigned int owner_mutations(void)
{
	unsigned int count = 0;

	for (unsigned int index = 0; index < accesses; index++)
		count += strchr("wuedsxc", events[index].operation) != NULL;
	return count;
}

static void test_repeated_generations_and_reverse_private_references(void)
{
	struct pecm30_md_owner owner = owner_reset();

	for (int generation = 1; generation <= 3; generation++) {
		accesses = 0;
		assert(!prepare_owner(&owner));
		assert(owner.generation == generation && owner.stage == PECM30_OWNER_SUPPLIES_READY);
		assert(owner.clocks_enabled == GENMASK(11, 0) && owner.resources.enabled == 3);
		for (unsigned int index = 0; index < ARRAY_SIZE(clocks); index++)
			assert(clocks[index].users == index % 2 + 1);
		unsigned int start = accesses;
		assert(pecm30_owner_begin(&owner) == -EBUSY);
		assert(pecm30_owner_gates(&owner, generation) == -EPERM);
		assert(accesses == start);
		assert(!pecm30_owner_release(&owner, generation, true, true));
		unsigned int next_clock = PECM30_MD_NUM_CLOCKS;
		unsigned int next_rail = MT6853_MD_NUM_SUPPLIES;
		for (unsigned int index = start; index < accesses; index++) {
			if (events[index].operation == 'x')
				assert(events[index].id == --next_clock);
			if (events[index].operation == 'd')
				assert(events[index].id == --next_rail);
		}
		assert(!next_clock && !next_rail);
		fully_released(&owner);
		assert(owner.released_generation == generation);
		start = accesses;
		assert(pecm30_owner_release(&owner, generation, true, true) == -EPERM);
		assert(accesses == start);
		cases++;
	}
}

static void test_no_users_scp_md_and_generation_gates(void)
{
	struct pecm30_md_owner owner = owner_reset();

	assert(!prepare_owner(&owner));
	unsigned int before = accesses;
	assert(pecm30_owner_release(&owner, owner.generation, false, true) == -EBUSY);
	assert(pecm30_owner_release(&owner, owner.generation, true, false) == -EBUSY);
	assert(pecm30_owner_release(&owner, owner.generation + 1, true, true) == -EPERM);
	assert(accesses == before);
	spm.registers[0x16c / 4] = BIT(0);
	before = owner_mutations();
	assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EBUSY);
	assert(owner_mutations() == before && owner.clocks_enabled == GENMASK(11, 0));
	spm.registers[0x16c / 4] = 0;
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	fully_released(&owner);
	cases++;

	owner = owner_reset();
	assert(!pecm30_owner_begin(&owner));
	before = accesses;
	assert(pecm30_owner_top(&owner, owner.generation, 0) == -EPERM);
	assert(pecm30_owner_top(&owner, owner.generation, 2) == -EINVAL);
	assert(pecm30_owner_boot_rails(&owner, owner.generation) == -EPERM);
	assert(pecm30_owner_vrfdig(&owner, owner.generation) == -EPERM);
	assert(pecm30_owner_gates(&owner, owner.generation + 1) == -EPERM);
	assert(accesses == before);
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	fully_released(&owner);
	cases++;
}

static void test_each_prepare_failure_retains_owner_until_confirmed_release(void)
{
	struct pecm30_md_owner owner = owner_reset();

	assert(!prepare_owner(&owner));
	unsigned int total = accesses;
	for (unsigned int failure = 1; failure <= total; failure++) {
		owner = owner_reset();
		fail_first = failure;
		assert(prepare_owner(&owner) < 0);
		if (!owner.resources.prepared) {
			assert(!owner_mutations() && !owner.clocks_enabled && !owner.resources.enabled);
		} else {
			assert(owner.stage == PECM30_OWNER_FAULT);
			unsigned int before = accesses;
			assert(pecm30_owner_gates(&owner, owner.generation) == -EIO);
			assert(pecm30_owner_top(&owner, owner.generation, 0) == -EIO);
			assert(pecm30_owner_boot_rails(&owner, owner.generation) == -EIO);
			assert(pecm30_owner_vrfdig(&owner, owner.generation) == -EIO);
			assert(accesses == before);
			fail_first = 0;
			assert(!pecm30_owner_release(&owner, owner.generation, true, true));
			fully_released(&owner);
		}
		cases++;
	}
}

static void test_each_reported_release_failure_latches_without_followup_mutations(void)
{
	struct pecm30_md_owner owner = owner_reset();
	struct event release[512];

	assert(!prepare_owner(&owner));
	accesses = 0;
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	unsigned int total = accesses;
	memcpy(release, events, total * sizeof(*release));
	for (unsigned int failure = 1; failure <= total; failure++) {
		if (release[failure - 1].operation == 'x')
			continue;
		owner = owner_reset();
		assert(!prepare_owner(&owner));
		accesses = 0;
		fail_first = failure;
		assert(pecm30_owner_release(&owner, owner.generation, true, true) < 0);
		assert(owner.stage == PECM30_OWNER_FAULT && owner.release_attempted);
		unsigned int before = accesses;
		assert(pecm30_owner_begin(&owner) == -EIO);
		assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EIO);
		assert(mt6853_md_resources_put(&owner.resources) == -EBUSY);
		assert(accesses == before);
		cases++;
	}
}

static void test_invalid_inputs_and_changed_hardware_do_not_acquire_more_resources(void)
{
	for (unsigned int index = 0; index < PECM30_MD_NUM_CLOCKS; index++) {
		struct pecm30_md_owner owner = owner_reset();

		owner.clocks[index] = ERR_PTR(-ENODEV);
		assert(pecm30_owner_begin(&owner) == -ENODEV);
		assert(!accesses);
		cases++;
	}
	struct pecm30_md_owner owner = owner_reset();
	owner.generation = INT_MAX;
	assert(pecm30_owner_begin(&owner) == -EOVERFLOW);
	assert(!accesses);
	cases++;

	owner = owner_reset();
	assert(!pecm30_owner_begin(&owner));
	spm.registers[0x398 / 4] = 0;
	unsigned int before = owner_mutations();
	assert(pecm30_owner_gates(&owner, owner.generation) == -EBUSY);
	assert(owner.stage == PECM30_OWNER_FAULT && owner_mutations() == before);
	cases++;
}

int main(void)
{
	assert(!existing_resources_main());
	unsigned int existing_checks = checks;
	test_repeated_generations_and_reverse_private_references();
	test_no_users_scp_md_and_generation_gates();
	test_each_prepare_failure_retains_owner_until_confirmed_release();
	test_each_reported_release_failure_latches_without_followup_mutations();
	test_invalid_inputs_and_changed_hardware_do_not_acquire_more_resources();
	printf("persistent MD owner: %u actual-C cases, existing %u resource checks and %u extra restoration checks passed\n",
	       cases, existing_checks, checks - existing_checks);
	return 0;
}
