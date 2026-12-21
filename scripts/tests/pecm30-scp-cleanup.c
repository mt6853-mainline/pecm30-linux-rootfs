#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define __iomem
#define __exit
#define pr_err(...) do { } while (0)

static void *sram, *cfg, *clk, *core0, *core1, *mbox0, *infra, *spm, *topck, *syson;
static void *sec, *btrk, *dram, *stage_mem;
static unsigned int dram_len, dram_size = 0x13cd;
static unsigned long dram_addr = 0x97d00000, stage_addr = 0x97b00000, stage_size = 0x2013cd;
static unsigned int maps, unmaps, fail_at;
static bool live[14];
static unsigned long physical[14], lengths[14];

static void scp_pwr_unmap(void);

static void *ioremap(unsigned long address, unsigned long length)
{
	unsigned int index = maps++;

	assert(index < 14 && !live[index]);
	physical[index] = address;
	lengths[index] = length;
	if (fail_at == index + 1)
		return NULL;
	live[index] = true;
	return (void *)(uintptr_t)((index + 1) * 4096);
}

static void iounmap(void *address)
{
	unsigned int index;

	if (!address)
		return;
	index = (uintptr_t)address / 4096 - 1;
	assert(index < 14 && live[index]);
	live[index] = false;
	unmaps++;
}

#include "actual-cleanup.inc"

static void all_released(void)
{
	void *pointers[] = {sram, cfg, clk, core0, core1, mbox0, infra, spm, topck, syson, sec, btrk, dram, stage_mem};

	for (unsigned int index = 0; index < 14; index++) {
		assert(!pointers[index]);
		assert(!live[index]);
	}
}

int main(void)
{
	unsigned int cases = 0;

	for (unsigned int failure = 0; failure <= 14; failure++) {
		unsigned int before;

		maps = unmaps = 0;
		fail_at = failure;
		memset(live, 0, sizeof(live));
		assert(actual_map_regions() == (failure ? -ENOMEM : 0));
		assert(maps == 14);
		assert(physical[13] == stage_addr && lengths[13] == stage_size);
		assert(physical[4] == SCP_CORE1_BASE);
		if (!failure)
			scp_pwr_exit();
		all_released();
		assert(unmaps == (failure ? 13U : 14U));
		before = unmaps;
		scp_pwr_unmap();
		scp_pwr_exit();
		all_released();
		assert(unmaps == before);
		cases++;
	}
	for (unsigned int size = 0; size < 3; size++) {
		dram_size = size == 0 ? 0 : size == 1 ? 1 : 0x5001;
		maps = unmaps = fail_at = 0;
		assert(!actual_map_regions());
		assert(dram_len == (size == 2 ? 0xa800U : 0x4000U));
		assert(lengths[12] == dram_len);
		scp_pwr_unmap();
		all_released();
		cases++;
	}
	printf("actual SCP map/unmap: %u cases passed; all 14 mappings accounted, no MMIO\n", cases);
	return 0;
}
