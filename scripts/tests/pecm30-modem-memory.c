#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>

typedef uint32_t u32;
#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))
struct arm_smccc_res {
	unsigned long a0, a1, a2, a3;
};
static unsigned int calls, checks;
static int error_call, change_word;

static void query(unsigned long function, unsigned long offset,
		  unsigned long arg2, unsigned long arg3, unsigned long arg4,
		  unsigned long arg5, unsigned long arg6, unsigned long arg7,
		  struct arm_smccc_res *result)
{
	unsigned int index = calls % 128;

	assert(function == 0x82000261UL && calls < 256);
	assert(offset == 0x100 + (index % 4) * 0x100 + (index / 4) * 4);
	assert(!(arg2 | arg3 | arg4 | arg5 | arg6 | arg7));
	*result = (struct arm_smccc_res){.a0 = index * 13};
	if ((int)calls == error_call)
		result->a0 = UINT64_MAX;
	if (calls >= 128 && (int)index == change_word)
		result->a0++;
	calls++;
}
#define arm_smccc_smc query
#include "md-memory.inc"
#include "memory-serial.inc"

static void reset(void)
{
	calls = 0;
	error_call = -1;
	change_word = -1;
}

static void empty(const u32 *words)
{
	for (unsigned int index = 0; index < MT6853_MD_MPU_WORDS; index++)
		assert(words[index] == 0);
}

int main(void)
{
	u32 words[MT6853_MD_MPU_WORDS];
	const char * const rejected_serials[] = {
		"", "androidboot.serialno=another", "xandroidboot.serialno=PECM30TEST000001",
		"androidboot.serialno=PECM30TEST000001extra", "androidboot.serialno=PECM",
		"androidboot.serialno=PECM30TEST000001 oplusboot.serialno=another",
	};

	assert(target_serial("androidboot.serialno=PECM30TEST000001"));
	assert(target_serial(" \tother=1 oplusboot.serialno=PECM30TEST000001 \n"));
	assert(target_serial("androidboot.serialno=PECM30TEST000001 oplusboot.serialno=PECM30TEST000001"));
	for (unsigned int index = 0; index < ARRAY_SIZE(rejected_serials); index++)
		assert(!target_serial(rejected_serials[index]));
	reset();
	assert(mt6853_md_mpu_snapshot(words) == 0 && calls == 256);
	for (unsigned int index = 0; index < MT6853_MD_MPU_WORDS; index++)
		assert(words[index] == index * 13);
	checks++;
	for (unsigned int failed = 0; failed < 256; failed++) {
		reset();
		error_call = failed;
		memset(words, 0xa5, sizeof(words));
		assert(mt6853_md_mpu_snapshot(words) == -EPROTO && calls == failed + 1);
		empty(words);
		checks++;
	}
	for (unsigned int changed = 0; changed < MT6853_MD_MPU_WORDS; changed++) {
		reset();
		change_word = changed;
		memset(words, 0xa5, sizeof(words));
		assert(mt6853_md_mpu_snapshot(words) == -EAGAIN && calls == 256);
		empty(words);
		checks++;
	}
	printf("PASS archived EMI candidate: %u cases, fixed reads, unsupported from Linux\n", checks);
	printf("PASS memory module identity: 9 exact serial-token checks\n");
	return 0;
}
