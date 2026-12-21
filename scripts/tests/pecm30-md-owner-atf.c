#include "owner-base.inc"

static unsigned int source_cases;
static struct pecm30_md_owner wake_owner;
static bool source_awake;
static int source_wakeup_storage;
static int *source_wakeup = &source_wakeup_storage;
static bool wake_active;
static unsigned int stays, relaxes;

static void __pm_stay_awake(int *source)
{
	assert(source == source_wakeup);
	wake_active = true;
	stays++;
}

static void __pm_relax(int *source)
{
	assert(source == source_wakeup && wake_active);
	wake_active = false;
	relaxes++;
}

#define owner wake_owner
#include "source-wake.inc"
#undef owner

static struct pecm30_md_owner source_ready(void)
{
	struct pecm30_md_owner owner = owner_reset();

	source_request_allowed = source_acknowledged = source_release_allowed = true;
	source_settle = 3;
	assert(!prepare_owner(&owner));
	accesses = 0;
	return owner;
}

static unsigned int smc_calls(void)
{
	unsigned int count = 0;

	for (unsigned int index = 0; index < accesses; index++)
		count += events[index].operation == 'S';
	return count;
}

static void test_successful_negative_status_and_nested_private_references(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	assert(!pecm30_owner_source(&owner, owner.generation, true, &held));
	assert(held == 1 && owner.source.users == 1 && owner.source.issued);
	assert(owner.source.raw_on == (unsigned long)-16 && owner.source.raw_ack == (unsigned long)-16);
	assert(owner.source.raw_settle == 3 && smc_calls() == 3);
	assert((spm.registers[0x430 / 4] & 0x11) == 0x11);
	assert(!pecm30_owner_source(&owner, owner.generation, true, &held));
	assert(owner.source.users == 2 && smc_calls() == 3);
	assert(!pecm30_owner_source(&owner, owner.generation, false, &held));
	assert(held && owner.source.users == 1 && smc_calls() == 3);
	assert(!pecm30_owner_source(&owner, owner.generation, false, &held));
	assert(!held && !owner.source.users && !owner.source.issued && smc_calls() == 4);
	assert(owner.source.raw_off == (unsigned long)-16);
	assert((spm.registers[0x430 / 4] & 0x11) == 0x10);
	assert(pecm30_owner_source(&owner, owner.generation, false, &held) == -EPERM);
	assert(smc_calls() == 4);
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	fully_released(&owner);
	source_cases++;
}

static void test_inherited_request_is_never_cleared(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	spm.registers[0x430 / 4] = 0x11;
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -EBUSY);
	assert(!held && !owner.source.issued && !smc_calls());
	assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EBUSY);
	assert(!smc_calls() && spm.registers[0x430 / 4] == 0x11);
	assert(owner.resources.enabled == 3 && owner.clocks_enabled == GENMASK(11, 0));
	spm.registers[0x430 / 4] &= ~BIT(0);
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	assert(!smc_calls());
	fully_released(&owner);
	source_cases++;
}

static void test_missing_ack_retains_request_and_is_drained_only_after_all_off_gates(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	source_acknowledged = false;
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -ETIMEDOUT);
	assert(held && owner.source.issued && !owner.source.users);
	assert(smc_calls() == 3 && owner.source.raw_ack == (unsigned long)-16);
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -EIO);
	assert(smc_calls() == 3);
	assert(pecm30_owner_release(&owner, owner.generation, false, true) == -EBUSY);
	assert(pecm30_owner_release(&owner, owner.generation, true, false) == -EBUSY);
	spm.registers[0x16c / 4] = BIT(0);
	assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EBUSY);
	assert(smc_calls() == 3);
	spm.registers[0x16c / 4] = 0;
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	assert(smc_calls() == 4 && owner.source.requests_off == 1);
	fully_released(&owner);
	source_cases++;
}

static void test_missing_request_effect_is_resolved_without_a_spurious_release_command(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	source_request_allowed = false;
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -ETIMEDOUT);
	assert(held && smc_calls() == 3);
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	assert(smc_calls() == 3 && !owner.source.requests_off);
	fully_released(&owner);
	source_cases++;
}

static void test_failed_release_is_not_retried_or_forgotten_after_child_exit(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	assert(!pecm30_owner_source(&owner, owner.generation, true, &held));
	source_release_allowed = false;
	assert(pecm30_owner_source(&owner, owner.generation, false, &held) == -ETIMEDOUT);
	assert(held && owner.source.off_attempted && smc_calls() == 4);
	assert(pecm30_owner_source(&owner, owner.generation, false, &held) == -EIO);
	assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EIO);
	assert(smc_calls() == 4 && owner.resources.faulted && owner.source.issued);
	assert(owner.clocks_enabled == GENMASK(11, 0) && owner.resources.enabled == 3);
	unsigned int before = accesses;
	assert(pecm30_owner_release(&owner, owner.generation, true, true) == -EIO);
	assert(mt6853_md_resources_put(&owner.resources) == -EBUSY);
	assert(accesses == before);
	source_cases++;
}

static void test_each_source_read_failure_retains_effects_until_guarded_cleanup(void)
{
	struct pecm30_md_owner owner = source_ready();
	struct event baseline[512];
	unsigned int held = 0;

	assert(!pecm30_owner_source(&owner, owner.generation, true, &held));
	assert(!pecm30_owner_source(&owner, owner.generation, false, &held));
	unsigned int total = accesses;
	memcpy(baseline, events, total * sizeof(*baseline));
	for (unsigned int failure = 1; failure <= total; failure++) {
		if (baseline[failure - 1].operation != 'r')
			continue;
		owner = source_ready();
		fail_first = failure;
		int result = pecm30_owner_source(&owner, owner.generation, true, &held);
		if (!result)
			result = pecm30_owner_source(&owner, owner.generation, false, &held);
		assert(result < 0);
		unsigned int commands = smc_calls();
		assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -EIO);
		assert(smc_calls() == commands);
		fail_first = 0;
		assert(!pecm30_owner_release(&owner, owner.generation, true, true));
		fully_released(&owner);
		source_cases++;
	}
}

static void test_generation_stage_overflow_and_fallback_settle(void)
{
	struct pecm30_md_owner owner = source_ready();
	unsigned int held = 0;

	assert(pecm30_owner_source(&owner, owner.generation + 1, true, &held) == -EPERM);
	assert(!smc_calls());
	source_settle = 100;
	assert(!pecm30_owner_source(&owner, owner.generation, true, &held));
	assert(owner.source.raw_settle == 100);
	owner.source.users = UINT_MAX;
	unsigned int before = smc_calls();
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -EOVERFLOW);
	assert(smc_calls() == before && owner.source.users == UINT_MAX);
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	fully_released(&owner);
	source_cases++;

	owner = owner_reset();
	assert(!pecm30_owner_begin(&owner));
	assert(pecm30_owner_source(&owner, owner.generation, true, &held) == -EIO);
	assert(!smc_calls());
	assert(!pecm30_owner_release(&owner, owner.generation, true, true));
	fully_released(&owner);
	source_cases++;
}

static void test_ready_detach_and_wakeup_source_cover_the_whole_owner_lifetime(void)
{
	wake_owner = source_ready();
	source_awake = wake_active = false;
	stays = relaxes = 0;
	source_wake_sync();
	assert(source_awake && wake_active && stays == 1);
	assert(!pecm30_owner_ready(&wake_owner, wake_owner.generation));
	source_wake_sync();
	assert(!source_awake && !wake_active && relaxes == 1);
	unsigned int held = 0;
	assert(!pecm30_owner_source(&wake_owner, wake_owner.generation, true, &held));
	source_wake_sync();
	assert(source_awake && stays == 2);
	assert(!pecm30_owner_source(&wake_owner, wake_owner.generation, false, &held));
	source_wake_sync();
	assert(!source_awake && relaxes == 2);
	assert(!pecm30_owner_detach(&wake_owner, wake_owner.generation));
	source_wake_sync();
	assert(source_awake && stays == 3);
	assert(pecm30_owner_ready(&wake_owner, wake_owner.generation) == -EALREADY);
	assert(!pecm30_owner_release(&wake_owner, wake_owner.generation, true, true));
	source_wake_sync();
	assert(!source_awake && !wake_active && relaxes == 3);
	fully_released(&wake_owner);
	source_cases++;

	wake_owner = source_ready();
	assert(!pecm30_owner_ready(&wake_owner, wake_owner.generation));
	assert(pecm30_owner_detach(&wake_owner, wake_owner.generation + 1) == -EPERM);
	assert(wake_owner.client_ready);
	assert(!pecm30_owner_source(&wake_owner, wake_owner.generation, true, &held));
	source_release_allowed = false;
	assert(pecm30_owner_source(&wake_owner, wake_owner.generation, false, &held) == -ETIMEDOUT);
	source_wake_sync();
	assert(source_awake && wake_active);
	unsigned int before = relaxes;
	assert(pecm30_owner_release(&wake_owner, wake_owner.generation, true, true) == -EIO);
	source_wake_sync();
	assert(source_awake && wake_active && relaxes == before);
	source_cases++;
}

int main(void)
{
	assert(!prior_owner_main());
	test_successful_negative_status_and_nested_private_references();
	test_inherited_request_is_never_cleared();
	test_missing_ack_retains_request_and_is_drained_only_after_all_off_gates();
	test_missing_request_effect_is_resolved_without_a_spurious_release_command();
	test_failed_release_is_not_retried_or_forgotten_after_child_exit();
	test_each_source_read_failure_retains_effects_until_guarded_cleanup();
	test_generation_stage_overflow_and_fallback_settle();
	test_ready_detach_and_wakeup_source_cover_the_whole_owner_lifetime();
	printf("persistent ATF source: %u actual-C cases passed; no SMC or hardware access\n", source_cases);
	return 0;
}
