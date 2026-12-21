#include "owner-base.inc"

static unsigned int voltage_cases;

static struct pecm30_md_owner voltage_reset(void)
{
	memset(voltage_votes, 0, sizeof(voltage_votes));
	sync_failure = -1;
	ignore_sync = false;
	return owner_reset();
}

static void runtime_voltage_change(void)
{
	rails[1].microvolts = 575000;
	rails[2].microvolts = 650000;
}

static unsigned int sync_calls(unsigned int id)
{
	unsigned int total = 0;

	for (unsigned int index = 0; index < accesses; index++)
		total += events[index].operation == 'y' && events[index].id == id;
	return total;
}

static void test_original_cached_vote_is_reproducible(void)
{
	struct pecm30_md_owner owner = voltage_reset();

	assert(!regulator_set_voltage(owner.resources.supplies[1], 825000, 825000));
	runtime_voltage_change();
	assert(!regulator_set_voltage(owner.resources.supplies[1], 825000, 825000));
	assert(regulator_get_voltage(owner.resources.supplies[1]) == 575000);
	assert(!sync_calls(1));
	voltage_cases++;
}

static void test_same_owner_repeated_leases_after_firmware_changes(void)
{
	struct pecm30_md_owner owner = voltage_reset();

	for (int generation = 1; generation <= 5; generation++) {
		accesses = 0;
		assert(!prepare_owner(&owner));
		assert(owner.generation == generation);
		assert(rails[0].microvolts == 825000 && rails[1].microvolts == 825000);
		assert(rails[2].microvolts == 700000);
		for (unsigned int index = 0; index < ARRAY_SIZE(rails); index++)
			assert(sync_calls(index) == 1);
		assert(!pecm30_owner_ready(&owner, generation));
		unsigned int held = 0;
		assert(pecm30_owner_source(&owner, generation + 1, true, &held) == -EPERM);
		assert(!held);
		runtime_voltage_change();
		assert(!pecm30_owner_detach(&owner, generation));
		assert(!pecm30_owner_release(&owner, generation, true, true));
		fully_released(&owner);
		assert(rails[1].microvolts == 575000 && rails[2].microvolts == 650000);
		assert(owner.released_generation == generation);
		voltage_cases++;
	}
}

static void test_each_sync_failure_retains_partial_resources(void)
{
	for (unsigned int failure = 0; failure < ARRAY_SIZE(rails); failure++) {
		struct pecm30_md_owner owner = voltage_reset();

		assert(!prepare_owner(&owner));
		assert(!pecm30_owner_release(&owner, owner.generation, true, true));
		runtime_voltage_change();
		sync_failure = failure;
		assert(prepare_owner(&owner) == -EIO);
		assert(owner.generation == 2 && owner.stage == PECM30_OWNER_FAULT);
		assert(owner.resources.enabled == failure && owner.clocks_enabled == GENMASK(11, 0));
		assert(pecm30_owner_ready(&owner, 2) == -EBUSY);
		assert(pecm30_owner_release(&owner, 2, true, false) == -EBUSY);
		unsigned int before = accesses;
		assert(pecm30_owner_begin(&owner) == -EBUSY);
		assert(accesses == before);
		assert(!pecm30_owner_release(&owner, 2, true, true));
		fully_released(&owner);
		voltage_cases++;
	}
}

static void test_sync_success_does_not_weaken_physical_readback(void)
{
	struct pecm30_md_owner owner = voltage_reset();

	assert(!prepare_owner(&owner));
	assert(!pecm30_owner_release(&owner, 1, true, true));
	runtime_voltage_change();
	ignore_sync = true;
	assert(prepare_owner(&owner) == -EIO);
	assert(owner.resources.enabled == 2 && owner.stage == PECM30_OWNER_FAULT);
	assert(owner.status.voltage_after[1] == 575000);
	assert(!pecm30_owner_release(&owner, 2, true, true));
	fully_released(&owner);
	voltage_cases++;
}

static void test_no_sync_after_voltage_set_failure(void)
{
	struct pecm30_md_owner owner = voltage_reset();

	fail_first = 1;
	assert(pecm30_owner_set_boot_voltage(owner.resources.supplies[1], 825000) == -EIO);
	assert(accesses == 1 && !sync_calls(1));
	voltage_cases++;
}

int main(void)
{
	test_original_cached_vote_is_reproducible();
	test_same_owner_repeated_leases_after_firmware_changes();
	test_each_sync_failure_retains_partial_resources();
	test_sync_success_does_not_weaken_physical_readback();
	test_no_sync_after_voltage_set_failure();
	printf("voltage sync: %u actual-C cases passed; cached votes reproduced, no hardware access\n", voltage_cases);
	return 0;
}
