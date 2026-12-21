#define MTK_SIP_KERNEL_CCCI_CONTROL 0xc2000505UL

struct arm_smccc_res {
	unsigned long a0, a1, a2, a3;
};

static bool source_request_allowed = true;
static bool source_acknowledged = true;
static bool source_release_allowed = true;
static unsigned long source_settle = 3;

static void arm_smccc_smc(unsigned long identifier, unsigned long request,
	unsigned long command, unsigned long value, unsigned long reserved0,
	unsigned long reserved1, unsigned long reserved2, unsigned long reserved3,
	struct arm_smccc_res *result)
{
	assert(identifier == MTK_SIP_KERNEL_CCCI_CONTROL && request == 5);
	assert(!reserved0 && !reserved1 && !reserved2 && !reserved3);
	assert(command <= 2 && (command || value <= 1));
	record('S', command, 0, 0, value);
	*result = (struct arm_smccc_res){ .a0 = (unsigned long)-16 };
	if (command == 2) {
		result->a0 = source_settle;
	} else if (!command && value && source_request_allowed) {
		spm.registers[0x430 / 4] |= BIT(0);
		if (source_acknowledged)
			spm.registers[0x430 / 4] |= BIT(4);
	} else if (!command && !value && source_release_allowed) {
		spm.registers[0x430 / 4] &= ~BIT(0);
	}
}

static void mdelay(unsigned int milliseconds)
{
	assert(milliseconds >= 1 && milliseconds <= 9);
	record('m', milliseconds, 0, 0, 0);
}
