// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Independent SPI memory model and fault injection for the actual driver. */
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int irqreturn_t;
#define BIT(n) (1U << (n))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define max_t(t, a, b) max((t)(a), (t)(b))
#define clamp_val(v, lo, hi) min(max(v, lo), hi)
#define round_down(v, a) ((v) & ~((__typeof__(v))(a) - 1))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define IRQ_HANDLED 1
#define MT_TOOL_FINGER 0
#define ABS_MT_TOUCH_MAJOR 1
#define ABS_MT_PRESSURE 2
#define dev_err(...) ((void)0)
#define dev_err_ratelimited(...) ((void)0)
#define dev_warn(...) ((void)0)

struct mutex { bool locked; };
static struct mutex *lock_mutex(struct mutex *mutex)
{
	assert(!mutex->locked);
	mutex->locked = true;
	return mutex;
}
static void unlock_mutex(struct mutex **mutex) { assert((*mutex)->locked); (*mutex)->locked = false; }
#define guard(name) struct mutex *guarded __attribute__((cleanup(unlock_mutex))) = lock_mutex
struct device { void *data; };
struct spi_device { struct device dev; int irq; };
struct spi_transfer { const void *tx_buf; void *rx_buf; size_t len; };
struct gpio_desc { int value; };
struct regulator_bulk_data { const char *supply; void *consumer; };
struct drm_panel_follower;
struct drm_panel_follower_funcs {
	int (*panel_prepared)(struct drm_panel_follower *);
	int (*panel_unpreparing)(struct drm_panel_follower *);
};
struct drm_panel_follower { const struct drm_panel_follower_funcs *funcs; };
struct touchscreen_properties { unsigned int max_x, max_y; };
struct firmware { size_t size; const u8 *data; };
struct mock_slot { bool active; unsigned int x, y, pressure, width; };
struct input_dev {
	struct mutex mutex;
	void *data;
	unsigned int slot, frames;
	struct mock_slot slots[10];
};
static void *input_get_drvdata(struct input_dev *input) { return input->data; }
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
static void *spi_get_drvdata(struct spi_device *spi) { return spi->dev.data; }
static u32 get_unaligned_le32(const void *pointer)
{
	const u8 *p = pointer;
	return p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
static void put_unaligned_le32(u32 value, void *pointer)
{
	u8 *p = pointer;
	for (unsigned int i = 0; i < 4; i++)
		p[i] = value >> (i * 8);
}

/* DRIVER_TYPES */

static u8 memory[0x800000], original[NT36672C_FW_MAX_SIZE], mutated[NT36672C_FW_MAX_SIZE];
static size_t firmware_size, transfer_limit;
static unsigned int calls, fail_at, boot_count, enable_count, disable_count, wait_ms;
static u32 page;
static bool irq_enabled, powered, power_failure, bad_id, bad_crc, timeout, bad_version;
static bool persistent_failure;
static struct nt36672c_ts *current;

static int bus_call(size_t size)
{
	assert(size <= transfer_limit);
	calls++;
	if (fail_at && (calls == fail_at || (persistent_failure && calls >= fail_at)))
		return -EIO;
	return 0;
}

static int spi_write(struct spi_device *spi, const void *buffer, size_t size)
{
	const u8 *data = buffer;
	u32 address;
	int error = bus_call(size);
	if (error)
		return error;
	if (data[0] == 0xff) {
		assert(size == 3);
		page = ((u32)data[1] << 15) | ((u32)data[2] << 7);
		return 0;
	}
	assert(data[0] & 0x80);
	address = page | (data[0] & 0x7f);
	assert(address + size - 1 <= sizeof(memory));
	memcpy(memory + address, data + 1, size - 1);
	if (address == NT36672C_SW_RESET && data[1] == 0x69)
		memory[NT36672C_RESET_STATE] = 0;
	if (address == NT36672C_BOOT_READY && data[1] == 1) {
		boot_count++;
		memory[NT36672C_RESET_STATE] = timeout ? 0 : 0xa1;
		memory[NT36672C_CRC_STATUS] = bad_crc ? 5 : 4;
		memcpy(memory + NT36672C_ILM_RESULT_CRC, memory + NT36672C_ILM_GOLDEN_CRC, 4);
		memcpy(memory + NT36672C_DLM_RESULT_CRC, memory + NT36672C_DLM_GOLDEN_CRC, 4);
		memory[NT36672C_FW_INFO] = current->layout.version + bad_version;
		memory[NT36672C_FW_INFO + 1] = 0xff - memory[NT36672C_FW_INFO];
	}
	return 0;
}

static int spi_sync_transfer(struct spi_device *spi, struct spi_transfer *transfers, unsigned int count)
{
	struct spi_transfer *transfer = &transfers[0];
	const u8 *tx = transfer->tx_buf;
	u8 *rx = transfer->rx_buf;
	u32 address = page | tx[0];
	int error;
	assert(count == 1 && transfer->len >= 2 && tx[0] < 0x80 && !tx[1]);
	error = bus_call(transfer->len);
	if (error)
		return error;
	assert(address + transfer->len - 2 <= sizeof(memory));
	rx[0] = 0xde;
	rx[1] = 0xad;
	memcpy(rx + 2, memory + address, transfer->len - 2);
	if (address == NT36672C_CHIP_ID && bad_id)
		rx[2] = 0xff;
	return 0;
}

static void usleep_range(unsigned int low, unsigned int high) { wait_ms += low / 1000; }
static int gpiod_direction_output(struct gpio_desc *gpio, int value) { gpio->value = value; return 0; }
static void gpiod_set_value_cansleep(struct gpio_desc *gpio, int value) { gpio->value = value; }
static int regulator_bulk_enable(unsigned int count, struct regulator_bulk_data *supplies)
{
	assert(!irq_enabled && !powered);
	if (power_failure)
		return -EIO;
	powered = true;
	return 0;
}
static int regulator_bulk_disable(unsigned int count, struct regulator_bulk_data *supplies)
{
	assert(!irq_enabled && powered);
	powered = false;
	return 0;
}
static void enable_irq(int irq) { assert(!irq_enabled && powered); irq_enabled = true; enable_count++; }
static void disable_irq(int irq) { assert(irq_enabled); irq_enabled = false; disable_count++; }
static void input_mt_slot(struct input_dev *input, unsigned int slot) { assert(slot < 10); input->slot = slot; }
static void input_mt_report_slot_state(struct input_dev *input, int tool, bool active)
{
	input->slots[input->slot].active = active;
}
static void touchscreen_report_pos(struct input_dev *input, const struct touchscreen_properties *prop,
				   unsigned int x, unsigned int y, bool multitouch)
{
	assert(x <= prop->max_x && y <= prop->max_y);
	input->slots[input->slot].x = x;
	input->slots[input->slot].y = y;
}
static void input_report_abs(struct input_dev *input, int code, unsigned int value)
{
	if (code == ABS_MT_PRESSURE)
		input->slots[input->slot].pressure = value;
	else {
		assert(code == ABS_MT_TOUCH_MAJOR);
		input->slots[input->slot].width = value;
	}
}
static void input_mt_sync_frame(struct input_dev *input) { }
static void input_sync(struct input_dev *input) { input->frames++; }

/* DRIVER_FUNCTIONS */

static struct spi_device spi;
static struct gpio_desc gpio;
static struct input_dev input;
static struct firmware firmware;
static struct nt36672c_ts ts;
static u8 tx_buf[NT36672C_TRANSFER_SIZE + 2], rx_buf[NT36672C_TRANSFER_SIZE + 2];

static void setup(void)
{
	memset(memory, 0, sizeof(memory));
	memset(&input, 0, sizeof(input));
	memset(&ts, 0, sizeof(ts));
	calls = fail_at = boot_count = enable_count = disable_count = wait_ms = 0;
	irq_enabled = powered = power_failure = bad_id = bad_crc = timeout = bad_version = false;
	persistent_failure = false;
	transfer_limit = sizeof(tx_buf);
	firmware = (struct firmware){firmware_size, original};
	spi = (struct spi_device){.dev.data = &ts, .irq = 14};
	input.data = &ts;
	ts = (struct nt36672c_ts){.spi = &spi, .input = &input, .reset = &gpio,
		.firmware = &firmware, .tx_buf = tx_buf, .rx_buf = rx_buf,
		.write_size = 256, .read_size = 256, .prop = {1079, 2399}};
	current = &ts;
	assert(!nt36672c_parse_firmware(original, firmware_size, &ts.layout));
	const u8 id[6] = {0x0c, 0, 0, 0x72, 0x66, 3};
	memcpy(memory + NT36672C_CHIP_ID, id, sizeof(id));
}

static void checksum(u8 *data)
{
	u32 sum = firmware_size - 5;
	for (size_t i = 0; i < firmware_size - 4; i++)
		sum += data[i];
	put_unaligned_le32(-sum, data + firmware_size - 4);
}

static void mutate_word(unsigned int offset, u32 value, int expected)
{
	memcpy(mutated, original, firmware_size);
	put_unaligned_le32(value, mutated + offset);
	checksum(mutated);
	assert(nt36672c_parse_firmware(mutated, firmware_size, &ts.layout) == expected);
}

static u32 random_state = 1;
static u32 next_random(void) { random_state ^= random_state << 13; random_state ^= random_state >> 17; random_state ^= random_state << 5; return random_state; }

static void test_firmware(void)
{
	setup();
	assert(ts.layout.version == 4 && ts.layout.count == 15);
	assert(ts.layout.parts[0].bin_addr == 0x100 && ts.layout.parts[0].size == 0x12cc7);
	assert(ts.layout.parts[1].bin_addr == 0x18000 && ts.layout.parts[1].sram_addr == 0x27040);
	assert(ts.layout.parts[14].bin_addr == 0 && ts.layout.parts[14].size == 0xff);
	for (size_t size = 0; size < NT36672C_FW_SECTOR_SIZE + 4; size++)
		assert(nt36672c_parse_firmware(original, size, &ts.layout) == -EINVAL);
	assert(nt36672c_parse_firmware(original, NT36672C_FW_MAX_SIZE + 1, &ts.layout) == -EINVAL);
	assert(nt36672c_parse_firmware(original, firmware_size - 1, &ts.layout) == -EBADMSG);
	memcpy(mutated, original, firmware_size);
	mutated[0x1234] ^= 1;
	assert(nt36672c_parse_firmware(mutated, firmware_size, &ts.layout) == -EBADMSG);
	mutate_word(0, 0, -EINVAL);
	mutate_word(0, 0x101, -EINVAL);
	mutate_word(0, 0xfffffff0, -EINVAL);
	mutate_word(0, 0x1000, -EINVAL);
	mutate_word(8, 0, -EINVAL);
	mutate_word(8, 0x20000, -EINVAL);
	mutate_word(12, 0x20000, -EINVAL);
	mutate_word(16, NT36672C_SRAM_END, -EINVAL);
	mutate_word(16, 0x2007f, -EINVAL);
	mutate_word(0xf4, 0xffffffff, -EINVAL);
	mutate_word(0xf8, 0x1ffff, -EINVAL); /* size+1 would pass the end flag */
	memcpy(mutated, original, firmware_size);
	mutated[0x1f001] ^= 1;
	checksum(mutated);
	assert(nt36672c_parse_firmware(mutated, firmware_size, &ts.layout) == -EBADMSG);
	memcpy(mutated, original, firmware_size);
	memcpy(mutated + 0x1fffd, "BAD", 3);
	checksum(mutated);
	assert(nt36672c_parse_firmware(mutated, firmware_size, &ts.layout) == -EINVAL);
	memcpy(mutated, original, firmware_size);
	mutated[0x28] = 0x11;
	put_unaligned_le32(0x2c000, mutated + 0x18000);
	put_unaligned_le32(15, mutated + 0x18004);
	put_unaligned_le32(0x1d000, mutated + 0x18008);
	checksum(mutated);
	assert(!nt36672c_parse_firmware(mutated, firmware_size, &ts.layout));
	assert(ts.layout.count == 16 && ts.layout.parts[15].size == 15);
	for (unsigned int i = 0; i < 3000; i++) {
		memcpy(mutated, original, firmware_size);
		unsigned int offset = (next_random() % 64) * 4;
		put_unaligned_le32(next_random(), mutated + offset);
		checksum(mutated);
		nt36672c_parse_firmware(mutated, firmware_size, &ts.layout);
	}
	assert(!calls);
	puts("PASS: real BOE firmware, checksums, headers, overlays, overflow/truncation cases, 3000 mutations");
}

static void packet_checksum(u8 *packet)
{
	u8 sum = 0;
	for (unsigned int i = 0; i < 64; i++)
		sum += packet[i];
	packet[64] = -sum;
}

static void point(u8 *packet, unsigned int record, unsigned int id, unsigned int state,
		  unsigned int x, unsigned int y, unsigned int pressure)
{
	u8 *p = packet + record * 6;
	p[0] = (id << 3) | state;
	p[1] = x >> 4;
	p[2] = y >> 4;
	p[3] = (x << 4) | (y & 15);
	p[4] = 0;
	p[5] = pressure;
	if (record < 2)
		packet[62 + record] = pressure >> 8;
	packet_checksum(packet);
}

static void test_frames(void)
{
	u8 packet[65] = {};
	struct nt36672c_frame frame;
	assert(!nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame));
	for (unsigned int i = 0; i < 10; i++)
		point(packet, i, 10 - i, i % 2 + 1, i ? 1079 : 0, i ? 2399 : 0, i ? 65535 : 0);
	assert(!nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame));
	for (unsigned int i = 0; i < 10; i++)
		assert(frame.points[i].active && frame.points[i].width == 1);
	assert(frame.points[9].pressure == 1 && frame.points[8].pressure == 1000);
	assert(frame.points[7].pressure == 255);
	point(packet, 0, 10, 1, 1080, 2400, 1);
	assert(!nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame));
	assert(!frame.points[9].active);
	point(packet, 0, 9, 2, 0, 0, 1);
	assert(nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame) == -EBADMSG);
	memset(packet, 0, sizeof(packet));
	for (unsigned int i = 0; i < 65; i++) {
		packet[i] ^= 1;
		assert(nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame) == -EBADMSG);
		packet[i] ^= 1;
	}
	for (unsigned int size = 0; size < 65; size++)
		assert(nt36672c_decode_frame(packet, size, 1079, 2399, &frame) == -EINVAL);
	memset(packet, 0x77, 6);
	assert(nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame) == -EHOSTDOWN);
	for (unsigned int i = 0; i < 6; i++)
		packet[i] = i % 2 ? 0xfd : 0xfe;
	assert(nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame) == -EHOSTDOWN);
	for (unsigned int i = 0; i < 10000; i++) {
		for (unsigned int j = 0; j < 64; j++)
			packet[j] = next_random();
		packet_checksum(packet);
		int error = nt36672c_decode_frame(packet, sizeof(packet), 1079, 2399, &frame);
		if (!error)
			for (unsigned int j = 0; j < 10; j++)
				if (frame.points[j].active)
					assert(frame.points[j].x <= 1079 && frame.points[j].y <= 2399);
	}
	puts("PASS: ten contacts, edge coordinates, pressure extensions, checksum/recovery patterns, 10000 packets");
}

static void test_transport_and_upload(void)
{
	const unsigned int sizes[] = {64, 66, 127, 128, 255, 256};
	for (unsigned int i = 0; i < ARRAY_SIZE(sizes); i++) {
		setup();
		ts.write_size = sizes[i];
		transfer_limit = sizes[i] + 1;
		ts.read_size = transfer_limit - 2;
		u8 payload[600];
		for (unsigned int j = 0; j < sizeof(payload); j++)
			payload[j] = j ^ 0x5a;
		assert(!nt36672c_write(&ts, 0x20000, payload, sizeof(payload)));
		assert(!memcmp(memory + 0x20000, payload, sizeof(payload)));
		assert(memory[0x1ffff] == 0 && memory[0x20000 + sizeof(payload)] == 0);
		u8 readback[32];
		assert(!nt36672c_read(&ts, 0x20000, readback, sizeof(readback)));
		assert(!memcmp(readback, payload, sizeof(readback)));
		unsigned int before = calls;
		assert(nt36672c_read(&ts, 0x20000, readback, ts.read_size + 1) == -EINVAL);
		assert(nt36672c_write(&ts, 0x2007f, payload, 1) == -EINVAL);
		assert(calls == before);
	}
	setup();
	assert(!nt36672c_identify(&ts));
	memory[NT36672C_CHIP_ID + 1] = 0xff;
	memory[NT36672C_CHIP_ID + 2] = 0xaa;
	assert(!nt36672c_identify(&ts)); /* These two trim bytes are not identity bits. */
	assert(!nt36672c_upload_once(&ts));
	assert(boot_count == 1);
	for (unsigned int i = 0; i < ts.layout.count; i++) {
		struct nt36672c_partition *p = &ts.layout.parts[i];
		if (p->size)
			assert(!memcmp(memory + p->sram_addr, original + p->bin_addr, p->size + 1));
	}
	assert(get_unaligned_le32(memory + NT36672C_ILM_DEST) % 0x1000000 == 0);
	assert((get_unaligned_le32(memory + NT36672C_DLM_DEST) & 0xffffff) == 0x27040);
	assert((get_unaligned_le32(memory + NT36672C_ILM_LENGTH) & 0x1ffff) == 0x12cc7);
	assert(memory[NT36672C_CRC_ENABLE] & 0x80);
	const unsigned int id_bytes[] = {0, 3, 4, 5};
	for (unsigned int i = 0; i < ARRAY_SIZE(id_bytes); i++) {
		setup();
		memory[NT36672C_CHIP_ID + id_bytes[i]] ^= 1;
		assert(nt36672c_identify(&ts) == -ENODEV && !boot_count);
	}
	setup();
	assert(!nt36672c_upload_once(&ts));
	unsigned int total = calls;
	for (unsigned int failure = 1; failure <= total; failure++) {
		setup();
		fail_at = failure;
		assert(nt36672c_upload_once(&ts) == -EIO);
		assert(calls == failure); /* Every failing SPI call stops this attempt. */
	}
	setup();
	bad_crc = true;
	assert(nt36672c_upload(&ts) == -EBADMSG && boot_count == 3);
	setup();
	bad_version = true;
	assert(nt36672c_upload_once(&ts) == -EBADMSG);
	setup();
	timeout = true;
	assert(nt36672c_upload_once(&ts) == -ETIMEDOUT && wait_ms >= 1000);
	setup();
	assert(!nt36672c_upload_once(&ts));
	memory[NT36672C_ILM_RESULT_CRC] ^= 1;
	assert(nt36672c_check_boot(&ts) == -EBADMSG);
	memory[NT36672C_ILM_RESULT_CRC] ^= 1;
	memory[NT36672C_DLM_RESULT_CRC] ^= 1;
	assert(nt36672c_check_boot(&ts) == -EBADMSG);
	printf("PASS: page/dummy/chunk SPI format, real SRAM payload, CRC startup, %u injected bus failures\n", total);
}

static void close_input(void)
{
	lock_mutex(&input.mutex);
	nt36672c_close(&input);
	struct mutex *lock = &input.mutex;
	unlock_mutex(&lock);
}

static int open_input(void)
{
	lock_mutex(&input.mutex);
	int error = nt36672c_open(&input);
	struct mutex *lock = &input.mutex;
	unlock_mutex(&lock);
	return error;
}

static void test_lifecycle(void)
{
	setup();
	assert(nt36672c_panel_funcs.panel_prepared == nt36672c_panel_prepared);
	assert(!open_input() && ts.opened && !ts.running && !calls);
	assert(!nt36672c_panel_prepared(&ts.follower));
	assert(ts.running && irq_enabled && powered && !input.mutex.locked);
	unsigned int before = calls;
	assert(!nt36672c_panel_prepared(&ts.follower) && calls == before);
	u8 packet[65] = {};
	point(packet, 0, 1, 1, 100, 200, 500);
	memcpy(memory + NT36672C_EVENT_BUF, packet, sizeof(packet));
	assert(nt36672c_irq(14, &ts) == IRQ_HANDLED);
	assert(input.slots[0].active && input.slots[0].pressure == 500);
	memory[NT36672C_EVENT_BUF + 64] ^= 1;
	nt36672c_irq(14, &ts);
	assert(!input.slots[0].active);
	memset(memory + NT36672C_EVENT_BUF, 0x77, 6);
	before = boot_count;
	for (unsigned int i = 0; i < 12; i++)
		nt36672c_irq(14, &ts);
	assert(boot_count == before + 1 && ts.recovery_count == 5);
	assert(!nt36672c_panel_unpreparing(&ts.follower));
	assert(!ts.running && !irq_enabled && !powered && gpio.value == 1);
	assert(!nt36672c_suspend(&spi.dev));
	assert(!nt36672c_panel_prepared(&ts.follower));
	assert(!ts.running && ts.panel_prepared);
	assert(!nt36672c_resume(&spi.dev) && ts.running);
	assert(!nt36672c_panel_unpreparing(&ts.follower));
	assert(!nt36672c_resume(&spi.dev) && !ts.running);
	assert(!nt36672c_panel_prepared(&ts.follower) && ts.running);
	nt36672c_shutdown(&spi);
	assert(!ts.running && ts.suspended && enable_count == disable_count);
	close_input();
	assert(!ts.opened);

	for (unsigned int mode = 0; mode < 4; mode++) {
		setup();
		ts.panel_prepared = true;
		if (mode == 0)
			power_failure = true;
		if (mode == 1)
			bad_id = true;
		if (mode == 2)
			bad_crc = true;
		if (mode == 3)
			fail_at = 1;
		assert(open_input() < 0);
		assert(!ts.opened && !ts.running && !powered && !irq_enabled && gpio.value == 1);
		assert(!enable_count && !input.mutex.locked);
	}
	puts("PASS: input/panel/PM ordering, IRQ release and bounded recovery, shutdown, startup rollback");
}

int main(int argc, char **argv)
{
	assert(argc == 2);
	FILE *file = fopen(argv[1], "rb");
	assert(file);
	firmware_size = fread(original, 1, sizeof(original), file);
	assert(feof(file) && firmware_size == 139264);
	fclose(file);
	test_firmware();
	test_frames();
	test_transport_and_upload();
	test_lifecycle();
	return 0;
}
