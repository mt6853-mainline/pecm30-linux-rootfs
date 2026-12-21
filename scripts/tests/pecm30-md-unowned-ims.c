#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define __iomem
#define ALIGN(value, alignment) (((value) + (alignment) - 1) & ~((alignment) - 1))
typedef uint32_t u32;

static unsigned char memory[65536 + 32];
static unsigned long ims_rx_unowned_frames, ims_rx_unowned_bytes;
static unsigned int ims_rx_last_channel, barriers;

static u32 readl(const void *address)
{
	u32 value;
	memcpy(&value, address, sizeof(value));
	return value;
}

static void writel(u32 value, void *address)
{
	memcpy(address, &value, sizeof(value));
}

static u32 ccif_queue_offset(unsigned int queue)
{
	assert(queue == 6);
	return 0;
}

static void fs_ring_copy(void *ring, u32 length, u32 position, void *destination, u32 count)
{
	u32 first = count < length - position ? count : length - position;

	assert(position < length && count <= length);
	memcpy(destination, ring + position, first);
	memcpy(destination + first, ring, count - first);
}

static void mb(void)
{
	barriers++;
}

#include "actual-ims.inc"

static void reset(void)
{
	memset(memory, 0, sizeof(memory));
	writel(65536, memory + 16);
	ims_rx_unowned_frames = ims_rx_unowned_bytes = 0;
	ims_rx_last_channel = barriers = 0;
}

static void put_frame(u32 position, u32 channel)
{
	u32 packet[] = { RINGBUF_HDR_MAGIC, 20, 0, 20, 0x80000000U | channel,
		0, 7, 0, RINGBUF_TAIL_MAGIC, RINGBUF_TAIL_MAGIC };

	for (unsigned int word = 0; word < sizeof(packet) / sizeof(packet[0]); word++)
		writel(packet[word], memory + 32 + (position + word * 4) % 65536);
}

int main(void)
{
	static const u32 captured[] = {
		0xaabbaabb, 20, 0, 20, 0x80000039, 0, 7, 0, 0xccddeeff, 0xccddeeff,
		0xaabbaabb, 28, 0, 28, 0x8000003b, 0, 3, 0, 0, 0, 0xccddeeff, 0xccddeeff,
	};
	static const u32 channels[] = { 53, 55, 57, 59, 102 };
	unsigned int cases = 0;

	reset();
	memcpy(memory + 32, captured, sizeof(captured));
	writel(sizeof(captured), memory + 12);
	assert(!handle_unowned_ims_queue(memory));
	assert(readl(memory + 8) == 88 && ims_rx_unowned_frames == 2);
	assert(ims_rx_unowned_bytes == 16 && ims_rx_last_channel == 59 && barriers == 2);
	cases++;
	for (unsigned int index = 0; index < sizeof(channels) / sizeof(channels[0]); index++) {
		reset(); put_frame(0, channels[index]); writel(40, memory + 12);
		assert(!handle_unowned_ims_queue(memory) && readl(memory + 8) == 40);
		assert(ims_rx_unowned_frames == 1 && ims_rx_unowned_bytes == 4);
		cases++;
	}
	for (unsigned int mode = 0; mode < 10; mode++) {
		reset(); put_frame(0, 57); writel(40, memory + 12);
		switch (mode) {
		case 0: writel(0, memory + 32); break;
		case 1: writel(15, memory + 36); break;
		case 2: writel(UINT32_MAX, memory + 36); break;
		case 3: writel(19, memory + 44); break;
		case 4: writel(0, memory + 32 + 32); break;
		case 5: writel(0, memory + 32 + 36); break;
		case 6: writel(10, memory + 48); break;
		case 7: writel(0, memory + 16); break;
		case 8: writel(65536, memory + 12); break;
		case 9: writel(1, memory + 8); break;
		}
		assert(handle_unowned_ims_queue(memory) < 0 && !ims_rx_unowned_frames && !barriers);
		assert(readl(memory + 8) == (mode == 9 ? 1 : 0));
		cases++;
	}
	reset(); put_frame(0, 57); writel(32, memory + 12);
	assert(!handle_unowned_ims_queue(memory) && !readl(memory + 8) && !ims_rx_unowned_frames);
	cases++;
	reset(); put_frame(65520, 59); writel(65520, memory + 8); writel(24, memory + 12);
	assert(!handle_unowned_ims_queue(memory) && readl(memory + 8) == 24 && ims_rx_unowned_frames == 1);
	cases++;
	reset();
	for (unsigned int index = 0; index < 17; index++)
		put_frame(index * 40, 53);
	writel(17 * 40, memory + 12);
	assert(!handle_unowned_ims_queue(memory) && readl(memory + 8) == 16 * 40 && ims_rx_unowned_frames == 16);
	assert(!handle_unowned_ims_queue(memory) && readl(memory + 8) == 17 * 40 && ims_rx_unowned_frames == 17);
	cases++;
	reset(); put_frame(0, 57); put_frame(40, 34); writel(80, memory + 12);
	assert(handle_unowned_ims_queue(memory) == -EOPNOTSUPP);
	assert(readl(memory + 8) == 40 && ims_rx_unowned_frames == 1);
	cases++;
	printf("actual unowned-IMS receiver: %u cases passed\n", cases);
	return 0;
}
