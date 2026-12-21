#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define __iomem
#define BIT(value) (1UL << (value))
#define READ_ONCE(value) (value)
#define pr_err(...) ((void)0)
#define pr_info(...) ((void)0)
#define wmb() ((void)0)

static unsigned char registers[32];
static unsigned int resource_generation = 7, md_src_lock_en, md_src_held;
static int md_src_error, get_result, put_result;
static unsigned int writes, source_get_calls, source_put_calls, cases;
static unsigned long ccif_kick_pending, ccif_tx_deferred;

static unsigned int readl(void *address)
{
	unsigned int value;

	memcpy(&value, address, sizeof(value));
	return value;
}

static void writel(unsigned int value, void *address)
{
	assert(!md_src_lock_en || md_src_held);
	writes++;
	memcpy(address, &value, sizeof(value));
}

static int pecm30_md_owner_source(int generation, bool request, unsigned int *held)
{
	assert(generation == 7);
	if (request) {
		assert(!writes);
		source_get_calls++;
		*held = 1;
		return get_result;
	}
	assert(writes);
	source_put_calls++;
	*held = put_result != 0;
	return put_result;
}

static void set_bit(unsigned int bit, unsigned long *value) { *value |= BIT(bit); }
static bool test_and_clear_bit(unsigned int bit, unsigned long *value)
{
	bool previous = *value & BIT(bit);

	*value &= ~BIT(bit);
	return previous;
}

#include "doorbell.inc"

static void reset(void)
{
	memset(registers, 0, sizeof(registers));
	md_src_lock_en = md_src_held = writes = source_get_calls = source_put_calls = 0;
	md_src_error = get_result = put_result = 0;
	ccif_kick_pending = ccif_tx_deferred = 0;
}

int main(void)
{
	for (unsigned int enabled = 0; enabled < 2; enabled++) {
		for (unsigned int mode = 0; mode < 6; mode++) {
			reset();
			md_src_lock_en = enabled;
			unsigned int initial = BIT(7) | BIT(5);
			memcpy(registers + CCIF_BUSY, &initial, sizeof(initial));
			assert(!ccif_publish_doorbell(registers, 5, mode));
			assert(source_get_calls == enabled && source_put_calls == enabled && !md_src_held);
			assert(writes == (mode == 2 ? 1U : mode == 5 ? 3U : 2U));
			assert(readl(registers + CCIF_TCHNUM) == 5);
			assert(readl(registers + CCIF_BUSY) ==
			       (mode == 2 ? initial : mode == 3 ? BIT(7) : mode >= 4 ? initial : BIT(5)));
			cases++;
		}
	}
	reset(); md_src_lock_en = 1; get_result = -ETIMEDOUT;
	assert(ccif_publish_doorbell(registers, 5, 0) == -ETIMEDOUT);
	assert(!writes && source_get_calls == 1 && !source_put_calls && md_src_held);
	get_result = 0;
	assert(ccif_publish_doorbell(registers, 5, 0) == -ETIMEDOUT && source_get_calls == 1 && !writes);
	cases++;
	reset(); md_src_lock_en = 1; put_result = -ETIMEDOUT;
	assert(ccif_publish_doorbell(registers, 5, 0) == -ETIMEDOUT);
	assert(writes == 2 && source_get_calls == 1 && source_put_calls == 1 && md_src_held);
	assert(ccif_publish_doorbell(registers, 5, 0) == -ETIMEDOUT && writes == 2);
	cases++;
	reset();
	assert(ccif_publish_doorbell(registers, 32, 0) == -EINVAL);
	assert(ccif_publish_doorbell(registers, 5, 6) == -EINVAL);
	assert(!writes && !source_get_calls && !source_put_calls);
	cases++;
	reset(); md_src_lock_en = 1; get_result = -EIO; ccif_kick_pending = BIT(5);
	ccif_deferred_kick(registers);
	assert(ccif_kick_pending == BIT(5) && !ccif_tx_deferred && !writes && source_get_calls == 1);
	cases++;
	printf("owned CCIF publication: %u actual-C cases passed\n", cases);
	return 0;
}
