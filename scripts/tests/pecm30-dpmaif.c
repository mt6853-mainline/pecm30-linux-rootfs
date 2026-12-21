#include <assert.h>
#include <arpa/inet.h>
#include <endian.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint32_t __le32;
typedef uint64_t dma_addr_t;

#define __iomem
#define U32_MAX UINT32_MAX
#define BIT(bit) (1U << (bit))
#define GENMASK(high, low) ((UINT32_MAX >> (31 - (high))) & (UINT32_MAX << (low)))
#define FIELD_PREP(mask, value) (((u32)(value) << __builtin_ctz(mask)) & (mask))
#define FIELD_GET(mask, value) (((value) & (mask)) >> __builtin_ctz(mask))
#define cpu_to_le32(value) htole32(value)
#define le32_to_cpu(value) le32toh(value)
#define lower_32_bits(value) ((u32)(value))
#define upper_32_bits(value) ((u32)((u64)(value) >> 32))
#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))
#define dma_wmb() ((void)0)
#define dma_rmb() ((void)0)
#define GFP_KERNEL 0
#define NET_IP_ALIGN 2
#define ETH_P_IP 0x800
#define CHECKSUM_NONE 0
#define DMA_FROM_DEVICE 1
#define DMA_TO_DEVICE 2
#define min_t(type, left, right) ((type)(left) < (type)(right) ? (type)(left) : (type)(right))
#define udelay(delay) assert((delay) == 1)
#define WRITE_ONCE(destination, value) ((destination) = (value))

#include "format.inc"
#include "pecm30-dpmaif-regs.h"

static u32 ao[1024], pd[1024], md_misc[1024], infra[1024], infra_mem[1024];
static u32 commands, fail_command, writes, checks;
static bool idle_failure;
#ifdef PECM30_TEST_IMS_PARK
static unsigned int reset_count, clocks_disabled;
static bool block_protection, lose_protection;
#endif

static u32 readl(const void *address)
{
	u32 result;

	memcpy(&result, address, sizeof(result));
	return result;
}

static bool address_is(const void *address, const u32 *base, unsigned int offset)
{
	return address == (const char *)base + offset;
}

static void writel(u32 value, void *address)
{
	u32 *destination = address;

	assert(!((uintptr_t)address & 3));
	writes++;
#ifdef PECM30_TEST_IMS_PARK
	if (address == infra_mem && block_protection)
		return;
	if (address_is(address, infra, 0x154) && lose_protection)
		infra_mem[0] |= BIT(10);
#endif
	if (address_is(address, infra, 0x140)) {
#ifdef PECM30_TEST_IMS_PARK
		reset_count++;
#endif
		memset(ao, 0, sizeof(ao));
	} else if (address_is(address, infra, 0x150)) {
		memset(pd, 0, sizeof(pd));
		memset(md_misc, 0, sizeof(md_misc));
		pd[(0x100 + DPMAIF_PD_DL_DBG_STA1) / 4] = BIT(25);
		pd[DPMAIF_PD_UL_DBG_STA2 / 4] = BIT(26);
		pd[(0x100 + DPMAIF_PD_DL_DBG_STA7) / 4] = BIT(16) | BIT(0);
		pd[(0x100 + 0x258) / 4] = BIT(0);
	}
	if (address_is(address, ao, NRL2_DPMAIF_AO_UL_AP_L2TIMSR0))
		ao[NRL2_DPMAIF_AO_UL_AP_L2TIMR0 / 4] |= value;
	if (address_is(address, ao, NRL2_DPMAIF_AO_UL_AP_L2TIMCR0))
		ao[NRL2_DPMAIF_AO_UL_AP_L2TIMR0 / 4] &= ~value;
	if (address_is(address, ao, NRL2_DPMAIF_AO_UL_APDL_L2TIMSR0))
		ao[NRL2_DPMAIF_AO_UL_APDL_L2TIMR0 / 4] |= value;
	if (address_is(address, ao, NRL2_DPMAIF_AO_UL_APDL_L2TIMCR0))
		ao[NRL2_DPMAIF_AO_UL_APDL_L2TIMR0 / 4] &= ~value;
	if (address_is(address, pd, 0x100 + DPMAIF_PD_DL_BAT_INIT) ||
	    address_is(address, pd, 0x100 + DPMAIF_PD_DL_PIT_INIT) ||
	    address_is(address, pd, 0x100 + DPMAIF_PD_DL_BAT_ADD) ||
	    address_is(address, pd, 0x100 + DPMAIF_PD_DL_PIT_ADD) ||
	    address_is(address, pd, DPMAIF_ULQ_ADD_DESC_CH_n(0))) {
		assert(value & BIT(31));
		commands++;
		if (commands != fail_command)
			value &= ~BIT(31);
		if (address_is(address, pd, 0x100 + DPMAIF_PD_DL_PIT_INIT) && commands != fail_command) {
			if (value & BIT(0)) {
				ao[(0x400 + DPMAIF_AO_DL_PIT_STA0) / 4] = pd[(0x100 + DPMAIF_PD_DL_PIT_INIT_CON0) / 4];
				ao[(0x400 + DPMAIF_AO_DL_PIT_STA1) / 4] = pd[(0x100 + DPMAIF_PD_DL_PIT_INIT_CON1) / 4];
				ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = pd[(0x100 + DPMAIF_PD_DL_PIT_INIT_CON2) / 4];
			}
			ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] = pd[(0x100 + DPMAIF_PD_DL_PIT_INIT_CON3) / 4];
			if (idle_failure)
				pd[(0x100 + DPMAIF_PD_DL_DBG_STA1) / 4] = 0;
		}
	}
	*destination = value;
}

#define readl_poll_timeout(address, value, condition, delay, timeout) ({ \
	int poll_result = -ETIMEDOUT; \
	assert((delay) == 1 && (timeout) == 10000); \
	for (unsigned int attempt = 0; attempt < 3; attempt++) { \
		(value) = readl(address); \
		if (condition) { poll_result = 0; break; } \
	} \
	poll_result; \
})

#include "hw.inc"
#include "guard.inc"

#ifdef PECM30_TEST_IMS_LHIF
#include "ims-rx.inc"
#ifdef PECM30_TEST_IMS_PREFIX
#include "pecm30-ims-ra-prefix.h"
#include "pecm30-ims-ra-slot.h"
static bool ims_slaac;
static unsigned int ra_delivered;
static int ra_result;
static u8 ra_expected[104];
static u32 ra_length = 96;
#define ETH_P_IPV6 0x86dd
#define NET_RX_SUCCESS 0
#endif
struct net { struct { u32 inum; } ns; };
static struct net init_net = { .ns = { .inum = 1 } };
static bool ims_only;
static bool mapping_available;
static unsigned int mapping_puts;
struct kernel_param { int unused; };
#define ALIGN(value, alignment) (((value) + (alignment) - 1) & ~((alignment) - 1))
#define NETREG_REGISTERED 1
#define dev_net(device) ((device)->network)
#define net_eq(first, second) ((first) == (second))
#define skb_queue_empty(queue) (!(queue)->head)
#define symbol_get(name) (mapping_available ? dpmaif_remap_queue : NULL)
#define symbol_put(name) (mapping_puts++)
#define sysfs_emit(buffer, ...) snprintf(buffer, 256, __VA_ARGS__)
#endif

struct net_device {
#ifdef PECM30_TEST_IMS_LHIF
	struct net *network;
	bool netns_immutable;
	bool down;
	unsigned int reg_state;
	int ifindex;
#endif
	struct {
		u64 rx_packets, rx_bytes, rx_dropped;
		u64 tx_packets, tx_bytes;
	} stats;
};
struct device { unsigned int unused; };
struct platform_device { struct device dev; };
struct mutex {};
struct sk_buff {
	u8 *storage;
	u8 *data;
	u32 capacity;
	u32 len;
	struct sk_buff *next;
	struct net_device *dev;
	u16 protocol;
	unsigned int ip_summed;
};
struct sk_buff_head { struct sk_buff *head; };
static unsigned int packets_allocated, packets_freed, packets_delivered, maps, unmaps;
static dma_addr_t next_mapping = 0x90000000;

static struct sk_buff *alloc_skb(u32 capacity, int flags)
{
	struct sk_buff *packet = calloc(1, sizeof(*packet));

	assert(flags == GFP_KERNEL && packet);
	packet->storage = malloc(capacity);
	assert(packet->storage);
	packet->data = packet->storage;
	packet->capacity = capacity;
	packets_allocated++;
	return packet;
}

static void skb_reserve(struct sk_buff *packet, u32 count)
{
	assert(count <= packet->capacity);
	packet->data += count;
	packet->capacity -= count;
}

static u32 skb_tailroom(struct sk_buff *packet)
{
	return packet->capacity - packet->len;
}

static void skb_put_data(struct sk_buff *packet, const void *data, u32 length)
{
	assert(length <= skb_tailroom(packet));
	memcpy(packet->data + packet->len, data, length);
	packet->len += length;
}

static void dev_kfree_skb(struct sk_buff *packet)
{
	if (!packet)
		return;
	free(packet->storage);
	free(packet);
	packets_freed++;
}

static struct sk_buff *skb_dequeue(struct sk_buff_head *queue)
{
	struct sk_buff *packet = queue->head;

	if (packet)
		queue->head = packet->next;
	return packet;
}

static void skb_queue_head(struct sk_buff_head *queue, struct sk_buff *packet)
{
	packet->next = queue->head;
	queue->head = packet;
}

static void skb_queue_purge(struct sk_buff_head *queue)
{
	struct sk_buff *packet;

	while ((packet = skb_dequeue(queue)))
		dev_kfree_skb(packet);
}

static dma_addr_t dma_map_single(struct device *device, void *data, u32 length, int direction)
{
	(void)device;
	assert(data && length && direction == DMA_TO_DEVICE);
	maps++;
	next_mapping += 0x1000;
	return next_mapping;
}

static bool dma_mapping_error(struct device *device, dma_addr_t address)
{
	(void)device;
	return !address;
}

static void dma_unmap_single(struct device *device, dma_addr_t address, u32 length, int direction)
{
	(void)device;
	assert(address >= 0x90000000 && length && direction == DMA_TO_DEVICE);
	unmaps++;
	assert(unmaps <= maps);
}

static void dma_sync_single_for_cpu(struct device *device, dma_addr_t address, u32 length, int direction)
{
	(void)device;
	assert(address && length && direction == DMA_FROM_DEVICE);
}

#define dma_sync_single_for_device dma_sync_single_for_cpu
#ifdef PECM30_TEST_IMS_LHIF
#define netif_running(netdev) ((netdev) != NULL && !(netdev)->down)
#else
#define netif_running(netdev) ((netdev) != NULL)
#endif
#define skb_reset_network_header(packet) ((void)(packet))
static u64 test_time = 100;
#define ktime_get_boottime_ns() test_time

static int netif_rx(struct sk_buff *packet)
{
#ifdef PECM30_TEST_IMS_PREFIX
	if (packet->protocol == htons(ETH_P_IPV6)) {
		assert(packet->dev && packet->len == ra_length);
		assert(!memcmp(packet->data, ra_expected, packet->len));
		ra_delivered++;
		dev_kfree_skb(packet);
		return ra_result;
	}
#endif
	assert(packet->dev && packet->protocol == htons(ETH_P_IP));
	assert(packet->len == 44 && packet->data[20] == 0);
	packets_delivered++;
	dev_kfree_skb(packet);
	return 0;
}
struct dpmaif_buffer {
	void *allocation;
	void *data;
	dma_addr_t address;
	bool consumed;
};
struct dpmaif_bat_queue {
	struct pecm30_dpmaif_bat *ring;
	dma_addr_t address;
	struct dpmaif_buffer **buffers;
	u32 size;
	u32 write_index;
	u32 release_index;
};
struct dpmaif_tx_slot {
	struct sk_buff *packet;
	dma_addr_t address;
	u32 length;
};
struct dpmaif_tx_queue {
	struct pecm30_dpmaif_drb *ring;
	dma_addr_t address;
	struct dpmaif_tx_slot *slots;
	u32 write_index;
	u32 release_index;
};
struct dpmaif_device {
#ifdef PECM30_TEST_IMS_LHIF
	struct net *ims_net;
	u32 tx_queue, mapping_generation;
#ifdef PECM30_TEST_IMS_PREFIX
	u32 rx_generation;
	struct pecm30_ims_ra_slot ra;
#endif
	bool ims_held;
#ifdef PECM30_TEST_IMS_PARK
	u32 park_stage;
	bool clocks_stopped;
	unsigned int clocks[2];
#endif
#endif
	struct platform_device *platform;
	struct net_device *netdev;
	struct pecm30_dpmaif_hw hw;
	bool hardware_touched;
	bool irq_enabled;
	bool pinned;
	unsigned int irq;
	int lock;
	int guard_lock;
	struct pecm30_dpmaif_guard guard;
	struct sk_buff_head pending;
	struct dpmaif_bat_queue bat[2];
	struct dpmaif_tx_queue tx[4];
	struct pecm30_dpmaif_pit *pit;
	u32 pit_read;
	u16 pit_sequence;
	u64 pit_wait_started;
	u32 dummy_count;
	bool dummy_reload;
	struct sk_buff *rx_packet;
	u8 rx_channel;
	bool rx_drop;
	bool rx_message;
};
static bool probe, running, faulted;
static bool lhif_mapping;
static struct dpmaif_device *dpmaif;
static int control_lock;
static int last_error;
static unsigned int module_puts;
static unsigned int netif;
static unsigned long rx_bytes, rx_fragments, rx_packets, rx_dropped, rx_dummies;
static unsigned long tx_packets, tx_bytes, tx_reclaimed;

#define netif_carrier_off(netdev) ((void)(netdev))
#define spin_lock_bh(lock) ((void)(lock))
#define spin_unlock_bh(lock) ((void)(lock))
#define disable_irq(irq) ((void)(irq))
#define dev_err(device, ...) ((void)(device), (void)snprintf(NULL, 0, __VA_ARGS__))
#ifdef PECM30_TEST_IMS_NDOPT
static char last_info[256];
#define dev_info(device, ...) ((void)(device), (void)snprintf(last_info, sizeof(last_info), __VA_ARGS__))
#else
#define dev_info(device, ...) ((void)(device), (void)snprintf(NULL, 0, __VA_ARGS__))
#endif
#define THIS_MODULE NULL
#define module_put(module) (module_puts++)
#define READ_ONCE(value) (value)
#define mutex_lock(lock) ((void)(lock))
#define mutex_unlock(lock) ((void)(lock))

#ifdef PECM30_TEST_IMS_PARK
static void clk_disable_unprepare(unsigned int clock)
{
	assert(!reset_count && clocks_disabled < 2 && clock == clocks_disabled);
	clocks_disabled++;
}
#endif

#include "driver.inc"

static struct pecm30_dpmaif_hw hardware(void)
{
	memset(ao, 0, sizeof(ao));
	memset(pd, 0, sizeof(pd));
	memset(md_misc, 0, sizeof(md_misc));
	memset(infra, 0, sizeof(infra));
	memset(infra_mem, 0, sizeof(infra_mem));
	pd[(0x100 + DPMAIF_PD_DL_DBG_STA1) / 4] = BIT(25);
	pd[DPMAIF_PD_UL_DBG_STA2 / 4] = BIT(26);
	pd[(0x100 + DPMAIF_PD_DL_DBG_STA7) / 4] = BIT(16) | BIT(0);
	pd[(0x100 + 0x258) / 4] = BIT(0);
	md_misc[NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT / 4] = 0x4000008f;
	commands = 0;
	fail_command = 0;
	writes = 0;
	idle_failure = false;
	return (struct pecm30_dpmaif_hw) {ao, pd, md_misc, infra, infra_mem};
}

static int start_hardware(struct pecm30_dpmaif_hw *hw)
{
	const dma_addr_t transmit[] = {0x1281000000, 0x1281010000, 0x1281020000, 0x1281030000};

	return dpmaif_hw_start(hw, 0x1282000000, 0x1283000000, 0x1284000000, transmit);
}

static void check_registers(void)
{
	struct pecm30_dpmaif_hw hw = hardware();
	const u32 remap[] = {0xe300e1, 0xe700e5, 0xeb00e9, 0xef00ed,
		0xf300f1, 0xf700f5, 0xfb00f9, 0xff00fd};
	u32 successful_commands;

	assert(!start_hardware(&hw));
	assert(md_misc[NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT / 4] == 0x4000008f);
	assert((ao[(0x400 + DPMAIF_AO_DL_PKTINFO_CON2) / 4] >> 24) == 124);
	assert(((ao[(0x400 + DPMAIF_AO_DL_PKTINFO_CON2) / 4] >> 8) & 0x1ff) == 13);
	assert(((ao[(0x400 + DPMAIF_AO_DL_RDY_CHK_FRG_THRES) / 4] >> 8) & 0xff) == 15);
	assert(ao[(0x400 + DPMAIF_AO_DL_PIT_STA1) / 4] == 0x12004000);
	assert(ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] == 0x4000001);
	assert(ao[NRL2_DPMAIF_AO_UL_CHNL_ARB0 / 4] == 0xf0f);
	assert(ao[DPMAIF_UL_DRBSIZE_ADDRH_n(3) / 4] == 0x12001000);
	assert(ao[DPMAIF_ULQSAR_n(3) / 4] == 0x81030000);
	assert(ao[(0x800 + NRL2_DPMAIF_MISC_AO_REMAP_DOMAIN) / 4] == 0x101);
	for (unsigned int index = 0; index < ARRAY_SIZE(remap); index++)
		assert(ao[(0x800 + NRL2_DPMAIF_MISC_AO_REMAP_BANK0_MAPA + index * 4) / 4] == remap[index]);
	successful_commands = commands;
	dpmaif_hw_unmask(&hw);
	assert(!(ao[NRL2_DPMAIF_AO_UL_AP_L2TIMR0 / 4] & AP_UL_L2INTR_En_Msk));
	assert(!(ao[NRL2_DPMAIF_AO_UL_APDL_L2TIMR0 / 4] & AP_DL_L2INTR_En_Msk));
	assert(dpmaif_hw_reload_dummy(&hw, 128) == 128);
	assert((ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] >> 16) == 1152);
	assert(!dpmaif_hw_stop(&hw));
	for (unsigned int failure = 1; failure <= successful_commands; failure++) {
		hw = hardware();
		fail_command = failure;
		assert(start_hardware(&hw) == -ETIMEDOUT);
		assert(commands == failure);
		checks++;
	}
	for (unsigned int failure = 1; failure <= 3; failure++) {
		hw = hardware();
		assert(!start_hardware(&hw));
		fail_command = commands + failure;
		assert(dpmaif_hw_stop(&hw) == -ETIMEDOUT);
		checks++;
	}
}

static void check_dma_retention(void)
{
	struct dpmaif_device device = { .hw = hardware(), .hardware_touched = true,
		.pinned = true, .irq_enabled = true };

	assert(!start_hardware(&device.hw));
	running = true;
	probe = true;
	faulted = false;
	module_puts = 0;
	idle_failure = true;
	assert(dpmaif_stop_locked(&device) == -ETIMEDOUT);
	assert(device.hardware_touched && device.pinned && !device.irq_enabled);
	assert(faulted && last_error == -ETIMEDOUT && module_puts == 0 && !probe);
	idle_failure = false;
	pd[(0x100 + DPMAIF_PD_DL_DBG_STA1) / 4] = BIT(25);
	assert(!dpmaif_stop_locked(&device));
	assert(!device.pinned && !device.hardware_touched && !running && module_puts == 1);
	checks += 2;
}

static void check_bat_reorder(void)
{
	struct dpmaif_device device = { .hw = hardware() };
	struct dpmaif_bat_queue *queue = &device.bat[0];

	queue->ring = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->ring));
	queue->buffers = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->buffers));
	queue->write_index = PECM30_DPMAIF_BAT_ENTRIES - 1;
	queue->size = 1664;
	for (unsigned int index = 0; index < PECM30_DPMAIF_BAT_ENTRIES - 1; index++) {
		queue->buffers[index] = calloc(1, sizeof(**queue->buffers));
		queue->buffers[index]->address = 0x88000000 + index * 2048;
	}
	for (unsigned int pass = 0; pass < 4; pass++) {
		for (unsigned int pair = 0; pair < 4000; pair++) {
			u32 first = queue->release_index;
			u32 second = (first + 1) % PECM30_DPMAIF_BAT_ENTRIES;
			u32 previous_commands = commands;

			queue->buffers[second]->consumed = true;
			assert(!dpmaif_refill_bat(&device, 0));
			assert(commands == previous_commands);
			queue->buffers[first]->consumed = true;
			assert(!dpmaif_refill_bat(&device, 0));
			assert(commands == previous_commands + 1);
			assert(queue->release_index == (second + 1) % PECM30_DPMAIF_BAT_ENTRIES);
			assert(!queue->buffers[queue->write_index]);
			checks++;
		}
	}
	for (unsigned int index = 0; index < PECM30_DPMAIF_BAT_ENTRIES; index++)
		free(queue->buffers[index]);
	free(queue->buffers);
	free(queue->ring);
}

static void put_packet_u32(u8 *bytes, u32 value)
{
	bytes[0] = value >> 24;
	bytes[1] = value >> 16;
	bytes[2] = value >> 8;
	bytes[3] = value;
}

static void packet_bytes(u8 bytes[44], bool reply, unsigned int sequence)
{
	memset(bytes, 0, 44);
	bytes[0] = 0x45;
	bytes[3] = 44;
	bytes[6] = 0x40;
	bytes[9] = 1;
	put_packet_u32(bytes + 12, reply ? 0x01010101 : 0x0a000001);
	put_packet_u32(bytes + 16, reply ? 0x0a000001 : 0x01010101);
	bytes[20] = reply ? 0 : 8;
	bytes[24] = PECM30_DPMAIF_PROBE_ID >> 8;
	bytes[25] = PECM30_DPMAIF_PROBE_ID & 255;
	bytes[27] = sequence;
}

static void check_guard(void)
{
	struct pecm30_dpmaif_guard guard = { .source = 0x0a000001, .target = 0x01010101 };
	u8 request[44], reply[44];

	packet_bytes(request, false, 1);
	assert(!dpmaif_probe_tx(&guard, request, sizeof(request), 1));
	assert(!dpmaif_probe_arm(&guard, 100));
	assert(dpmaif_probe_arm(&guard, 100) == -EPERM);
	for (unsigned int sequence = 1; sequence <= 3; sequence++) {
		packet_bytes(request, false, sequence);
		packet_bytes(reply, true, sequence);
		assert(!dpmaif_probe_rx(&guard, reply, sizeof(reply), 101));
		assert(dpmaif_probe_tx(&guard, request, sizeof(request), 101));
		assert(!dpmaif_probe_tx(&guard, request, sizeof(request), 101));
		assert(dpmaif_probe_rx(&guard, reply, sizeof(reply), 101));
		assert(!dpmaif_probe_rx(&guard, reply, sizeof(reply), 101));
	}
	assert(guard.tx_bytes == 132 && guard.tx_sequences == 7 && guard.rx_sequences == 7);
	packet_bytes(request, false, 4);
	assert(!dpmaif_probe_tx(&guard, request, sizeof(request), 101));
	for (unsigned int position = 0; position < 28; position++) {
		for (unsigned int value = 0; value < 256; value++) {
			struct pecm30_dpmaif_guard sample = { .source = 0x0a000001, .target = 0x01010101 };
			bool valid_position = position == 1 || position == 4 || position == 5 ||
				position == 8 || position == 10 || position == 11 ||
				position == 22 || position == 23;

			assert(!dpmaif_probe_arm(&sample, 0));
			packet_bytes(request, false, 1);
			u8 previous = request[position];
			request[position] = value;
			bool accepted = dpmaif_probe_tx(&sample, request, sizeof(request), 1);
			if (accepted)
				assert(valid_position || value == previous ||
				       (position == 6 && value == 0) ||
				       (position == 27 && value >= 1 && value <= 3));
			checks++;
		}
	}
	guard.tx_sequences = 0;
	packet_bytes(request, false, 1);
	assert(!dpmaif_probe_tx(&guard, request, 43, 101));
	assert(!dpmaif_probe_tx(&guard, request, sizeof(request), guard.deadline));
	guard.rx_bytes = PECM30_DPMAIF_BYTE_BUDGET - guard.tx_bytes;
	assert(!dpmaif_probe_tx(&guard, request, sizeof(request), 101));
	guard.rx_bytes = PECM30_DPMAIF_BYTE_BUDGET;
	assert(!dpmaif_probe_tx(&guard, request, sizeof(request), 101));
	checks += 16;
}

static void check_source_binding(void)
{
	const u32 invalid[] = { 0, 1, 0x00ffffff, 0x7f000001, 0xa9fe0101,
		0xe0000001, 0xffffffff, 0x01010101 };
	struct pecm30_dpmaif_guard guard = { .target = 0x01010101 };

	assert(dpmaif_probe_arm(&guard, 0) == -EPERM);
	for (unsigned int index = 0; index < sizeof(invalid) / sizeof(invalid[0]); index++) {
		assert(dpmaif_probe_bind_source(&guard, invalid[index]) == -EINVAL);
		assert(!guard.source && !guard.used && !guard.armed);
		checks += 2;
	}
	assert(!dpmaif_probe_bind_source(&guard, 0x64400102));
	assert(!guard.armed && !guard.used);
	assert(!dpmaif_probe_bind_source(&guard, 0x64400102));
	assert(dpmaif_probe_bind_source(&guard, 0x64400103) == -EBUSY);
	assert(guard.source == 0x64400102);
	assert(!dpmaif_probe_arm(&guard, 0));
	assert(dpmaif_probe_bind_source(&guard, 0x64400102) == -EBUSY);
	guard.armed = false;
	assert(dpmaif_probe_bind_source(&guard, 0x64400103) == -EBUSY);
	assert(dpmaif_probe_arm(&guard, 1) == -EPERM);
	checks += 10;
	for (unsigned int prefix = 0; prefix < 256; prefix++) {
		struct pecm30_dpmaif_guard sample = { .target = 0x01010101 };
		u32 source = (prefix << 24) | 0x010203;
		bool allowed = prefix && prefix != 127 && prefix < 224;

		assert((dpmaif_probe_bind_source(&sample, source) == 0) == allowed);
		assert(sample.source == (allowed ? source : 0));
		assert(!sample.armed && !sample.used && !sample.tx_bytes && !sample.rx_bytes);
		checks += 3;
	}
}

static void check_transmit_path(void)
{
	struct platform_device platform = {0};
	struct net_device netdev = {0};
	struct dpmaif_device device = {.hw = hardware(), .platform = &platform, .netdev = &netdev};
	struct dpmaif_tx_queue *queue = &device.tx[0];
	u8 request[44];
	u32 freed_before = packets_freed;

	queue->ring = calloc(PECM30_DPMAIF_DRB_ENTRIES, sizeof(*queue->ring));
	queue->slots = calloc(PECM30_DPMAIF_DRB_ENTRIES, sizeof(*queue->slots));
	queue->write_index = 2047;
	queue->release_index = 2047;
	ao[DPMAIF_ULQ_STA0_n(0) / 4] = 4094U << 16;
	packet_bytes(request, false, 1);
	struct sk_buff *packet = alloc_skb(44, GFP_KERNEL);
	skb_put_data(packet, request, 44);
	skb_queue_head(&device.pending, packet);
	assert(!dpmaif_transmit(&device));
	assert(queue->write_index == 1 && queue->slots[0].packet == packet);
	assert(le32_to_cpu(queue->ring[2047].header) == ((44U << 16) | 5));
	assert(le32_to_cpu(queue->ring[0].header) == (44U << 16));
	assert(pd[DPMAIF_ULQ_ADD_DESC_CH_n(0) / 4] == 4);
	ao[DPMAIF_ULQ_STA0_n(0) / 4] = 0;
	assert(!dpmaif_transmit(&device));
	assert(queue->release_index == 0 && packets_freed == freed_before);
	ao[DPMAIF_ULQ_STA0_n(0) / 4] = 2U << 16;
	assert(!dpmaif_transmit(&device));
	assert(queue->release_index == 1 && packets_freed == freed_before + 1);
	assert(!queue->slots[0].packet && maps == unmaps);
	ao[DPMAIF_ULQ_STA0_n(0) / 4] = 6U << 16;
	assert(dpmaif_transmit(&device) == -EUCLEAN);
	free(queue->ring);
	free(queue->slots);
	checks += 5;
}

static void check_receive_path(void)
{
	struct platform_device platform = {0};
	struct net_device netdev = {0};
	struct dpmaif_device device = {.hw = hardware(), .platform = &platform, .netdev = &netdev};
	struct dpmaif_buffer buffers[2] = {0};
	struct dpmaif_buffer repeated = {.address = 0x88020000};
	u8 reply[44];
	u32 delivered_before = packets_delivered;

	assert(!start_hardware(&device.hw));
	device.guard = (struct pecm30_dpmaif_guard) {
		.source = 0x0a000001, .target = 0x01010101, .armed = true,
		.used = true, .deadline = 1000, .tx_sequences = 7,
	};
	device.pit = calloc(PECM30_DPMAIF_PIT_ENTRIES, sizeof(*device.pit));
	for (unsigned int index = 0; index < 10; index++)
		device.pit[index].word[3] = cpu_to_le32(index);
	for (unsigned int fragment = 0; fragment < 2; fragment++) {
		struct dpmaif_bat_queue *queue = &device.bat[fragment];

		queue->size = fragment ? 1920 : 1664;
		queue->ring = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->ring));
		queue->buffers = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->buffers));
		queue->write_index = PECM30_DPMAIF_BAT_ENTRIES - 1;
		buffers[fragment].address = 0x88000000 + fragment * 0x10000;
		buffers[fragment].data = calloc(1, queue->size);
		queue->buffers[0] = &buffers[fragment];
	}
	repeated.data = calloc(1, device.bat[0].size);
	device.bat[0].buffers[1] = &repeated;
	packet_bytes(reply, true, 1);
	memcpy(buffers[0].data, reply, sizeof(reply));
	device.pit[0].word[0] = cpu_to_le32(3);
	device.pit[1].word[0] = cpu_to_le32(44U << 16);
	device.pit[1].word[1] = cpu_to_le32(buffers[0].address);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 2;
	assert(!dpmaif_receive(&device));
	assert(device.pit_read == 2 && !device.rx_packet && device.rx_message);
	assert(device.bat[0].release_index == 1 && device.bat[0].write_index == 0);
	assert(packets_delivered == delivered_before + 1 && netdev.stats.rx_bytes == 44);
	packet_bytes(reply, true, 2);
	memcpy(repeated.data, reply, sizeof(reply));
	device.pit[2].word[0] = cpu_to_le32((44U << 16) | (1U << 3));
	device.pit[2].word[1] = cpu_to_le32(repeated.address);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 3;
	assert(!dpmaif_receive(&device));
	assert(device.pit_read == 3 && device.rx_message && !device.rx_packet);
	assert(packets_delivered == delivered_before + 2);
	device.pit[3].word[3] = 0;
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 4;
	assert(!dpmaif_receive(&device));
	assert(device.pit_read == 3 && device.pit_sequence == 3);
	assert(device.pit_wait_started == test_time && device.guard.rx_bytes == 88);
	device.pit[3].word[3] = cpu_to_le32(3);
	packet_bytes(reply, true, 3);
	memcpy(buffers[0].data, reply, 28);
	memcpy(buffers[1].data, reply + 28, 16);
	device.pit[3].word[0] = cpu_to_le32(3);
	device.pit[4].word[0] = cpu_to_le32((28U << 16) | (8191 << 3) | BIT(1));
	device.pit[4].word[1] = cpu_to_le32(buffers[0].address);
	device.pit[5].word[0] = cpu_to_le32((16U << 16) | BIT(2));
	device.pit[5].word[1] = cpu_to_le32(buffers[1].address);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 6;
	assert(!dpmaif_receive(&device));
	assert(!device.rx_packet && packets_delivered == delivered_before + 3);
	assert(device.guard.rx_bytes == 132 && device.guard.rx_sequences == 7);
	device.pit[6].word[3] = cpu_to_le32(BIT(16) | BIT(23) | 6);
	device.pit[7].word[0] = cpu_to_le32(3 | BIT(16) | BIT(4));
	device.pit[8].word[0] = cpu_to_le32(3);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 9;
	assert(!dpmaif_receive(&device));
	assert(!device.dummy_count && !device.dummy_reload && device.pit_read == 9);
	assert(!device.rx_drop && device.rx_channel == 0);
	device.pit[9].word[0] = cpu_to_le32((44U << 16) | (8191 << 3) | BIT(2));
	device.pit[9].word[1] = cpu_to_le32(buffers[1].address);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 10;
	assert(dpmaif_receive(&device) == -EPROTO);
	device.pit[9].word[3] = 0;
	assert(!dpmaif_receive(&device));
	test_time += 2000000000ULL;
	assert(dpmaif_receive(&device) == -ETIMEDOUT);
	assert(device.pit_read == 9 && device.pit_sequence == 9 && !device.rx_packet);
	test_time = 100;
	for (unsigned int fragment = 0; fragment < 2; fragment++) {
		free(device.bat[fragment].ring);
		free(device.bat[fragment].buffers);
		free(buffers[fragment].data);
	}
	free(device.pit);
	free(repeated.data);
	assert(packets_allocated == packets_freed);
	checks += 8;
}

static void check_captured_empty_pit(void)
{
	struct platform_device platform = {0};
	struct net_device netdev = {0};
	struct dpmaif_device device = {.hw = hardware(), .platform = &platform, .netdev = &netdev};
	struct dpmaif_buffer buffer = {.address = 0x1ba80a800};
	u32 delivered_before = packets_delivered;
	u32 writes_before;

	assert(!start_hardware(&device.hw));
	device.pit = calloc(PECM30_DPMAIF_PIT_ENTRIES, sizeof(*device.pit));
	for (unsigned int index = 0; index < PECM30_DPMAIF_PIT_ENTRIES; index++)
		device.pit[index].word[3] = cpu_to_le32(0xffff);
	for (unsigned int fragment = 0; fragment < 2; fragment++) {
		struct dpmaif_bat_queue *queue = &device.bat[fragment];

		queue->size = fragment ? 1920 : 1664;
		queue->ring = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->ring));
		queue->buffers = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->buffers));
		queue->write_index = PECM30_DPMAIF_BAT_ENTRIES - 1;
	}
	buffer.data = calloc(1, device.bat[0].size);
	device.bat[0].buffers[0] = &buffer;
	device.pit[0] = (struct pecm30_dpmaif_pit) {.word = {cpu_to_le32(0x6b), 0, 0, 0}};
	device.pit[1] = (struct pecm30_dpmaif_pit) {.word = {
		cpu_to_le32(0x00600000), cpu_to_le32(0xba80a800), cpu_to_le32(1), cpu_to_le32(1)}};
	device.pit[2] = (struct pecm30_dpmaif_pit) {0};
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 0x00020003;
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] = 0x04020001;
	pd[(0x100 + DPMAIF_PD_DL_STA8) / 4] = 0x00030002;
	assert(!dpmaif_receive(&device));
	assert(device.pit_read == 2 && device.pit_sequence == 2);
	assert(device.guard.rx_bytes == 96 && !device.guard.tx_bytes && !device.guard.armed);
	assert(packets_delivered == delivered_before && !device.dummy_count);
	assert(buffer.consumed == false && !device.rx_packet);
	writes_before = writes;
	assert(!dpmaif_receive(&device) && writes == writes_before);
	test_time += 2000000000ULL;
	assert(dpmaif_receive(&device) == -ETIMEDOUT && writes == writes_before);
	assert(device.pit_read == 2 && device.pit_sequence == 2 && !device.dummy_reload);
	assert(!device.pit[2].word[3] && le32_to_cpu(device.pit[3].word[3]) == 0xffff);
	test_time = 100;
	device.pit_wait_started = 0;
	device.pit[2].word[3] = cpu_to_le32(0x40000000);
	device.pit[3] = (struct pecm30_dpmaif_pit) {.word = {
		cpu_to_le32(0x4b), cpu_to_le32(1), cpu_to_le32(8), cpu_to_le32(2)}};
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 0x00020009;
	assert(!dpmaif_receive(&device) && writes == writes_before);
	test_time += 2000000000ULL;
	assert(dpmaif_receive(&device) == -ETIMEDOUT && writes == writes_before);
	assert(device.pit_read == 2 && device.pit_sequence == 2 && !device.dummy_count);
	assert(le32_to_cpu(device.pit[3].word[3]) == 2);
	test_time = 100;
	for (unsigned int fragment = 0; fragment < 2; fragment++) {
		free(device.bat[fragment].ring);
		free(device.bat[fragment].buffers);
	}
	free(buffer.data);
	free(device.pit);
	assert(packets_allocated == packets_freed);
	checks += 14;
}

static void check_lhif_mapping(void)
{
	struct dpmaif_device device = {0};
	u32 previous_writes = writes;

	dpmaif = NULL;
	assert(dpmaif_remap_queue(0, 2) == -ENODEV);
	dpmaif = &device;
	netif = 0;
	assert(dpmaif_remap_queue(1, 2) == -ENODEV);
	running = false;
	assert(dpmaif_remap_queue(0, 2) == -ENETDOWN);
	running = true;
	faulted = true;
	assert(dpmaif_remap_queue(0, 2) == -ENETDOWN);
	faulted = false;
	assert(dpmaif_remap_queue(0, 3) == -EOPNOTSUPP);
	probe = true;
	assert(dpmaif_remap_queue(0, 2) == -EBUSY);
	probe = false;
	device.guard.used = true;
	assert(dpmaif_remap_queue(0, 2) == -EBUSY);
	device.guard.used = false;
	tx_packets = 1;
	assert(dpmaif_remap_queue(0, 2) == -EBUSY);
	tx_packets = 0;
	assert(!lhif_mapping);
	assert(dpmaif_remap_queue(0, 2) == 0);
	assert(lhif_mapping && !probe && !device.guard.used);
	assert(!device.guard.source && !device.guard.tx_bytes && !device.guard.rx_bytes);
	assert(writes == previous_writes);
	dpmaif = NULL;
	checks += 9;
}

static void check_start_readiness(void)
{
	struct pecm30_dpmaif_hw hw = hardware();
	u32 writes_before = writes;

	assert(dpmaif_hw_start_ready(&hw));
	md_misc[NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT / 4] = 0;
	assert(!dpmaif_hw_start_ready(&hw));
	md_misc[NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT / 4] = 0x4000008f;
	for (unsigned int queue = 0; queue < PECM30_DPMAIF_TX_QUEUES; queue++) {
		ao[DPMAIF_ULQ_STA0_n(queue) / 4] = 4;
		assert(!dpmaif_hw_start_ready(&hw));
		ao[DPMAIF_ULQ_STA0_n(queue) / 4] = 0;
		checks++;
	}
	ao[NRL2_DPMAIF_AO_UL_CHNL_ARB0 / 4] = BIT(12);
	assert(!dpmaif_hw_start_ready(&hw));
	ao[NRL2_DPMAIF_AO_UL_CHNL_ARB0 / 4] = 0;
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 1;
	assert(!dpmaif_hw_start_ready(&hw));
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 0;
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] = BIT(0);
	assert(!dpmaif_hw_start_ready(&hw));
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA3) / 4] = 0;
	pd[DPMAIF_PD_UL_DBG_STA2 / 4] = 0;
	assert(!dpmaif_hw_start_ready(&hw));
	pd[DPMAIF_PD_UL_DBG_STA2 / 4] = BIT(26);
	assert(dpmaif_hw_start_ready(&hw) && writes == writes_before);
	assert(!start_hardware(&hw));
	assert(md_misc[NRL2_DPMAIF_PD_MD_DL_RB_PIT_INIT / 4] == 0x4000008f);
	assert(!dpmaif_hw_start_ready(&hw));
	assert(!dpmaif_hw_stop(&hw));
	assert(!dpmaif_hw_start_ready(&hw));
	checks += 12;
}

static void check_interrupt_classification(void)
{
	assert(!dpmaif_hw_irq_fault(0x8000, 0));
	assert(dpmaif_hw_irq_fault(0x108000, 0));
	for (unsigned int queue = 0; queue < 5; queue++) {
		u32 notification = DPMAIF_UL_INT_MD_NOTRDY(queue) |
			DPMAIF_UL_INT_PWR_NOTRDY(queue) | DPMAIF_UL_INT_DONE(queue);

		assert(!dpmaif_hw_irq_fault(notification, 0));
		assert(dpmaif_hw_irq_fault(notification | DPMAIF_UL_INT_LEN_ERR(queue), 0));
		checks += 2;
	}
	for (unsigned int uplink_bit = 0; uplink_bit < 32; uplink_bit++) {
		for (unsigned int downlink_bit = 0; downlink_bit < 32; downlink_bit++) {
			u32 uplink = BIT(uplink_bit);
			u32 downlink = BIT(downlink_bit);
			bool expected = (uplink_bit >= 20 && uplink_bit <= 24) ||
				downlink_bit == 1 || downlink_bit == 6;

			assert(dpmaif_hw_irq_fault(uplink, downlink) == expected);
			checks++;
		}
	}
	checks += 2;
}

#ifdef PECM30_TEST_IMS_LHIF
#include "pecm30-ims-lhif.inc"
#endif
#ifdef PECM30_TEST_IMS_PARK
#include "pecm30-ims-park.inc"
#endif

int main(void)
{
#ifdef PECM30_TEST_IMS_LHIF
	check_ims_rpc();
	check_ims_rx();
#endif
#ifdef PECM30_TEST_IMS_PARK
	check_ims_park();
#endif
	check_start_readiness();
	check_interrupt_classification();
	check_lhif_mapping();
	check_registers();
	check_dma_retention();
	check_bat_reorder();
	check_guard();
	check_source_binding();
	check_transmit_path();
	check_receive_path();
	check_captured_empty_pit();
	printf("DPMAIF register/fault/ownership/guard checks: %u passed\n", checks);
	return 0;
}
