static int request(unsigned int interface, unsigned int queue, u32 length, u32 count)
{
	u32 packet[11] = { [8] = 8, [9] = interface, [10] = queue };
	u32 actual_interface = U32_MAX, actual_queue = U32_MAX;
	int result = rpc_lhif_remap(packet, length, count, &actual_interface, &actual_queue);

	if (length == 36 && count == 1) {
		assert(actual_interface == interface);
		assert(actual_queue == queue);
	}
	return result;
}

static void check_ims_rpc(void)
{
	struct net private = { .ns = { .inum = 42 } };
	struct net_device netdev = { .network = &private, .netns_immutable = true,
		.reg_state = NETREG_REGISTERED, .ifindex = 2 };
	struct platform_device platform = {0};
	struct dpmaif_device device = { .hw = hardware(), .platform = &platform,
		.netdev = &netdev, .ims_net = &private, .irq_enabled = true,
		.hardware_touched = true, .pinned = true };
	char receipt[256];
	u32 previous_writes = writes;
	struct sk_buff unexpected = {0};

	ims_only = true;
	dpmaif = &device;
	assert(request(0, 3, 36, 1) == -ENODEV);
	mapping_available = true;
	assert(request(0, 3, 36, 1) == -ENETDOWN);
	running = true;
	assert(request(0, 2, 36, 1) == -EOPNOTSUPP);
	assert(mapping_puts == 2);
	assert(request(1, 3, 36, 1) == -EOPNOTSUPP);
	assert(request(0, 4, 36, 1) == -EOPNOTSUPP);
	assert(request(0, 3, 35, 1) == -EINVAL);
	assert(request(0, 3, 36, 2) == -EINVAL);
	assert(mapping_puts == 2);
	device.ims_net = &init_net;
	assert(request(0, 3, 36, 1) == -EPERM);
	assert(dpmaif_get_ims_binding(receipt, NULL) == -ENODEV);
	device.ims_net = &private;
	netdev.netns_immutable = false;
	assert(request(0, 3, 36, 1) == -EPERM);
	netdev.netns_immutable = true;
	device.pinned = false;
	assert(request(0, 3, 36, 1) == -EPERM);
	device.pinned = true;
	device.guard.source = 1;
	assert(request(0, 3, 36, 1) == -EPERM);
	device.guard.source = 0;
	device.mapping_generation = U32_MAX;
	assert(request(0, 3, 36, 1) == -EBUSY);
	device.mapping_generation = 0;
	assert(!lhif_mapping && !device.tx_queue);
	assert(!request(0, 3, 36, 1));
	assert(lhif_mapping && device.tx_queue == 3 && device.mapping_generation == 1);
	assert(dpmaif_get_ims_binding(receipt, NULL) > 0);
	assert(!strcmp(receipt, "netns=42 ifindex=2 run=1 ready=1 txq=3 generation=1\n"));
	assert(!request(0, 3, 36, 1));
	assert(device.mapping_generation == 2);
	assert(request(0, 2, 36, 1) == -EOPNOTSUPP && device.tx_queue == 3);
	ao[DPMAIF_ULQ_STA0_n(0) / 4] = 2U << 16;
	assert(!dpmaif_transmit(&device));
	ao[DPMAIF_ULQ_STA0_n(3) / 4] = 2U << 16;
	assert(dpmaif_transmit(&device) == -EUCLEAN);
	device.pending.head = &unexpected;
	assert(dpmaif_transmit(&device) == -EPERM);
	assert(request(0, 3, 36, 1) == -EPERM);
	assert(dpmaif_get_ims_binding(receipt, NULL) == -ENODEV);
	device.pending.head = NULL;
	assert(!tx_packets && !probe && writes == previous_writes);
	faulted = true;
	assert(request(0, 3, 36, 1) == -ENETDOWN);
	assert(dpmaif_get_ims_binding(receipt, NULL) > 0 && strstr(receipt, "ready=0"));
	faulted = false;
	assert(dpmaif_hold_locked(&device, 2, &private) == -EPERM);
	netdev.down = true;
	assert(dpmaif_hold_locked(&device, 1, &private) == -EPERM);
	assert(dpmaif_hold_locked(&device, 2, &init_net) == -EPERM);
	assert(!dpmaif_hold_locked(&device, 2, &private));
	assert(device.ims_held && !lhif_mapping && running && device.pinned && device.irq_enabled);
	assert(dpmaif_hold_locked(&device, 2, &private) == -EPERM);
	assert(request(0, 3, 36, 1) == -EPERM);
	assert(dpmaif_get_ims_binding(receipt, NULL) > 0 && strstr(receipt, "ready=0"));
	assert(!tx_packets && !probe && writes == previous_writes);
	ims_only = false;
	lhif_mapping = false;
	running = false;
	dpmaif = NULL;
	puts("IMS RPC/DPMAIF private mapping, receipts, Q3 reclaim selection and zero TX passed");
}

#include "../pecm30-ims-ra-prefix.h"

static void checksum_ra_length(u8 *packet, unsigned int length)
{
	u32 sum = length - 40 + 58;

	packet[5] = length - 40;
	packet[42] = packet[43] = 0;
	for (unsigned int offset = 8; offset < length; offset += 2) {
		sum += (packet[offset] << 8) | packet[offset + 1];
		sum = (sum & 65535) + (sum >> 16);
	}
	packet[42] = (~sum) >> 8;
	packet[43] = ~sum;
}

static void checksum_ra(u8 *packet)
{
	checksum_ra_length(packet, 96);
}

static void check_prefix_policy(const u8 *sample)
{
	u8 packet[120];
	struct pecm30_ims_prefix result;
	const struct pecm30_ims_prefix zero = { 0 };
	static const struct { u8 index, value; } invalid[] = {
		{23, 0}, {23, 1}, {10, 1}, {59, 0xc0}, {59, 0x41}, {68, 1},
		{87, 1}, {88, 25}, {88, 24}, {90, 1}, {94, 4}, {95, 255}
	};

	memcpy(packet, sample, 96);
	assert(!pecm30_ims_prefix_read(packet, 96, &result));
	packet[59] = 0x40;
	checksum_ra(packet);
	assert(pecm30_ims_prefix_read(packet, 96, &result));
	assert(result.valid == 120 && result.preferred == 60 && result.mtu == 1280);
	assert(!memcmp(result.network, packet + 72, 8));
	checksum_ra_length(packet, 88);
	assert(pecm30_ims_prefix_read(packet, 88, &result) && !result.mtu);
	memcpy(packet + 88, packet + 56, 32);
	checksum_ra_length(packet, 120);
	assert(dpmaif_ims_classify(packet, 120) == IMS_RX_RA_PREFIX64);
	assert(!pecm30_ims_prefix_read(packet, 120, &result));
	for (unsigned int index = 0; index < sizeof(invalid) / sizeof(invalid[0]); index++) {
		memcpy(packet, sample, 96);
		packet[59] = 0x40;
		packet[invalid[index].index] = invalid[index].value;
		checksum_ra(packet);
		memset(&result, 0xa5, sizeof(result));
		assert(!pecm30_ims_prefix_read(packet, 96, &result));
		assert(!memcmp(&result, &zero, sizeof(result)));
	}
	puts("IMS single autonomous /64, no on-link or extra options, bounded MTU and failure clear passed");
}

#ifdef PECM30_TEST_IMS_PREFIX
#ifdef PECM30_TEST_IMS_RENEW
#define dpmaif_ra_access(...) dpmaif_ra_access(__VA_ARGS__, 0)
#endif
static void check_prefix_pit(void)
{
	struct net private = { .ns = { .inum = 42 } };
	struct net_device netdev = { .network = &private, .netns_immutable = true,
		.reg_state = NETREG_REGISTERED, .ifindex = 2, .down = true };
	struct platform_device platform = {0};
	struct dpmaif_device device = { .hw = hardware(), .platform = &platform,
		.netdev = &netdev, .ims_net = &private, .irq_enabled = true,
		.hardware_touched = true, .pinned = true };
	struct dpmaif_buffer buffer = { .address = 0x88000000 };
	struct dpmaif_bat_queue *queue = &device.bat[0];
	u32 previous = ra_delivered;

	assert(!start_hardware(&device.hw));
	dpmaif = &device;
	ims_only = running = ims_slaac = true;
	ra_result = 0;
	assert(!request(0, 3, 36, 1));
	device.pit = calloc(PECM30_DPMAIF_PIT_ENTRIES, sizeof(*device.pit));
	for (u32 index = 0; index < 2; index++) {
		device.bat[index].write_index = PECM30_DPMAIF_BAT_ENTRIES - 1;
		device.bat[index].ring = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->ring));
		device.bat[index].buffers = calloc(PECM30_DPMAIF_BAT_ENTRIES, sizeof(*queue->buffers));
	}
	queue->size = 1664;
	buffer.data = calloc(1, queue->size);
	queue->buffers[0] = &buffer;
	memcpy(buffer.data, ra_expected, ra_length);
	device.pit[0].word[0] = cpu_to_le32(3);
	device.pit[1].word[0] = cpu_to_le32(ra_length << 16);
	device.pit[1].word[1] = cpu_to_le32(buffer.address);
	device.pit[1].word[3] = cpu_to_le32(1);
	ao[(0x400 + DPMAIF_AO_DL_PIT_STA2) / 4] = 2;
	assert(!dpmaif_receive(&device));
	assert(device.pit_read == 2 && queue->release_index == 1 && queue->write_index == 0);
	assert(device.guard.rx_bytes == ra_length && !device.rx_packet && !device.rx_generation);
	assert(device.ra.length == ra_length && ra_delivered == previous);
#ifdef PECM30_TEST_IMS_NDOPT
	char expected_info[256];
	const char *accepted = ra_length == 104 ? "both" : ra_length == 88 ? "pio" :
		device.ra.prefix.mtu ? "mtu" : "sllao";

	snprintf(expected_info, sizeof(expected_info),
		 "IMS RX length=%u class=7 channel=0 drop=0 generation=1 held=0 ra=ready-%s\n",
		 ra_length, accepted);
	assert(!strcmp(expected_info, last_info));
#endif
	memset(buffer.data, 0, queue->size);
	netdev.down = false;
	assert(!dpmaif_ra_access(&device, &private, 1, NULL));
	assert(ra_delivered == previous + 1 && netdev.stats.rx_bytes == ra_length);
	assert(!device.guard.tx_bytes && !tx_packets && !tx_bytes);
	free(buffer.data);
	for (u32 index = 0; index < 2; index++) {
		free(device.bat[index].buffers);
		free(device.bat[index].ring);
	}
	free(device.pit);
	ims_only = running = ims_slaac = lhif_mapping = false;
	dpmaif = NULL;
	puts("PIT/BAT to deferred RA delivery with original buffer overwritten and zero TX passed");
}

#ifdef PECM30_TEST_IMS_NDOPT
static void check_nd_options(const u8 *sample)
{
	static const u8 sllao[] = { 1, 1, 2, 0, 0, 0, 0, 2 };
	static const char *orders[] = { "ps", "sp", "psm", "pms", "msp", "mps", "spm", "smp" };
	static const struct { u8 index, value; const char *reason; } invalid[] = {
		{88, 2, "option"}, {89, 0, "class"}, {89, 2, "class"}, {90, 3, "sllao"},
		{59, 0xc0, "onlink"}, {7, 254, "class"}, {39, 2, "class"}, {59, 0x41, "pio"},
		{23, 1, "source"}, {67, 9, "lifetime"}
	};
	const struct pecm30_ims_prefix zero = { 0 };
	struct pecm30_ims_prefix parsed;
	struct pecm30_ims_ra_slot slot = { 0 };
	u8 packet[104];

	for (unsigned int index = 0; index < sizeof(orders) / sizeof(orders[0]); index++) {
		u32 position = 56;

		memcpy(packet, sample, position);
		if (index % 2) {
			packet[24] = 0xfe;
			packet[25] = 0x80;
		}
		for (const char *order = orders[index]; *order; order++) {
			if (*order == 'p') {
				memcpy(packet + position, sample + 56, 32);
				packet[position + 3] = 0x40;
				position += 32;
			} else {
				memcpy(packet + position, *order == 'm' ? sample + 88 : sllao, 8);
				position += 8;
			}
		}
		checksum_ra_length(packet, position);
		assert(dpmaif_ims_classify(packet, position) == IMS_RX_RA_PREFIX64);
		assert(pecm30_ims_prefix_read(packet, position, &parsed));
		assert(parsed.valid == 120 && parsed.preferred == 60 && !memcmp(parsed.network, sample + 72, 8));
		assert(parsed.mtu == (position == 104 ? 1280U : 0U));
		memcpy(ra_expected, packet, position);
		ra_length = position;
		check_prefix_pit();
	}
	memcpy(packet, sample, 88);
	packet[59] = 0x40;
	checksum_ra_length(packet, 88);
	memcpy(ra_expected, packet, 88);
	ra_length = 88;
	check_prefix_pit();
	ra_length = 96;
	memcpy(packet + 88, sllao, 8);
	checksum_ra(packet);
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 4, 100), "ready-sllao"));
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 4, 150), "duplicate"));
	assert(slot.length == 96 && !slot.invalid);
	slot.released = true;
	slot.delivered = 200;
	slot.length = 0;
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 4, 4000000000ULL), "renew"));
	assert(slot.renewal == 4000000000ULL);
	packet[95] ^= 4;
	checksum_ra(packet);
	assert(pecm30_ims_prefix_read(packet, 96, &parsed));
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 4, 5000000000ULL), "changed"));
	assert(slot.invalid && !slot.renewal && !slot.wire_length);
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 4, 5000000001ULL), "closed"));
	for (unsigned int index = 0; index < sizeof(invalid) / sizeof(invalid[0]); index++) {
		struct pecm30_ims_ra_slot rejected = { 0 };
		u8 changed[96];

		memcpy(changed, packet, 96);
		changed[invalid[index].index] = invalid[index].value;
		checksum_ra(changed);
		assert(!strcmp(pecm30_ims_ra_capture(&rejected, changed, 96, 4, 100), invalid[index].reason));
		assert(rejected.invalid && !rejected.length && !rejected.wire_length);
		if (!strcmp(invalid[index].reason, "lifetime"))
			continue;
		memset(&parsed, 0xa5, sizeof(parsed));
		assert(!pecm30_ims_prefix_read(changed, 96, &parsed));
		assert(!memcmp(&parsed, &zero, sizeof(parsed)));
	}
	memcpy(packet + 96, sllao, 8);
	checksum_ra_length(packet, 104);
	assert(!pecm30_ims_prefix_read(packet, 104, &parsed));
	packet[89] = 2;
	checksum_ra_length(packet, 104);
	assert(!pecm30_ims_prefix_read(packet, 104, &parsed));
	memcpy(packet + 88, sample + 88, 8);
	packet[94] = 4;
	checksum_ra(packet);
	assert(!strcmp(pecm30_ims_prefix_rejection(packet, 96, &parsed), "mtu"));
	packet[94] = 5;
	memcpy(packet + 96, sample + 88, 8);
	checksum_ra_length(packet, 104);
	assert(!pecm30_ims_prefix_read(packet, 104, &parsed));
	memcpy(packet + 88, sllao, 8);
	memset(packet + 90, 0, 6);
	checksum_ra(packet);
	assert(!pecm30_ims_prefix_read(packet, 96, &parsed));
	memset(packet + 90, 255, 6);
	checksum_ra(packet);
	assert(!pecm30_ims_prefix_read(packet, 96, &parsed));
	memcpy(packet + 88, sllao, 8);
	packet[56] = 1;
	checksum_ra(packet);
	assert(!pecm30_ims_prefix_read(packet, 96, &parsed));
	puts("IMS 96/104-byte RA: eight option orders, SLLAO identity, duplicates and malformed input passed");
}
#endif

#ifdef PECM30_TEST_IMS_INFINITE
static void check_infinite_prefix(const u8 *sample)
{
	struct pecm30_ims_ra_slot slot = { 0 };
	struct pecm30_ims_prefix prefix;
	u8 packet[96];

	memcpy(packet, sample, sizeof(packet));
	packet[59] = 0x40;
	memset(packet + 60, 0xff, 8);
	checksum_ra(packet);
	assert(pecm30_ims_prefix_read(packet, sizeof(packet), &prefix));
	assert(prefix.preferred == 0xffffffffU && prefix.valid == 0xffffffffU);
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 1, 1), "ready-mtu"));
	assert(!pecm30_ims_ra_current(&slot, 1, 3000000001ULL));
	memset(&slot, 0, sizeof(slot));
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 1, 10), "ready-mtu"));
	slot.released = true;
	slot.length = 0;
	slot.delivered = 20;
	assert(!strcmp(pecm30_ims_ra_capture(&slot, packet, 96, 1, 8000000000ULL), "duplicate"));
	assert(!slot.renewal && slot.received == 10 && pecm30_ims_ra_current(&slot, 1, 86400000000000ULL));
	struct pecm30_ims_ra_slot stale = slot;
	assert(!pecm30_ims_ra_current(&stale, 2, 86400000000000ULL));
	memcpy(ra_expected, packet, sizeof(packet));
	ra_length = sizeof(packet);
	check_prefix_pit();
	packet[67] = 0xfe;
	checksum_ra(packet);
	assert(!pecm30_ims_prefix_read(packet, sizeof(packet), &prefix));
	memset(packet + 60, 0, 8);
	checksum_ra(packet);
	pecm30_ims_ra_capture(&slot, packet, 96, 1, 86400000000001ULL);
	assert(slot.invalid && !slot.released && !slot.wire_length);
	puts("IMS infinite PIO: PIT/BAT, one-shot release, duplicate without renewal, generation, expiry and withdrawal passed");
}
#endif

static void check_prefix_guard(const u8 *sample)
{
	struct net private = { .ns = { .inum = 42 } };
	struct net_device netdev = { .network = &private, .netns_immutable = true,
		.reg_state = NETREG_REGISTERED, .ifindex = 2, .down = true };
	struct dpmaif_device device = { .netdev = &netdev, .ims_net = &private,
		.irq_enabled = true, .hardware_touched = true, .pinned = true };
	struct sk_buff frame = { .len = ra_length, .data = ra_expected };
	char receipt[256];
	u32 initial_writes = writes;

	memcpy(ra_expected, sample, ra_length);
	ra_expected[59] = 0x40;
	checksum_ra(ra_expected);
	dpmaif = &device;
	ims_only = running = true;
	assert(!request(0, 3, 36, 1));
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	assert(!device.ra.length);
	ims_slaac = true;
	device.rx_drop = true;
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	device.rx_drop = false;
	device.rx_generation = 1;
	device.rx_channel = 1;
	dpmaif_ra_receive(&device, &frame);
	device.rx_channel = 0;
	dpmaif_ra_receive(&device, &frame);
	assert(!device.ra.length);
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	assert(device.ra.length == 96 && !ra_delivered);
	assert(dpmaif_ra_access(&device, &private, 1, NULL) == -EPERM);
	netdev.down = false;
	assert(dpmaif_ra_access(&device, &init_net, 0, receipt) == -EPERM);
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0);
	assert(!strcmp(receipt, "ready generation=1 network=20010db800000000 preferred=60 valid=120 mtu=1280 received=100\n"));
	assert(dpmaif_ra_access(&device, &private, 2, NULL) == -EPERM);
	device.guard.tx_bytes = 1;
	assert(dpmaif_ra_access(&device, &private, 1, NULL) == -EPERM);
	device.guard.tx_bytes = 0;
	assert(!dpmaif_ra_access(&device, &private, 1, NULL));
	assert(ra_delivered == 1 && device.ra.released && !device.ra.length);
	assert(dpmaif_ra_access(&device, &private, 1, NULL) == -EPERM);
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0 && !strncmp(receipt, "released ", 9));
#ifdef PECM30_TEST_IMS_RENEW
	test_time += 5000000000ULL;
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0);
	assert(strstr(receipt, "received=100 renew=5000000100\n"));
	assert(dpmaif_ra_access(&device, &private, 1, NULL) == -EPERM);
	assert((dpmaif_ra_access)(&device, &private, 1, NULL, test_time - 1) == -EPERM);
	assert((dpmaif_ra_access)(&device, &private, 2, NULL, test_time) == -EPERM);
	assert((dpmaif_ra_access)(&device, &init_net, 1, NULL, test_time) == -EPERM);
	assert(device.ra.received == 100 && ra_delivered == 1);
	assert(!(dpmaif_ra_access)(&device, &private, 1, NULL, test_time));
	assert(device.ra.received == test_time && ra_delivered == 2 && !device.ra.renewal);
	assert((dpmaif_ra_access)(&device, &private, 1, NULL, test_time) == -EPERM);
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	assert(!device.ra.renewal && !device.ra.invalid);
	test_time += 57000000000ULL;
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0);
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	test_time += 3000000000ULL;
	assert((dpmaif_ra_access)(&device, &private, 1, NULL, device.ra.renewal) == -ESTALE);
#endif
	assert(!request(0, 3, 36, 1));
	device.rx_generation = 1;
	dpmaif_ra_receive(&device, &frame);
	assert(!device.ra.length && dpmaif_ra_access(&device, &private, 2, NULL) == -EAGAIN);
	device.rx_generation = 2;
	dpmaif_ra_receive(&device, &frame);
	test_time += 3000000000ULL;
	assert(dpmaif_ra_access(&device, &private, 2, NULL) == -ESTALE);
	assert(!request(0, 3, 36, 1));
	for (int count = 0; count < 2; count++) {
		device.rx_generation = 3;
		dpmaif_ra_receive(&device, &frame);
	}
#ifdef PECM30_TEST_IMS_RENEW
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0 && device.ra.length == 96);
	ra_expected[23] ^= 4;
	checksum_ra(ra_expected);
	device.rx_generation = 3;
	dpmaif_ra_receive(&device, &frame);
	ra_expected[23] ^= 4;
	checksum_ra(ra_expected);
#endif
	assert(dpmaif_ra_access(&device, &private, 3, NULL) == -ESTALE);
	assert(!request(0, 3, 36, 1));
	device.rx_generation = 4;
	dpmaif_ra_receive(&device, &frame);
	ra_result = 1;
	assert(dpmaif_ra_access(&device, &private, 4, NULL) == -EIO);
	assert(dpmaif_ra_access(&device, &private, 4, NULL) == -ESTALE);
#ifdef PECM30_TEST_IMS_RENEW
	assert(ra_delivered == 3 && netdev.stats.rx_bytes == 192);
	puts("Same RA coalesced, timestamp and owner checked, renewed beyond first lifetime, replay rejected");
#ifdef PECM30_TEST_IMS_FRESH
	ra_result = 0;
	assert(!request(0, 3, 36, 1));
	device.rx_generation = 5;
	dpmaif_ra_receive(&device, &frame);
	test_time += 2400000000ULL;
	device.rx_generation = 5;
	dpmaif_ra_receive(&device, &frame);
	u64 latest = test_time;
	test_time += 1400000000ULL;
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0);
	assert(device.ra.received == latest && !device.ra.released && !device.ra.renewal);
	char offered[256];
	strcpy(offered, receipt);
	device.rx_generation = 5;
	dpmaif_ra_receive(&device, &frame);
	assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0 && !strcmp(receipt, offered));
	assert(!dpmaif_ra_access(&device, &private, 5, NULL));
	assert(dpmaif_ra_access(&device, &private, 5, NULL) == -EPERM);
	assert(ra_delivered == 4 && netdev.stats.rx_bytes == 288);
	for (u32 generation = 6; generation <= 9; generation++) {
		assert(!request(0, 3, 36, 1));
		device.rx_generation = generation;
		dpmaif_ra_receive(&device, &frame);
		if (generation == 6)
			assert(dpmaif_ra_access(&device, &private, 0, receipt) > 0);
		test_time += generation == 7 ? 3000000000ULL : 2400000000ULL;
		if (generation == 8) {
			ra_expected[23] ^= 4;
			checksum_ra(ra_expected);
		}
		device.rx_generation = generation == 9 ? generation - 1 : generation;
		dpmaif_ra_receive(&device, &frame);
		if (generation == 8) {
			ra_expected[23] ^= 4;
			checksum_ra(ra_expected);
		}
		test_time += 800000000ULL;
		assert(dpmaif_ra_access(&device, &private, 0, receipt) == -ESTALE);
		assert(dpmaif_ra_access(&device, &private, generation, NULL) == -ESTALE);
		assert(ra_delivered == 4);
	}
	puts("Unobserved duplicate refreshed; offered, expired, changed and mismatched RA refused");
#endif
#else
	assert(ra_delivered == 2);
#endif
	assert(writes == initial_writes && !tx_packets && !tx_bytes);
	assert(packets_allocated == packets_freed);
	test_time = 100;
	ims_slaac = ims_only = running = lhif_mapping = false;
	dpmaif = NULL;
	puts("Scoped one-shot IMS buffered RA, stale, drop, timeout, duplicate, failure and zero TX passed");
}
#endif

static void check_ims_rx(void)
{
	u8 packet[96] = { 0x60, [5] = 56, 58, 255, 0xfe, 0x80, [23] = 2,
		[24] = 0xff, 2, [39] = 1, 134, [46] = 7, 8,
		[56] = 3, 4, 64, 0xc0, [63] = 120, [67] = 60,
		[72] = 0x20, 1, 0x0d, 0xb8, [88] = 5, 1, [94] = 5 };

	checksum_ra(packet);
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_RA_PREFIX64);
	check_prefix_policy(packet);
#ifdef PECM30_TEST_IMS_PREFIX
	check_prefix_guard(packet);
	check_prefix_pit();
#ifdef PECM30_TEST_IMS_NDOPT
	check_nd_options(packet);
#ifdef PECM30_TEST_IMS_INFINITE
	check_infinite_prefix(packet);
#endif
#endif
#endif
	for (u32 length = 0; length < 96; length++) {
		u8 *short_packet = malloc(length + 1);

		assert(short_packet);
		memcpy(short_packet + 1, packet, length);
		if (length >= 40)
			short_packet[6] = length - 40;
		assert(dpmaif_ims_classify(short_packet + 1, length) != IMS_RX_RA_PREFIX64);
		struct pecm30_ims_prefix result;
		assert(!pecm30_ims_prefix_read(short_packet + 1, length, &result));
		free(short_packet);
	}
	packet[7]--;
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_BAD_RA_HEADER);
	packet[7]++;
	packet[42] ^= 1;
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_BAD_CHECKSUM);
	packet[67] = 121;
	checksum_ra(packet);
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_BAD_OPTIONS);
	packet[67] = 0;
	checksum_ra(packet);
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_RA);
	packet[57] = 0;
	checksum_ra(packet);
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_BAD_OPTIONS);
	packet[57] = 255;
	checksum_ra(packet);
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_BAD_OPTIONS);
	packet[6] = 44;
	assert(dpmaif_ims_classify(packet, 96) == IMS_RX_IPV6);
	puts("Passive IMS IPv6/RA header, checksum, option bounds, lifetime and truncation checks passed");
}
