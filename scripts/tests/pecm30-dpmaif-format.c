#include <assert.h>
#include <endian.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint32_t __le32;

#define BIT(bit) (1U << (bit))
#define GENMASK(high, low) ((UINT32_MAX >> (31 - (high))) & (UINT32_MAX << (low)))
#define FIELD_PREP(mask, value) (((u32)(value) << __builtin_ctz(mask)) & (mask))
#define FIELD_GET(mask, value) (((value) & (mask)) >> __builtin_ctz(mask))
#define cpu_to_le32(value) htole32(value)
#define le32_to_cpu(value) le32toh(value)

#include "format.inc"
#include "vendor.inc"

_Static_assert(sizeof(struct pecm30_dpmaif_drb) == 8, "DRB size");
_Static_assert(sizeof(struct pecm30_dpmaif_bat) == 8, "BAT size");
_Static_assert(sizeof(struct pecm30_dpmaif_pit) == 16, "MT6297 PIT size");
_Static_assert(sizeof(struct vendor_dpmaifq_normal_pit) == 16, "official PIT size");
_Static_assert(sizeof(struct vendor_dpmaifq_msg_pit) == 16, "official message PIT size");

static unsigned int checks;

static void check_tx(void)
{
	const u64 addresses[] = {0, 0x88000000, 0x1234567800, 0xffffffff00};
	struct pecm30_dpmaif_drb entries[2], before[2];
	struct pecm30_dpmaif_bat bat;
	const unsigned char fixture[] = {
		0x05, 0x00, 0x2c, 0x00, 0x00, 0x00, 0x03, 0x00,
		0x00, 0x12, 0x2c, 0x00, 0x00, 0x78, 0x56, 0x34,
	};

	assert(!pecm30_dpmaif_encode_tx(entries, 0x1234567800, 44, 3));
	assert(!memcmp(entries, fixture, sizeof(fixture)));
	for (unsigned int sample = 0; sample < sizeof(addresses) / sizeof(addresses[0]); sample++) {
		for (unsigned int channel = 0; channel < 256; channel++) {
			for (unsigned int length = 1; length <= 1500; length += 17) {
				u64 address = addresses[sample];
				struct vendor_dpmaif_drb_msg message = {
					.dtyp = 1, .c_bit = 1, .packet_len = length,
					.channel_id = channel,
				};
				struct vendor_dpmaif_drb_pd payload = {
					.data_addr_ext = address >> 32,
					.data_len = length, .p_data_addr = address,
				};

				if (!pecm30_dpmaif_dma_range_valid(address, length))
					continue;
				assert(!pecm30_dpmaif_encode_tx(entries, address, length, channel));
				assert(!memcmp(&entries[0], &message, sizeof(message)));
				assert(!memcmp(&entries[1], &payload, sizeof(payload)));
				checks++;
			}
		}
	}
	assert(!pecm30_dpmaif_encode_bat(&bat, 0x1234567800, 1664));
	struct vendor_dpmaif_bat_t expected = {
		.p_buffer_addr = 0x34567800, .buffer_addr_ext = 0x12,
	};
	assert(!memcmp(&bat, &expected, sizeof(bat)));
	memcpy(before, entries, sizeof(before));
	assert(pecm30_dpmaif_encode_tx(entries, 0, 0, 0) == -EINVAL);
	assert(pecm30_dpmaif_encode_tx(entries, 0, 1501, 0) == -EINVAL);
	assert(pecm30_dpmaif_encode_tx(entries, 0, 44, 256) == -EINVAL);
	assert(pecm30_dpmaif_encode_tx(entries, 1ULL << 40, 44, 0) == -ERANGE);
	assert(pecm30_dpmaif_encode_tx(entries, PECM30_DPMAIF_DMA_MAX, 2, 0) == -ERANGE);
	assert(!memcmp(before, entries, sizeof(before)));
	assert(pecm30_dpmaif_encode_bat(&bat, PECM30_DPMAIF_DMA_MAX, 1664) == -ERANGE);
	assert(pecm30_dpmaif_encode_bat(&bat, 0, 0) == -ERANGE);
}

static void check_rx(void)
{
	struct pecm30_dpmaif_pit pit;
	struct pecm30_dpmaif_rx_info info;
	u32 offset;

	for (unsigned int buffer_id = 0; buffer_id < PECM30_DPMAIF_BAT_ENTRIES; buffer_id++) {
		struct vendor_dpmaifq_normal_pit expected = {
			.c_bit = buffer_id & 1, .buffer_type = (buffer_id >> 1) & 1,
			.buffer_id = buffer_id, .data_len = 44,
			.p_data_addr = 0x34567840, .data_addr_ext = 0x12,
			.pit_seq = buffer_id,
		};

		memcpy(&pit, &expected, sizeof(pit));
		memset(&info, 0xff, sizeof(info));
		pecm30_dpmaif_decode_pit(&pit, &info);
		assert(!info.message && !info.ignore && !info.drop && !info.error);
		assert(info.continued == !!expected.c_bit);
		assert(info.fragment == !!expected.buffer_type);
		assert(info.buffer_id == buffer_id && info.length == 44);
		assert(info.sequence == buffer_id && info.address == 0x1234567840);
		assert(!pecm30_dpmaif_rx_bounds(&info, 0x1234567800, 1664, &offset));
		assert(offset == 64);
		checks++;
	}
	for (unsigned int channel = 0; channel < 256; channel++) {
		for (unsigned int flags = 0; flags < 16; flags++) {
			struct vendor_dpmaifq_msg_pit expected = {
				.packet_type = 1, .c_bit = 1, .check_sum = flags & 3,
				.error_bit = (flags >> 2) & 1, .dp = (flags >> 3) & 1,
				.channel_id = channel, .pit_seq = 65535,
			};

			memcpy(&pit, &expected, sizeof(pit));
			pecm30_dpmaif_decode_pit(&pit, &info);
			assert(info.message && info.continued && !info.ignore);
			assert(info.channel == channel && info.checksum == expected.check_sum);
			assert(info.error == !!expected.error_bit && info.drop == !!expected.dp);
			assert(info.sequence == 65535 && !info.address && !info.length);
			assert(pecm30_dpmaif_rx_bounds(&info, 0, 1664, &offset) == -EINVAL);
			checks++;
		}
	}
	pit.word[3] = cpu_to_le32(PECM30_DPMAIF_PIT_IGNORE | 42);
	pecm30_dpmaif_decode_pit(&pit, &info);
	assert(info.ignore && info.sequence == 42 && !info.address && !info.length);
	memset(&pit, 0, sizeof(pit));
	pecm30_dpmaif_decode_pit(&pit, &info);
	assert(!info.ignore && !info.message && !info.length && !info.sequence);
	assert(pecm30_dpmaif_rx_bounds(&info, 0x1ba80a800, 1664, &offset) == -EINVAL);
	info = (struct pecm30_dpmaif_rx_info) {.address = 0x1000, .length = 44};
	assert(!pecm30_dpmaif_rx_bounds(&info, 0x1000, 44, &offset));
	assert(offset == 0);
	assert(pecm30_dpmaif_rx_bounds(&info, 0x1000, 43, &offset) == -ERANGE);
	assert(pecm30_dpmaif_rx_bounds(&info, 0x1001, 1664, &offset) == -EINVAL);
	assert(pecm30_dpmaif_rx_bounds(&info, 0x800, 44, &offset) == -ERANGE);
	info.address = 1ULL << 40;
	assert(pecm30_dpmaif_rx_bounds(&info, 0, 1664, &offset) == -EINVAL);
	info.address = 0x1000;
	info.buffer_id = 8192;
	assert(pecm30_dpmaif_rx_bounds(&info, 0x1000, 1664, &offset) == -EINVAL);
	info.buffer_id = 0;
	info.length = 0;
	assert(pecm30_dpmaif_rx_bounds(&info, 0x1000, 1664, &offset) == -EINVAL);
}

static void check_indices(void)
{
	u32 index = UINT32_MAX;

	for (u32 word_index = 0; word_index < PECM30_DPMAIF_DRB_ENTRIES * 2; word_index++) {
		int result = pecm30_dpmaif_drb_index(word_index, &index);

		if (word_index & 1)
			assert(result == -EINVAL);
		else
			assert(!result && index == word_index / 2);
		checks++;
	}
	assert(pecm30_dpmaif_drb_index(4096, &index) == -EINVAL);
	assert(pecm30_dpmaif_drb_index(UINT32_MAX, &index) == -EINVAL);
}

int main(void)
{
	assert(__BYTE_ORDER == __LITTLE_ENDIAN);
	check_tx();
	check_rx();
	check_indices();
	printf("MT6297 descriptor checks: %u passed\n", checks);
	return 0;
}
