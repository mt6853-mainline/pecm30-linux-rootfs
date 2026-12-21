#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define __iomem
#define BIT(bit) (1U << (bit))
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)

struct register_script {
	const void *address;
	unsigned int values[8];
	unsigned int length;
	unsigned int reads;
};

struct register_write {
	void *address;
	unsigned int value;
};

static unsigned int infra[0x1000 / sizeof(unsigned int)];
static unsigned int spm[0x1000 / sizeof(unsigned int)];
static unsigned int standalone;
static struct register_script scripts[3];
static struct register_write writes[8];
static unsigned int script_count, write_count, sleep_count, cases;

static unsigned int readl(const void *address)
{
	unsigned int value;

	for (unsigned int index = 0; index < script_count; index++) {
		struct register_script *script = &scripts[index];
		unsigned int position;

		if (script->address != address)
			continue;
		assert(script->length);
		position = script->reads++;
		if (position >= script->length)
			position = script->length - 1;
		return script->values[position];
	}
	memcpy(&value, address, sizeof(value));
	return value;
}

static void writel(unsigned int value, void *address)
{
	assert(write_count < sizeof(writes) / sizeof(writes[0]));
	writes[write_count++] = (struct register_write){address, value};
	memcpy(address, &value, sizeof(value));
}

static void usleep_range(unsigned int minimum, unsigned int maximum)
{
	assert(minimum == 1000 && maximum == 2000);
	sleep_count++;
}

#include "actual-power.inc"

static void reset(void)
{
	memset(infra, 0, sizeof(infra));
	memset(spm, 0, sizeof(spm));
	memset(scripts, 0, sizeof(scripts));
	memset(writes, 0, sizeof(writes));
	script_count = write_count = sleep_count = 0;
	spm[SPM_MD1_PWR_CON / 4] = 0xd;
	spm[SPM_MD_EXT_BUCK_ISO / 4] = 0x80;
}

static unsigned int acknowledgement(unsigned int subset)
{
	return ((subset & 1) ? BIT(2) : 0) |
	       ((subset & 2) ? BIT(12) : 0) |
	       ((subset & 4) ? BIT(20) : 0);
}

static void add_script(const void *address, unsigned int value)
{
	assert(script_count < sizeof(scripts) / sizeof(scripts[0]));
	scripts[script_count++] = (struct register_script){
		.address = address, .values = {value}, .length = 1,
	};
}

static void expect_write(unsigned int index, void *address, unsigned int value)
{
	assert(index < write_count);
	assert(writes[index].address == address && writes[index].value == value);
}

static void test_poll_subsets(void)
{
	for (unsigned int subset = 0; subset < 8; subset++) {
		for (unsigned int requested = 0; requested < 2; requested++) {
			bool expected = requested ? subset == 7 : subset == 0;

			reset();
			add_script(&standalone, acknowledgement(subset) | BIT(31));
			assert(poll_mask(&standalone, INFRA_MD_VDNR_MASK, requested, 4) == expected);
			assert(scripts[0].reads == (expected ? 1U : 4U));
			assert(sleep_count == (expected ? 0U : 4U));
			assert(!write_count);
			cases++;
		}
	}
}

static void test_delayed_acknowledgements(void)
{
	reset();
	add_script(&standalone, 0);
	scripts[0].length = 4;
	scripts[0].values[1] = BIT(2);
	scripts[0].values[2] = BIT(2) | BIT(12);
	scripts[0].values[3] = INFRA_MD_VDNR_MASK;
	assert(poll_mask(&standalone, INFRA_MD_VDNR_MASK, true, 4));
	assert(scripts[0].reads == 4 && sleep_count == 3);
	cases++;

	reset();
	add_script(&standalone, INFRA_MD_VDNR_MASK);
	scripts[0].length = 3;
	scripts[0].values[1] = BIT(20);
	scripts[0].values[2] = BIT(31);
	assert(poll_mask(&standalone, INFRA_MD_VDNR_MASK, false, 3));
	assert(scripts[0].reads == 3 && sleep_count == 2);
	cases++;

	reset();
	add_script(&standalone, INFRA_MD_VDNR_MASK);
	assert(!poll_mask(&standalone, INFRA_MD_VDNR_MASK, true, 0));
	assert(!scripts[0].reads && !sleep_count);
	cases++;
}

static void test_power_off_partial_vdnr(void)
{
	for (unsigned int subset = 0; subset < 7; subset++) {
		reset();
		add_script((char *)infra + INFRA_MD_PROT_STA, INFRA_MD_PROT_MASK);
		add_script((char *)infra + INFRA_MD_VDNR_STA, acknowledgement(subset));
		assert(!md1_power_off(spm, infra));
		assert(write_count == 2);
		expect_write(0, (char *)infra + INFRA_MD_PROT_SET, INFRA_MD_PROT_MASK);
		expect_write(1, (char *)infra + INFRA_MD_VDNR_SET, INFRA_MD_VDNR_MASK);
		assert(spm[SPM_MD1_PWR_CON / 4] == 0xd);
		assert(spm[SPM_MD_EXT_BUCK_ISO / 4] == 0x80);
		assert(scripts[1].reads == 1000 && sleep_count == 1000);
		cases++;
	}
}

static void test_power_off_other_failures(void)
{
	reset();
	add_script((char *)infra + INFRA_MD_PROT_STA, 0);
	assert(!md1_power_off(spm, infra));
	assert(write_count == 1 && sleep_count == 1000);
	assert(spm[SPM_MD1_PWR_CON / 4] == 0xd);
	cases++;

	reset();
	add_script((char *)infra + INFRA_MD_PROT_STA, INFRA_MD_PROT_MASK);
	add_script((char *)infra + INFRA_MD_VDNR_STA, INFRA_MD_VDNR_MASK);
	add_script((char *)spm + SPM_PWR_STATUS, BIT(0));
	assert(!md1_power_off(spm, infra));
	assert(write_count == 3 && sleep_count == 1000);
	expect_write(2, (char *)spm + SPM_MD1_PWR_CON, 9);
	assert(spm[SPM_MD_EXT_BUCK_ISO / 4] == 0x80);
	assert(spm[SPM_MD1_PWR_CON / 4] & BIT(0));
	cases++;
}

static void test_power_off_success(void)
{
	reset();
	add_script((char *)infra + INFRA_MD_PROT_STA, INFRA_MD_PROT_MASK | BIT(31));
	add_script((char *)infra + INFRA_MD_VDNR_STA, BIT(2));
	scripts[1].length = 2;
	scripts[1].values[1] = INFRA_MD_VDNR_MASK | BIT(31);
	add_script((char *)spm + SPM_PWR_STATUS, BIT(0));
	scripts[2].length = 2;
	scripts[2].values[1] = BIT(5);
	assert(md1_power_off(spm, infra));
	assert(write_count == 6 && sleep_count == 2);
	expect_write(0, (char *)infra + INFRA_MD_PROT_SET, INFRA_MD_PROT_MASK);
	expect_write(1, (char *)infra + INFRA_MD_VDNR_SET, INFRA_MD_VDNR_MASK);
	expect_write(2, (char *)spm + SPM_MD1_PWR_CON, 9);
	expect_write(3, (char *)spm + SPM_MD_EXT_BUCK_ISO, 0x81);
	expect_write(4, (char *)spm + SPM_MD_EXT_BUCK_ISO, 0x83);
	expect_write(5, (char *)spm + SPM_MD1_PWR_CON, 8);
	cases++;
}

int main(void)
{
	test_poll_subsets();
	test_delayed_acknowledgements();
	test_power_off_partial_vdnr();
	test_power_off_other_failures();
	test_power_off_success();
	printf("MD power-off: %u actual-C cases passed\n", cases);
	return 0;
}
