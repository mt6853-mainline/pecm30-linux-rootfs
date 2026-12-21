#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint16_t __be16;
typedef uint16_t __le16;
typedef long long ktime_t;

#define __packed __attribute__((packed))
#define MTK_STP_TLR_SIZE 2
#define GFP_ATOMIC 0
#define HCI_OP_READ_SYNC_TRAIN_PARAMS 0x0c77
#define HCI_CMD_TIMEOUT 2000
#define LMP_SYNC_TRAIN 0x04
#define lmp_sync_train_capable(hdev) ((hdev)->features[2][0] & LMP_SYNC_TRAIN)
#define KERN_INFO ""
#define DUMP_PREFIX_OFFSET 0
#define BTMTKUART_TX_WAIT_VND_EVT 3
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define IS_ERR(pointer) ((intptr_t)(pointer) < 0)
#define PTR_ERR(pointer) ((intptr_t)(pointer))
#define unlikely(condition) (condition)
#define cpu_to_be16(value) htons(value)
#define be16_to_cpu(value) ntohs(value)
#define le16_to_cpu(value) le16toh(value)
#define min_t(type, left, right) ((type)(left) < (type)(right) ? (type)(left) : (type)(right))

struct mtk_stp_hdr {
	u8 prefix;
	__be16 dlen;
	u8 cs;
} __packed;

struct btmtk_wmt_hdr {
	u8 dir;
	u8 op;
	__le16 dlen;
	u8 flag;
} __packed;

struct sk_buff {
	u8 storage[4096];
	u8 *data;
	size_t len;
	size_t capacity;
	u8 packet_type;
};

struct serdev_device {
	u8 ack[4];
	size_t ack_len;
	size_t ack_count;
};

struct hci_dev;

struct btmtkuart_dev {
	u8 stp_pad[6];
	u8 stp_cursor;
	u16 stp_dlen;
	u8 stp_type;
	u8 stp_txseq;
	u8 stp_txack;
	u8 stp_rxseq;
	bool stp_full_set;
	struct serdev_device *serdev;
	struct sk_buff *txq;
	struct sk_buff *evt_skb;
	unsigned int wakeups;
	unsigned long tx_state;
	struct hci_dev *hdev;
	struct sk_buff *rx_skb;
	int hu;
	bool rx_trace;
	u8 dbg_buf[512];
	unsigned int dbg_len;
};

struct hci_dev {
	struct btmtkuart_dev *driver;
	u8 commands[64];
	u8 features[3][8];
};

#define hci_skb_pkt_type(skb) ((skb)->packet_type)

static struct btmtkuart_dev *hci_get_drvdata(struct hci_dev *hdev)
{
	return hdev->driver;
}

static size_t skb_headroom(struct sk_buff *skb)
{
	return skb->data - skb->storage;
}

static size_t skb_tailroom(struct sk_buff *skb)
{
	size_t capacity = skb->capacity ? skb->capacity : sizeof(skb->storage);

	return capacity - skb_headroom(skb) - skb->len;
}

static struct sk_buff *bt_skb_alloc(size_t size, int flags)
{
	struct sk_buff *skb = calloc(1, sizeof(*skb));

	assert(flags == GFP_ATOMIC && size <= sizeof(skb->storage));
	assert(skb);
	skb->data = skb->storage;
	skb->capacity = size;
	return skb;
}

static void skb_put_data(struct sk_buff *skb, const void *data, size_t len)
{
	assert(skb_tailroom(skb) >= len);
	memcpy(skb->data + skb->len, data, len);
	skb->len += len;
}

static void *skb_push(struct sk_buff *skb, size_t len)
{
	assert(skb_headroom(skb) >= len);
	skb->data -= len;
	skb->len += len;
	return skb->data;
}

static void skb_put_u8(struct sk_buff *skb, u8 value)
{
	assert(skb_tailroom(skb) > 0);
	skb->data[skb->len++] = value;
}

static int pskb_expand_head(struct sk_buff *skb, size_t head, size_t tail, int flags)
{
	assert(flags == GFP_ATOMIC);
	assert(skb_headroom(skb) + head + skb->len + tail <= sizeof(skb->storage));
	memmove(skb->data + head, skb->data, skb->len);
	skb->data += head;
	return 0;
}

static void skb_queue_tail(struct sk_buff **queue, struct sk_buff *skb)
{
	*queue = skb;
}

static void btmtkuart_tx_wakeup(struct btmtkuart_dev *bdev)
{
	bdev->wakeups++;
}

static int serdev_device_write_buf(struct serdev_device *serdev, const u8 *data, size_t len)
{
	assert(len == sizeof(serdev->ack));
	memcpy(serdev->ack, data, len);
	serdev->ack_len = len;
	serdev->ack_count++;
	return len;
}

static unsigned int msecs_to_jiffies(unsigned int milliseconds)
{
	return milliseconds;
}

static void serdev_device_wait_until_sent(struct serdev_device *serdev, unsigned int timeout)
{
	assert(serdev->ack_len == 4 && timeout == 20);
}

static unsigned int sync_command_count;
static int sync_command_result;

static int __hci_cmd_sync_status(struct hci_dev *hdev, u16 opcode, size_t len,
				 const void *data, unsigned int timeout)
{
	assert(hdev && opcode == HCI_OP_READ_SYNC_TRAIN_PARAMS);
	assert(!len && !data && timeout == HCI_CMD_TIMEOUT);
	sync_command_count++;
	return sync_command_result;
}

static void bt_dev_info(struct hci_dev *hdev, const char *format, ...)
{
	(void)hdev;
	(void)format;
}

#define bt_dev_dbg bt_dev_info
#define bt_dev_err bt_dev_info

static ktime_t ktime_get(void)
{
	return 0;
}

static long long ktime_to_us(ktime_t value)
{
	return value;
}

static void print_hex_dump(const char *level, const char *prefix, int type,
			   int row, int group, const void *data, size_t len, bool ascii)
{
	(void)level;
	(void)prefix;
	(void)type;
	(void)row;
	(void)group;
	(void)data;
	(void)len;
	(void)ascii;
}

static bool test_bit(unsigned int bit, const unsigned long *state)
{
	return (*state >> bit) & 1;
}

static bool test_and_clear_bit(unsigned int bit, unsigned long *state)
{
	bool set = test_bit(bit, state);

	*state &= ~(1UL << bit);
	return set;
}

static void smp_mb__after_atomic(void)
{
}

static void wake_up_bit(unsigned long *state, unsigned int bit)
{
	assert(!test_bit(bit, state));
}

static const int mtk_recv_pkts[1];
static unsigned int h4_frame_count;

static struct sk_buff *h4_recv_buf(int *uart, struct sk_buff *skb, const u8 *data,
				 int len, const int *packets, size_t packet_count)
{
	assert(uart && !skb && len > 0);
	assert(packets == mtk_recv_pkts && packet_count == ARRAY_SIZE(mtk_recv_pkts));
	h4_frame_count++;
	return data[0] == 0xff ? (struct sk_buff *)(intptr_t)-EILSEQ : NULL;
}

#include "btmtkuart-helpers.inc"

static void test_hci_frame(bool full_set, size_t headroom)
{
	const u8 command[] = {0x03, 0x0c, 0x00};
	const u8 mandatory[] = {0x80, 0, 4, 0, 1, 3, 0x0c, 0, 0, 0};
	const u8 full[] = {0x9d, 0, 4, 0xa1, 1, 3, 0x0c, 0, 0xf4, 0xfc};
	struct btmtkuart_dev bdev = {.stp_full_set = full_set, .stp_txseq = 3, .stp_txack = 5};
	struct hci_dev hdev = {.driver = &bdev};
	struct sk_buff skb = {.packet_type = 1, .len = sizeof(command)};

	skb.data = skb.storage + headroom;
	memcpy(skb.data, command, sizeof(command));
	assert(btmtkuart_send_frame(&hdev, &skb) == 0);
	assert(skb.len == sizeof(full));
	assert(memcmp(skb.data, full_set ? full : mandatory, skb.len) == 0);
	assert(bdev.txq == &skb && bdev.wakeups == 1);
	assert(bdev.stp_txseq == (full_set ? 4 : 3));
}

static void test_wmt_frame(void)
{
	const u8 command[] = {1, 0x14, 1, 0, 1};
	const u8 wire[] = {0x80, 0x40, 5, 0xc5, 1, 0x14, 1, 0, 1, 0xa8, 0x30};
	struct btmtkuart_dev bdev = {.stp_full_set = true};
	struct sk_buff skb = {.len = sizeof(command)};

	skb.data = skb.storage + 16;
	memcpy(skb.data, command, sizeof(command));
	btmtkuart_stp_wrap(&bdev, &skb, 4);
	assert(skb.len == sizeof(wire));
	assert(memcmp(skb.data, wire, sizeof(wire)) == 0);
	assert(bdev.stp_txseq == 1);
}

static void feed(struct btmtkuart_dev *bdev, const u8 *bytes, size_t count,
		 u8 *payload, size_t *payload_len, size_t *packets)
{
	while (count) {
		int available;
		const u8 *data = mtk_stp_split(bdev, bytes, count, &available);
		size_t consumed;

		if (!data)
			return;
		consumed = data - bytes + available;
		assert(consumed && consumed <= count);
		assert(*payload_len + available <= 12);
		memcpy(payload + *payload_len, data, available);
		*payload_len += available;
		if (!bdev->stp_dlen) {
			btmtkuart_stp_send_ack(bdev);
			(*packets)++;
		}
		bytes += consumed;
		count -= consumed;
	}
}

static void test_fragmented_sequence_wrap(void)
{
	const u8 stream[] = {
		0x80, 0, 0, 0x80,
		0xb8, 0x40, 6, 0xfe, 2, 0x14, 2, 0, 0, 1, 0xf1, 0x99,
		0x80, 0x40, 6, 0xc6, 2, 0x14, 2, 0, 0, 1, 0xf1, 0x99,
	};
	const u8 expected[] = {2, 0x14, 2, 0, 0, 1, 2, 0x14, 2, 0, 0, 1};
	const u8 final_ack[] = {0x80, 0, 0, 0x80};

	for (size_t split = 0; split <= sizeof(stream); split++) {
		struct serdev_device serdev = {0};
		struct btmtkuart_dev bdev = {.stp_cursor = 2, .stp_full_set = true,
					   .serdev = &serdev};
		u8 payload[12];
		size_t payload_len = 0, packets = 0;

		feed(&bdev, stream, split, payload, &payload_len, &packets);
		feed(&bdev, stream + split, sizeof(stream) - split, payload, &payload_len, &packets);
		assert(payload_len == sizeof(expected) && packets == 2);
		assert(memcmp(payload, expected, sizeof(expected)) == 0);
		assert(bdev.stp_rxseq == 0 && bdev.stp_txack == 0);
		assert(memcmp(serdev.ack, final_ack, sizeof(final_ack)) == 0);
	}
}

static void test_calibration_result(void)
{
	u8 event[] = {2, 0x14, 2, 0, 0, 1};
	struct btmtk_wmt_hdr *hdr = (struct btmtk_wmt_hdr *)event;

	assert(btmtkuart_calibration_result(hdr, event + 5, 1) == 1);
	event[5] = 0;
	assert(btmtkuart_calibration_result(hdr, event + 5, 1) == 0);
	event[4] = 1;
	assert(btmtkuart_calibration_result(hdr, event + 5, 1) == -EIO);
	event[4] = 0;
	assert(btmtkuart_calibration_result(hdr, NULL, 0) == -EPROTO);
	event[2] = 1;
	assert(btmtkuart_calibration_result(hdr, event + 5, 1) == -EPROTO);
	event[2] = 2;
	assert(btmtkuart_calibration_result(hdr, event + 5, 2) == -EPROTO);
}

static void test_stp_header_resync(void)
{
	const u8 stream[] = {
		0x7f, 0x7f, 0x7f, 0x7f,
		0x89, 0x04, 0x0e, 0x06, 0x01, 0x25, 0x0c, 0x00, 0x60, 0x00, 0xb2, 0x0a,
		0x7f, 0x7f, 0x7f, 0x7f,
		0x80, 0x00, 0x09, 0x89, 0x04, 0x0e, 0x06, 0x01, 0x25, 0x0c, 0x00, 0x60, 0x00, 0xb2, 0x0a,
	};
	const u8 expected[] = {0x04, 0x0e, 0x06, 0x01, 0x25, 0x0c, 0x00, 0x60, 0x00};

	for (size_t split = 0; split <= sizeof(stream); split++) {
		struct serdev_device serdev = {0};
		struct btmtkuart_dev bdev = {.stp_cursor = 2, .stp_full_set = true,
					   .serdev = &serdev};
		u8 payload[12];
		size_t payload_len = 0, packets = 0;

		feed(&bdev, stream, split, payload, &payload_len, &packets);
		feed(&bdev, stream + split, sizeof(stream) - split, payload, &payload_len, &packets);
		assert(payload_len == sizeof(expected) && packets == 1);
		assert(memcmp(payload, expected, sizeof(expected)) == 0);
		assert(bdev.stp_dlen == 0);
	}
}

static void feed_wmt(struct btmtkuart_dev *bdev, const u8 *bytes, size_t count)
{
	while (count) {
		int available;
		const u8 *data = mtk_stp_split(bdev, bytes, count, &available);
		size_t consumed;

		if (!data)
			return;
		consumed = data - bytes + available;
		assert(consumed && consumed <= count);
		assert(bdev->stp_type == 4);
		assert(btmtkuart_recv_wmt(bdev, data, available) == 0);
		bytes += consumed;
		count -= consumed;
	}
}

static void check_long_calibration(struct btmtkuart_dev *bdev, const u8 *payload)
{
	const struct btmtk_wmt_hdr *hdr = (const void *)bdev->evt_skb->data;

	assert(bdev->stp_dlen == 0);
	assert(bdev->evt_skb->capacity == 558);
	assert(bdev->evt_skb->len == 558);
	assert(memcmp(bdev->evt_skb->data, payload, 558) == 0);
	assert(btmtkuart_calibration_result(hdr, bdev->evt_skb->data + 5, 553) == 1);
	assert(btmtkuart_calibration_result(hdr, bdev->evt_skb->data + 5, 552) == -EPROTO);
	assert(btmtkuart_calibration_result(hdr, bdev->evt_skb->data + 5, 554) == -EPROTO);
	free(bdev->evt_skb);
}

static void test_long_calibration(void)
{
	u8 frame[564] = {0x92, 0x42, 0x2e, 0x02, 2, 0x14, 0x2a, 2, 0, 1, 1, 0x12};
	const size_t chunks[] = {4, 256, 13, 243, 48};
	struct btmtkuart_dev fragmented = {.stp_cursor = 2, .stp_full_set = true};
	struct btmtkuart_dev bytewise = {.stp_cursor = 2, .stp_full_set = true};
	u16 crc;
	size_t offset = 0;

	for (size_t index = 12; index < sizeof(frame) - 2; index++)
		frame[index] = index & 0xff;
	crc = btmtkuart_stp_crc(frame + 4, 558);
	frame[562] = crc & 0xff;
	frame[563] = crc >> 8;
	for (size_t split = 0; split <= sizeof(frame); split++) {
		struct serdev_device serdev = {0};
		struct btmtkuart_dev bdev = {.stp_cursor = 2, .stp_full_set = true,
			.serdev = &serdev, .tx_state = 1UL << BTMTKUART_TX_WAIT_VND_EVT};
		struct hci_dev hdev = {.driver = &bdev};

		bdev.hdev = &hdev;
		btmtkuart_recv(&hdev, frame, split);
		btmtkuart_recv(&hdev, frame + split, sizeof(frame) - split);
		assert(bdev.tx_state == 0 && serdev.ack_count == 1);
		check_long_calibration(&bdev, frame + 4);
	}
	for (size_t index = 0; index < sizeof(chunks) / sizeof(chunks[0]); index++) {
		feed_wmt(&fragmented, frame + offset, chunks[index]);
		offset += chunks[index];
	}
	assert(offset == sizeof(frame));
	check_long_calibration(&fragmented, frame + 4);
	for (size_t index = 0; index < sizeof(frame); index++)
		feed_wmt(&bytewise, frame + index, 1);
	check_long_calibration(&bytewise, frame + 4);
}

static void test_wmt_capacity(void)
{
	u8 data[9] = {0};
	struct btmtkuart_dev bdev = {.evt_skb = bt_skb_alloc(8, GFP_ATOMIC)};

	assert(btmtkuart_recv_wmt(&bdev, data, sizeof(data)) == -EMSGSIZE);
	assert(bdev.evt_skb->len == 0);
	free(bdev.evt_skb);
}

static void test_sync_train_capability(void)
{
	for (unsigned int feature = 0; feature < 2; feature++) {
		for (unsigned int command = 0; command < 2; command++) {
			struct hci_dev hdev = {0};

			hdev.features[2][0] = feature ? 0x05 : 0x01;
			hdev.commands[31] = command ? 0x80 : 0;
			sync_command_count = 0;
			sync_command_result = -EIO;
			assert(hci_read_sync_train_params_sync(&hdev) ==
			       (feature && command ? -EIO : 0));
			assert(sync_command_count == (feature && command));
			sync_command_result = 0;
			assert(hci_read_sync_train_params_sync(&hdev) == 0);
		}
	}
}

static void test_h4_error_recovery(void)
{
	const u8 frames[] = {
		0x80, 0, 1, 0x81, 0xff, 0, 0,
		0x88, 0, 7, 0x8f, 4, 0x0e, 4, 1, 3, 0x0c, 0, 0, 0,
	};
	struct serdev_device serdev = {0};
	struct btmtkuart_dev bdev = {.stp_cursor = 2, .stp_full_set = true,
				   .serdev = &serdev};
	struct hci_dev hdev = {.driver = &bdev};

	bdev.hdev = &hdev;
	h4_frame_count = 0;
	btmtkuart_recv(&hdev, frames, sizeof(frames));
	assert(h4_frame_count == 2);
	assert(serdev.ack_count == 2 && bdev.stp_txack == 1);
	assert(bdev.rx_skb == NULL && bdev.stp_dlen == 0);
}

int main(void)
{
	assert(btmtkuart_stp_crc((const u8 *)"123456789", 9) == 0xbb3d);
	test_hci_frame(false, 16);
	test_hci_frame(true, 16);
	test_hci_frame(true, 1);
	test_wmt_frame();
	test_fragmented_sequence_wrap();
	test_stp_header_resync();
	test_calibration_result();
	test_long_calibration();
	test_wmt_capacity();
	test_sync_train_capability();
	test_h4_error_recovery();
	puts("PASS: HCI/WMT, headroom, ACKs, sequence wrap, 558-byte calibration, bounds, capabilities, H4/header recovery");
	return 0;
}
