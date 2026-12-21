#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define __iomem
#define GFP_KERNEL 0
#define BIT(bit) (1U << (bit))
#define ALIGN(value, alignment) (((value) + (alignment) - 1) & ~((alignment) - 1))
#define min(first, second) ((first) < (second) ? (first) : (second))
#define U32_MAX UINT32_MAX
#define RINGBUF_HDR_MAGIC 0xaabbaabbU
#define RINGBUF_TAIL_MAGIC 0xccddeeffU
#define CCCI_FS_STREAM_HDR 20
#define RPC_API_RESP_ID 0xffff0000U
#define CCCI_RPC_TX_CHANNEL 33U
#define MD_SMEM_BLOCK_BASE 0x8e0ad000UL
#define MD_SMEM_CCISM_MCU_OFF (164UL * 1024)
#define MD_SMEM_CCISM_SIZE (842UL * 1024)
#define AT_QUEUE 5
#define AT_TX_CHANNEL 12
#define AT_PKT_MAX 4096
#define CCISM_SHM_INIT_DONE 0x11b
#define RX_LENGTH 1024U
#define TX_LENGTH 16384U
#define QUEUE_SIZE (32 + RX_LENGTH + TX_LENGTH)
#define pr_info(...) ((void)0)
#define pr_warn(...) ((void)0)
#define wmb() ((void)0)
#define IS_ERR(pointer) ((uintptr_t)(pointer) >= (uintptr_t)-4095)
#define PTR_ERR(pointer) ((int)(intptr_t)(pointer))
#define READ_ONCE(value) (value)

struct ccci_param {
	u32 len;
	const void *data;
};

static u8 shared[MD_SMEM_CCISM_SIZE];
static void *at_smem = shared;
static void *svc_ccif = shared;
static u32 at_seq, at_assert_bit = 1, at_wake_ch, at_prewake, at_wake_msg;
static unsigned long at_tx_pkts, hs2_jiffies;
static u32 fs_seq_mode = 3, fs_seq_counter, fs_stream_chunk = 3456;
static u32 fs_stream_flag_mode, fs_stream_gap_ms, fs_reply_gap_ms;
static u32 ctl4_sent, doorbell;
static int at_tx_lock;
static int at_owner_lock, at_lock, at_fifo;
static bool at_char_active, at_tty_active;
static bool service_irq, svc_irq_active, svc_pm_preparing;
static void at_tty_tx_set_open(bool open) { assert(!service_irq); }
struct inode {};
struct file {};
struct tty_port {};
struct tty_struct {};
#define kfifo_reset(fifo) (*(fifo) = 0)
static void mutex_lock(int *lock) {}
static void mutex_unlock(int *lock) {}

static bool mapping_available;
static unsigned int mapping_calls, mapping_puts;
static int mapping_result;

static int fake_remap(unsigned int interface, unsigned int queue)
{
	assert(interface == 0 && queue == 2);
	mapping_calls++;
	return mapping_result;
}

#define symbol_get(name) (mapping_available ? fake_remap : NULL)
#define symbol_put(name) (mapping_puts++)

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

static void *kzalloc(size_t size, int flags)
{
	return calloc(1, size);
}

static void kfree(void *pointer)
{
	free(pointer);
}

static void memcpy_toio(void *destination, const void *source, size_t size)
{
	memcpy(destination, source, size);
}

static void usleep_range(unsigned int first, unsigned int second) {}
static void msleep(unsigned int duration) {}

static u32 ccif_queue_offset(unsigned int queue)
{
	return queue * QUEUE_SIZE;
}

static void *ioremap(unsigned long address, size_t size)
{
	assert(address == MD_SMEM_BLOCK_BASE + MD_SMEM_CCISM_MCU_OFF);
	assert(size == MD_SMEM_CCISM_SIZE);
	return shared;
}

static void iounmap(void *address)
{
	assert(address == shared);
}

static void send_ccif_channel(void *registers, unsigned int channel)
{
	doorbell = channel;
}

static void send_ccif_channel_nowait(void *registers, unsigned int channel)
{
	doorbell = channel;
}

static int q0_send_msg(void *registers, u32 message, u32 reserved)
{
	return 0;
}

struct regulator {
	int voltage;
	bool enabled;
};

static struct regulator supplies[2];
static struct regulator *vsram_md_reg, *vmodem_reg;
static int vsram_md_uv_before, vsram_md_uv_after;
static int vmodem_uv_before, vmodem_uv_after;
static unsigned int voltage_step, fail_voltage_step;

static struct regulator *regulator_get_optional(void *device, const char *name)
{
	if (!strcmp(name, "vproc_gpu"))
		return &supplies[0];
	assert(!strcmp(name, "vproc_vpu"));
	return &supplies[1];
}

static int regulator_get_voltage(struct regulator *supply)
{
	return supply->voltage;
}

static int regulator_set_voltage(struct regulator *supply, int minimum, int maximum)
{
	voltage_step++;
	assert(supply == &supplies[voltage_step - 1]);
	assert(minimum == 825000 && maximum == 825000);
	if (voltage_step == fail_voltage_step)
		return -EIO;
	supply->voltage = minimum;
	return 0;
}

static int regulator_enable(struct regulator *supply)
{
	supply->enabled = true;
	return 0;
}

static int regulator_is_enabled(struct regulator *supply)
{
	return supply->enabled;
}

#include "encoders.inc"

static void reset_ring(unsigned int queue, u32 position)
{
	u8 *control = shared + ccif_queue_offset(queue);

	memset(shared, 0xa5, sizeof(shared));
	writel(0, control + 8);
	writel(0, control + 12);
	writel(RX_LENGTH, control + 16);
	writel(position, control + 20);
	writel(position, control + 24);
	writel(TX_LENGTH, control + 28);
	at_seq = 0;
	at_tx_pkts = 0;
	fs_seq_counter = 0;
	doorbell = U32_MAX;
}

static u32 check_frame(unsigned int queue, u32 position, const u8 *payload,
		       u32 payload_length, u32 channel, u32 reserved)
{
	u8 packet[8192];
	u8 *control = shared + ccif_queue_offset(queue);
	u8 *transmit = control + 32 + RX_LENGTH;
	u32 length = 16 + payload_length;
	u32 stride = 16 + ALIGN(length, 8);

	assert(stride <= sizeof(packet));
	for (u32 offset = 0; offset < stride; offset++)
		packet[offset] = transmit[(position + offset) % TX_LENGTH];
	assert(readl(packet) == RINGBUF_HDR_MAGIC);
	assert(readl(packet + 4) == length);
	assert((readl(packet + 16) & 0xffff) == channel);
	assert(readl(packet + 20) == reserved);
	assert(!memcmp(packet + 24, payload, payload_length));
	assert(readl(packet + stride - 8) == RINGBUF_TAIL_MAGIC);
	assert(readl(packet + stride - 4) == RINGBUF_TAIL_MAGIC);
	for (u32 offset = 0; offset < RX_LENGTH; offset++)
		assert(control[32 + offset] == 0xa5);
	return (position + stride) % TX_LENGTH;
}

static void test_at_lengths_and_wrap(void)
{
	u8 payload[AT_PKT_MAX + 1];
	const u32 lengths[] = {1, 3, 4, 7, 8, 9, 4096};

	memset(payload, 0x73, sizeof(payload));
	for (u32 index = 0; index < sizeof(lengths) / sizeof(lengths[0]); index++) {
		u32 position = index % 2 ? TX_LENGTH - 16 : 0;
		u8 *control = shared + ccif_queue_offset(AT_QUEUE);
		u32 expected;

		reset_ring(AT_QUEUE, position);
		assert(at_send(payload, lengths[index]) == (int)lengths[index]);
		expected = check_frame(AT_QUEUE, position, payload, lengths[index], 12, 0);
		assert(readl(control + 24) == expected);
		assert(doorbell == AT_QUEUE);
	}
	assert(at_send(payload, sizeof(payload)) == -EMSGSIZE);
}

static void test_at_pm_guards_preserve_wire_state(void)
{
	static const u8 command[] = "AT\r";
	static u8 before[QUEUE_SIZE];
	u8 *control = shared + ccif_queue_offset(AT_QUEUE);

	reset_ring(AT_QUEUE, 0);
	memcpy(before, control, sizeof(before));
	service_irq = true;
	assert(at_send(command, 3) == -ENODEV);
	assert(!memcmp(before, control, sizeof(before)) && !at_tx_pkts && doorbell == U32_MAX);
	svc_irq_active = true;
	svc_pm_preparing = true;
	assert(at_send(command, 3) == -EHOSTDOWN);
	assert(!memcmp(before, control, sizeof(before)) && !at_tx_pkts && doorbell == U32_MAX);
	svc_pm_preparing = false;
	assert(at_send(command, 3) == 3 && at_tx_pkts == 1);
	assert(readl(control + 24) == check_frame(AT_QUEUE, 0, command, 3, 12, 0));
	service_irq = svc_irq_active = false;
}

static void test_control_payload_and_queue(void)
{
	u8 payload[42];
	u32 expected;

	for (u32 offset = 0; offset < sizeof(payload); offset++)
		payload[offset] = offset + 1;
	reset_ring(0, 0);
	assert(q_send_raw(shared, 0, 0x04035cb4, 58, 0x80000004,
			  0xafa0002a, payload, sizeof(payload)) == 0);
	expected = check_frame(0, 0, payload, sizeof(payload), 4, 0xafa0002a);
	assert(expected == 80);
	assert(readl(shared + 24) == expected);
	reset_ring(4, TX_LENGTH - 8);
	assert(q_send_raw(shared, 4, 0, 58, 4, 0, payload, sizeof(payload)) == 0);
	check_frame(4, TX_LENGTH - 8, payload, sizeof(payload), 4, 0);
	assert(doorbell == 4);
}

static void test_fs_transaction_fragments(void)
{
	u8 payload[7001];
	u8 stream[7012];
	u8 frame[3460];
	struct ccci_param parameter = {sizeof(payload), payload};
	const u32 tokens[] = {0, 1, 17, 0x89abcdef};

	memset(payload, 0x4b, sizeof(payload));
	memset(stream, 0, sizeof(stream));
	writel(1, stream);
	writel(sizeof(payload), stream + 4);
	memcpy(stream + 8, payload, sizeof(payload));
	for (u32 state = 0; state < 2; state++) {
		hs2_jiffies = state;
		for (u32 index = 0; index < sizeof(tokens) / sizeof(tokens[0]); index++) {
			u32 position = TX_LENGTH - 16;
			u32 stream_offset = 0;
			u32 sequence = 0;
			u8 *control = shared + ccif_queue_offset(4);
			u8 *transmit = control + 32 + RX_LENGTH;

			reset_ring(4, position);
			fs_reply(shared, ccif_queue_offset(4), shared, 0,
				 tokens[index], 0x1022, &parameter, 1);
			while (stream_offset < sizeof(stream)) {
				u32 chunk = min(3456U, sizeof(stream) - stream_offset);
				u32 channel_word;
				u8 word[4];

				writel(0xffff1022, frame);
				memcpy(frame + 4, stream + stream_offset, chunk);
				for (u32 offset = 0; offset < 4; offset++)
					word[offset] = transmit[(position + 16 + offset) % TX_LENGTH];
				channel_word = readl(word);
				assert(channel_word == (15 | (sequence++ << 16) |
							 (state ? 0 : BIT(31))));
				position = check_frame(4, position, frame, chunk + 4,
						       15, tokens[index]);
				stream_offset += chunk;
			}
			assert(readl(control + 24) == position);
			assert(doorbell == 4);
		}
	}
}

static void test_boot_voltage_recovery(void)
{
	for (unsigned int failure = 0; failure <= 2; failure++) {
		supplies[0] = (struct regulator){825000, true};
		supplies[1] = (struct regulator){575000, true};
		voltage_step = 0;
		fail_voltage_step = failure;
		assert(enable_md_boot_rails() == (failure ? -EIO : 0));
		assert(vmodem_uv_before == 575000);
		if (!failure) {
			assert(vmodem_uv_after == 825000);
			assert(vsram_md_uv_after == 825000);
		}
		assert(supplies[0].voltage >= supplies[1].voltage);
	}
}

static void test_at_port_ownership(void)
{
	assert(at_dev_open(NULL, NULL) == 0);
	assert(at_dev_open(NULL, NULL) == -EBUSY);
	assert(at_tty_activate(NULL, NULL) == -EBUSY);
	assert(at_dev_release(NULL, NULL) == 0);
	assert(at_tty_activate(NULL, NULL) == 0);
	assert(at_dev_open(NULL, NULL) == -EBUSY);
	at_tty_shutdown(NULL);
	assert(at_dev_open(NULL, NULL) == 0);
	assert(at_dev_release(NULL, NULL) == 0);
}

static void test_lhif_mapping_and_reply(void)
{
	u8 packet[64] = {0};
	u32 interface = U32_MAX, queue = U32_MAX;
	u32 response[] = {RPC_API_RESP_ID | 0x400d, 2, 4, 0, 4, 0};

	writel(8, packet + 32);
	writel(0, packet + 36);
	writel(2, packet + 40);
	mapping_available = true;
	assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == 0);
	assert(interface == 0 && queue == 2 && mapping_calls == 1 && mapping_puts == 1);
	for (unsigned int length = 0; length < 64; length++) {
		if (length != 36)
			assert(rpc_lhif_remap(packet, length, 1, &interface, &queue) == -EINVAL);
	}
	assert(rpc_lhif_remap(packet, U32_MAX, 1, &interface, &queue) == -EINVAL);
	assert(rpc_lhif_remap(packet, 36, 0, &interface, &queue) == -EINVAL);
	assert(rpc_lhif_remap(packet, 36, 2, &interface, &queue) == -EINVAL);
	for (unsigned int length = 0; length < 16; length++) {
		if (length == 8)
			continue;
		writel(length, packet + 32);
		assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == -EINVAL);
	}
	writel(8, packet + 32);
	writel(21, packet + 36);
	assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == -EOPNOTSUPP);
	writel(0, packet + 36);
	for (unsigned int identifier = 0; identifier < 7; identifier++) {
		if (identifier == 2)
			continue;
		writel(identifier, packet + 40);
		assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == -EOPNOTSUPP);
	}
	assert(mapping_calls == 1 && mapping_puts == 1);
	writel(2, packet + 40);
	mapping_available = false;
	assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == -ENODEV);
	assert(mapping_calls == 1 && mapping_puts == 1);
	mapping_available = true;
	mapping_result = -ENETDOWN;
	assert(rpc_lhif_remap(packet, 36, 1, &interface, &queue) == -ENETDOWN);
	assert(mapping_calls == 2 && mapping_puts == 2);
	reset_ring(1, TX_LENGTH - 16);
	rpc_reply(shared, ccif_queue_offset(1), shared, 0x8001, 0x400d, 0, 0);
	check_frame(1, TX_LENGTH - 16, (u8 *)response, sizeof(response), 33, 0);
	assert(doorbell == 1);
}

int main(void)
{
	test_at_lengths_and_wrap();
	test_at_pm_guards_preserve_wire_state();
	test_control_payload_and_queue();
	test_fs_transaction_fragments();
	test_boot_voltage_recovery();
	test_at_port_ownership();
	test_lhif_mapping_and_reply();
	puts("CCIF encoders, FS transaction tokens and boot rail recovery passed");
	return 0;
}
