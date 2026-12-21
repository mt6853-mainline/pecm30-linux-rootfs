#include "../pecm30-ims-speech-owner.inc"

static void expect_owner(bool expected)
{
	char reply[160], record[160];
	struct pecm30_speech_call_request status = {};
	unsigned int writes = io_writes, sent = publications;

	assert(ims_speech_owner_get(reply, NULL) > 0);
	assert(!spin_locked && writes == io_writes && sent == publications);
	if (expected) {
		speech_call_snapshot(&status);
		snprintf(record, sizeof(record), "held-v1 1 7 %llu %llu %u %u %u %u\n",
			(unsigned long long)status.call_id, (unsigned long long)status.transaction_id,
			status.phase, status.flags, status.pending_id, status.last_ack_id);
		assert(!strcmp(record, reply));
		assert(ims_speech_retired() == -EBUSY);
		printf("receipt: %s", reply);
	} else
		assert(!strcmp(reply, "unconfirmed\n"));
}

static void check_speech_owner(void)
{
	struct file file;
	bool progress;
	u8 packet[150];

	reset();
	expect_owner(false);
	file = fresh_client(false);
	expect_owner(false);
	assert(!speech_dev_release(NULL, &file));
	file = fresh_client(true);
	expect_owner(true);
	for (unsigned int index = 0; index < 2; index++) {
		managed_copy_parameters(&file);
		expect_owner(true);
		managed_on_packet(packet);
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		expect_owner(true);
		assert(!speech_tx_drain(&progress) && progress);
		expect_owner(true);
		managed_ack(0xaf20);
		consume_packet(&file);
		check_state("unconfirmed\n");
		expect_owner(true);
		if (!index) {
			const u16 commands[] = {0x2f00, 0x2f02};

			for (unsigned int offset = 0; offset < ARRAY_SIZE(commands); offset++) {
				u8 control[16];

				scalar_packet(control, commands[offset], 1);
				assert(speech_dev_write(&file, (char *)control, sizeof(control), NULL) == sizeof(control));
				expect_owner(true);
				assert(!speech_tx_drain(&progress) && progress);
				if (pecm30_speech_control_kind(commands[offset]) != 0) {
					expect_owner(true);
					managed_ack(commands[offset] | 0x8000);
					consume_packet(&file);
				}
				expect_owner(true);
			}
		}
		assert(!call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL));
		expect_owner(true);
		managed_off(&file);
		expect_owner(true);
		managed_ack(0xaf21);
		consume_packet(&file);
		expect_owner(true);
		assert(!call_ioctl(&file, PECM30_SPEECH_CALL_RESET));
		expect_owner(true);
		check_state("unconfirmed\n");
	}
	put_unaligned_le32(readl(memory + 24), memory + 20);
	assert(!call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE));
	expect_owner(false);
	assert(!speech_dev_release(NULL, &file));
	expect_owner(false);
	check_state("retired\n");
	for (unsigned int reason = 0; reason < 19; reason++) {
		file = fresh_client(true);
		switch (reason) {
		case 0: svc_pm_noirq = true; break;
		case 1: ims_stop_stage = 1; break;
		case 2: ims_stop_error = -EIO; break;
		case 3: svc_irq_fault = -EIO; break;
		case 4: svc_pm_fault = -EIO; break;
		case 5: speech_call.legacy_tainted = true; break;
		case 6: speech_call.epoch++; break;
		case 7: resource_generation++; break;
		case 8: speech_call.pending_id = 0x2f20; break;
		case 9: speech_call.call_id++; break;
		case 10: speech_call.phase = 88; break;
		case 11: speech_tx_cancelled++; break;
		case 12: speech_rx_rejected++; break;
		case 13: speech_call.alive_acked = false; break;
		case 14: speech_shm_ready = false; break;
		case 15: speech_usip_ready = false; break;
		case 16: speech_call.managed = false; break;
		case 17: speech_fault = -EIO; break;
		case 18: assert(!speech_dev_release(NULL, &file)); break;
		}
		expect_owner(false);
		if (file.private_data)
			assert(!speech_dev_release(NULL, &file));
		svc_pm_noirq = false;
		ims_stop_stage = ims_stop_error = svc_irq_fault = svc_pm_fault = 0;
	}
	puts("PASS: ownership across two synthetic state cycles and 19 rejected snapshots");
}
