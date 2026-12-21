struct kernel_param;
static bool ims_stop_enabled = true, svc_pm_noirq;
static int ims_stop_error, ims_stop_stage, svc_pm_fault, svc_irq_fault;
#define sysfs_emit sprintf
#include "ims-speech.inc"

static void check_state(const char *expected)
{
	char text[32];
	unsigned int writes = io_writes, packets = publications;

	assert(ims_speech_state_get(text, NULL) == (int)strlen(expected));
	assert(!strcmp(text, expected) && !spin_locked);
	assert(writes == io_writes && packets == publications);
}

static void check_retired(void)
{
	unsigned int writes = io_writes, packets = publications;
	unsigned long flags;

	check_state("retired\n");
	spin_lock_irqsave(&ccif_irq_lock, flags);
	assert(!ims_speech_retired());
	put_unaligned_le32(8, memory + 12);
	assert(ims_speech_retired() == -EBUSY);
	put_unaligned_le32(0, memory + 12);
	put_unaligned_le32(7, memory + 8);
	assert(ims_speech_retired() == -EIO);
	put_unaligned_le32(0, memory + 8);
	assert(!ims_speech_retired());
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	assert(writes == io_writes && packets == publications);
	resource_generation++;
	check_state("unconfirmed\n");
	assert(ims_speech_retired() == -EBUSY);
	resource_generation--;
	managed_ack(0xaf21);
	assert(speech_fault && speech_rx_rejected && ims_speech_retired() == -EBUSY);
	check_state("unconfirmed\n");
}

static void check_speech_stop(void)
{
	struct file file;

	reset();
	check_state("unconfirmed\n");
	assert(ims_speech_retired() == -EBUSY);
	file = fresh_client(true);
	check_state("claimed-idle\n");
	assert(ims_speech_retired() == -EBUSY);
	ims_stop_stage = 1;
	check_state("unconfirmed\n");
	ims_stop_stage = 0;
	svc_pm_preparing = true;
	check_state("unconfirmed\n");
	svc_pm_preparing = false;
	speech_call.pending_id = 1;
	check_state("unconfirmed\n");
	speech_call.pending_id = 0;
	check_state("claimed-idle\n");
	assert(!speech_dev_release(NULL, &file) && speech_fault && !speech_released);
	check_state("unconfirmed\n");
	assert(ims_speech_retired() == -EBUSY);
	file = fresh_client(true);
	assert(!call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE));
	check_state("unconfirmed\n");
	assert(ims_speech_retired() == -EBUSY);
	assert(!speech_dev_release(NULL, &file));
	check_retired();
	file = release_ready_client();
	check_state("unconfirmed\n");
	assert(!call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE));
	assert(!speech_dev_release(NULL, &file));
	check_retired();
	file = fresh_client(true);
	copy_fault = true;
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -EFAULT);
	copy_fault = false;
	assert(!speech_dev_release(NULL, &file));
	check_state("unconfirmed\n");
	assert(ims_speech_retired() == -EBUSY);
	puts("PASS: claimed-idle, partial closure, RELEASE, RESET, q0, stale epoch, late packet, lost reply");
}
