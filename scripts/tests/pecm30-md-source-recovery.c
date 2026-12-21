#include "owner-base.inc"

static unsigned int recovery_cases;

static unsigned int source_calls(void)
{
	unsigned int total = 0;

	for (unsigned int index = 0; index < accesses; index++)
		total += events[index].operation == 'S';
	return total;
}

static struct pecm30_md_owner generation2(void)
{
	struct pecm30_md_owner owner;

	memset(voltage_votes, 0, sizeof(voltage_votes));
	sync_failure = -1;
	ignore_sync = false;
	source_request_allowed = source_acknowledged = source_release_allowed = true;
	source_settle = 3;
	owner = owner_reset();
	assert(!prepare_owner(&owner));
	assert(!pecm30_owner_release(&owner, 1, true, true));
	assert(!prepare_owner(&owner));
	assert(!pecm30_owner_ready(&owner, 2));
	assert(owner.generation == 2 && owner.released_generation == 1);
	accesses = 0;
	return owner;
}

static void next_generation(struct pecm30_md_owner *owner)
{
	assert(owner->fault_events == 1);
	assert(!owner->source.issued && !owner->source.users);
	assert(!owner->clocks_enabled && !owner->resources.enabled);
	assert(!prepare_owner(owner));
	assert(!pecm30_owner_ready(owner, 3));
	assert(owner->generation == 3 && owner->released_generation == 2);
	assert(owner->fault_events == 1 && owner->last_error == 0);
	assert(!owner->source.last_error && !owner->source.requests_on && !owner->source.requests_off);
	assert(owner->stage == PECM30_OWNER_SUPPLIES_READY);
	recovery_cases++;
}

static void get_timeout_with_and_without_request_effect(void)
{
	for (unsigned int effect = 0; effect < 2; effect++) {
		struct pecm30_md_owner owner = generation2();
		unsigned int held = 0;

		source_request_allowed = effect;
		source_acknowledged = false;
		assert(pecm30_owner_source(&owner, 2, true, &held) == -ETIMEDOUT);
		assert(held && owner.source.issued && !owner.source.users);
		assert(owner.stage == PECM30_OWNER_FAULT && owner.fault_events == 1);
		assert(source_calls() == 3);
		assert(!pecm30_owner_detach(&owner, 2));
		assert(pecm30_owner_release(&owner, 2, false, true) == -EBUSY);
		assert(pecm30_owner_release(&owner, 2, true, false) == -EBUSY);
		const unsigned int offsets[] = { 0x16c, 0x300, 0x398 };
		const unsigned int wrong[] = { 1, 5, 0 };

		for (unsigned int index = 0; index < ARRAY_SIZE(offsets); index++) {
			unsigned int saved = spm.registers[offsets[index] / 4];

			spm.registers[offsets[index] / 4] = wrong[index];
			assert(pecm30_owner_release(&owner, 2, true, true) == -EBUSY);
			assert(source_calls() == 3 && owner.source.issued);
			spm.registers[offsets[index] / 4] = saved;
			recovery_cases++;
		}
		assert(!pecm30_owner_release(&owner, 2, true, true));
		assert(source_calls() == 3 + effect);
		assert(owner.source.requests_off == effect);
		next_generation(&owner);
	}
}

static void timed_out_put_never_reissues_off(void)
{
	for (unsigned int cleared_late = 0; cleared_late < 2; cleared_late++) {
		struct pecm30_md_owner owner = generation2();
		unsigned int held = 0;

		assert(!pecm30_owner_source(&owner, 2, true, &held));
		source_release_allowed = false;
		assert(pecm30_owner_source(&owner, 2, false, &held) == -ETIMEDOUT);
		assert(held && owner.source.off_attempted && source_calls() == 4);
		assert(!pecm30_owner_detach(&owner, 2));
		if (cleared_late) {
			spm.registers[0x430 / 4] &= ~BIT(0);
			assert(!pecm30_owner_release(&owner, 2, true, true));
			assert(source_calls() == 4);
			next_generation(&owner);
		} else {
			assert(pecm30_owner_release(&owner, 2, true, true) == -EIO);
			assert(source_calls() == 4 && owner.resources.faulted);
			assert(owner.clocks_enabled == GENMASK(11, 0) && owner.resources.enabled == 3);
			assert(pecm30_owner_release(&owner, 2, true, true) == -EIO);
			assert(source_calls() == 4);
			recovery_cases++;
		}
	}
}

int main(void)
{
	get_timeout_with_and_without_request_effect();
	timed_out_put_never_reissues_off();
	printf("deployed voltage owner source fault: %u actual-C cases; preserved history, no blind off retry\n", recovery_cases);
	return 0;
}
