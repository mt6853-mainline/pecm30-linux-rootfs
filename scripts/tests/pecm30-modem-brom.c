#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define MTK_SIP_KERNEL_CCCI_CONTROL 0xc2000505UL
#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))
struct arm_smccc_res {
	unsigned long a0, a1, a2, a3;
};
static struct arm_smccc_res replies[3];
static unsigned int calls, checks;

static void query(unsigned long function, unsigned long request,
		  unsigned long command, unsigned long arg3, unsigned long arg4,
		  unsigned long arg5, unsigned long arg6, unsigned long arg7,
		  struct arm_smccc_res *result)
{
	assert(function == 0xc2000505UL && request == 6);
	assert(calls < 3 && command == (calls == 1 ? 3 : 2));
	assert(!(arg3 | arg4 | arg5 | arg6 | arg7));
	*result = replies[calls++];
}
#define arm_smccc_smc query
#include "md-brom.inc"
#include "brom-serial.inc"

static void ready(void)
{
	calls = 0;
	replies[0] = (struct arm_smccc_res){1, 1, 1, 1};
	replies[1] = (struct arm_smccc_res){0, 1, 1, 1};
	replies[2] = replies[0];
}

static void set_word(struct arm_smccc_res *reply, unsigned int index, unsigned long value)
{
	switch (index) {
	case 0: reply->a0 = value; break;
	case 1: reply->a1 = value; break;
	case 2: reply->a2 = value; break;
	case 3: reply->a3 = value; break;
	default: assert(false);
	}
}

int main(void)
{
	struct mt6853_md_brom snapshot;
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

	ready();
	assert(mt6853_md_brom_snapshot(&snapshot) == 0 && snapshot.ready && calls == 3);
	checks++;
	for (unsigned int missing = 0; missing < 4; missing++) {
		ready();
		set_word(&replies[0], missing, 0);
		set_word(&replies[2], missing, 0);
		replies[1] = replies[2];
		replies[1].a0 = 1;
		assert(mt6853_md_brom_snapshot(&snapshot) == 0 && !snapshot.ready);
		checks++;
	}
	for (unsigned int position = 0; position < 4; position++) {
		ready();
		set_word(&replies[2], position, 0);
		assert(mt6853_md_brom_snapshot(&snapshot) == -EAGAIN && !snapshot.ready);
		checks++;
	}
	ready();
	replies[1].a0 = 1;
	assert(mt6853_md_brom_snapshot(&snapshot) == -EPROTO && !snapshot.ready);
	checks++;
	ready();
	replies[1].a1 = 0;
	assert(mt6853_md_brom_snapshot(&snapshot) == -EAGAIN && !snapshot.ready);
	checks++;
	for (unsigned int sample = 0; sample < 3; sample++) {
		ready();
		replies[sample].a0 = UINT64_MAX;
		assert(mt6853_md_brom_snapshot(&snapshot) == -EPROTO && !snapshot.ready);
		checks++;
	}
	ready();
	replies[1].a0 = 0xfffffff2;
	assert(mt6853_md_brom_snapshot(&snapshot) == -EPROTO && !snapshot.ready);
	checks++;
	printf("PASS BROM query helper: %u checks, fixed read-only SMC allowlist\n", checks);
	printf("PASS live module identity: 9 exact serial-token checks\n");
	return 0;
}
