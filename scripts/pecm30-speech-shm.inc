#include "pecm30-speech-shm-core.h"
#include "pecm30-speech-usip-core.h"
#include "pecm30-speech-shm-uapi.h"

static void __iomem *speech_shm_mapping, *speech_usip_mapping;
static bool speech_shm_alive_known, speech_shm_ready, speech_shm_busy;
static bool speech_shm_params_copied, speech_shm_voice_started;
static bool speech_usip_ready;
static u32 speech_usip_cursor;
static u16 speech_shm_header_version, speech_shm_modem_version;
module_param(speech_shm_ready, bool, 0444);
module_param(speech_shm_params_copied, bool, 0444);
module_param(speech_shm_voice_started, bool, 0444);
module_param(speech_usip_ready, bool, 0444);
module_param(speech_usip_cursor, uint, 0444);

static void speech_shm_prepare(void)
{
	speech_shm_alive_known = speech_shm_ready = speech_shm_busy = false;
	speech_shm_params_copied = speech_shm_voice_started = false;
	speech_usip_ready = false;
	speech_usip_cursor = 0;
	speech_shm_header_version = speech_shm_modem_version = 0;
}

static bool speech_shm_observe(const u8 *packet, unsigned int length)
{
	if (get_unaligned_le32(packet) == U32_MAX ||
	    get_unaligned_le16(packet + 14) != 0xafa0)
		return true;
	if (length != 58 || get_unaligned_le16(packet + 18) != 26 ||
	    get_unaligned_le16(packet + 20) != 32 ||
	    get_unaligned_le16(packet + 22) != get_unaligned_le16(packet + 24))
		return false;
	if (speech_shm_alive_known && (speech_shm_ready || speech_shm_busy || speech_attempted))
		return false;
	speech_shm_header_version = get_unaligned_le16(packet + 26);
	speech_shm_modem_version = get_unaligned_le16(packet + 28);
	speech_shm_alive_known = true;
	return true;
}

static bool speech_shm_busy_locked(void)
{
	return speech_shm_busy;
}

static void speech_shm_note_tx(const u8 *packet)
{
	u16 identifier = get_unaligned_le16(packet + (get_unaligned_le32(packet) == U32_MAX ? 6 : 14));

	if (identifier == 0x2f20)
		speech_shm_voice_started = true;
}

static int speech_shm_map(void)
{
	BUILD_BUG_ON(112 * 1024 + PECM30_SPEECH_SHM_SIZE != MD_SMEM_CCISM_MCU_OFF);
	speech_shm_mapping = ioremap(MD_SMEM_BLOCK_BASE + 112 * 1024, PECM30_SPEECH_SHM_SIZE);
	if (!speech_shm_mapping)
		return -ENOMEM;
	speech_usip_mapping = ioremap(AP_MD_C_BASE + 0x5400000, PECM30_SPEECH_USIP_SIZE);
	if (!speech_usip_mapping) {
		iounmap(speech_shm_mapping);
		speech_shm_mapping = NULL;
		return -ENOMEM;
	}
	return 0;
}

static void speech_shm_unmap(void)
{
	if (speech_usip_mapping) {
		iounmap(speech_usip_mapping);
		speech_usip_mapping = NULL;
	}
	if (speech_shm_mapping) {
		iounmap(speech_shm_mapping);
		speech_shm_mapping = NULL;
	}
}

static int speech_shm_scope_identity(const struct speech_file_owner *owner)
{
	unsigned long flags;
	u32 received;
	int result;

	spin_lock_irqsave(&ccif_irq_lock, flags);
	result = speech_owner_identity_error(owner);
	if (!result && (svc_pm_preparing || !speech_shm_mapping))
		result = -EHOSTDOWN;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (result)
		return result;
	received = readl(svc_ccif + CCIF_RCHNUM);
	if ((received & BIT(16)) || ((received & CCIF_HS1) && ccif_sram_is_hs1(svc_ccif)))
		return -ESTALE;
	return 0;
}

static int speech_shm_scope(const struct speech_file_owner *owner)
{
	int result = speech_shm_scope_identity(owner);

	return result ? result : (READ_ONCE(owner->released) ? -ESHUTDOWN : 0);
}

static int speech_shm_read(void *context, u32 offset, void *buffer, u32 length)
{
	int result = speech_shm_scope(context);

	if (result)
		return result;
	if (offset > PECM30_SPEECH_SHM_SIZE || length > PECM30_SPEECH_SHM_SIZE - offset)
		return -ERANGE;
	memcpy_fromio(buffer, speech_shm_mapping + offset, length);
	rmb();
	return 0;
}

static int speech_shm_write(void *context, u32 offset, const void *buffer, u32 length)
{
	int result = speech_shm_scope(context);

	if (result)
		return result;
	if (offset > PECM30_SPEECH_SHM_SIZE || length > PECM30_SPEECH_SHM_SIZE - offset)
		return -ERANGE;
	memcpy_toio(speech_shm_mapping + offset, buffer, length);
	return 0;
}

static void speech_shm_barrier(void *context)
{
	mb();
}

static int speech_usip_read(void *context, u32 offset, void *buffer, u32 length)
{
	int result = speech_shm_scope(context);

	if (result)
		return result;
	if (!speech_usip_mapping)
		return -EHOSTDOWN;
	if (offset > PECM30_SPEECH_USIP_SIZE || length > PECM30_SPEECH_USIP_SIZE - offset)
		return -ERANGE;
	memcpy_fromio(buffer, speech_usip_mapping + offset, length);
	rmb();
	return 0;
}

static int speech_usip_write(void *context, u32 offset, const void *buffer, u32 length)
{
	int result = speech_shm_scope(context);

	if (result)
		return result;
	if (!speech_usip_mapping)
		return -EHOSTDOWN;
	if (offset > PECM30_SPEECH_USIP_SIZE || length > PECM30_SPEECH_USIP_SIZE - offset)
		return -ERANGE;
	memcpy_toio(speech_usip_mapping + offset, buffer, length);
	return 0;
}

static long speech_shm_ioctl(struct file *file, unsigned int command, unsigned long argument)
{
	struct speech_file_owner *owner = file->private_data;
	struct pecm30_speech_shm_request request;
	struct pecm30_speech_shm_result outcome = {0};
	struct pecm30_speech_shm_header header;
	struct pecm30_speech_shm_io io = {.context = owner, .read = speech_shm_read,
		.write = speech_shm_write, .finish_writes = speech_shm_barrier};
	unsigned long flags;
	void *parameters = NULL;
	u8 md_flags[4];
	bool inspect = command == PECM30_SPEECH_SHM_INFO || command == PECM30_SPEECH_USIP_INFO;
	bool usip = command == PECM30_SPEECH_USIP_INFO || command == PECM30_SPEECH_USIP_INIT ||
		command == PECM30_SPEECH_USIP_PARAMS;
	int result;

	if (command == PECM30_SPEECH_USIP_STAGE)
		return speech_call_stage(file, argument);
	if (command == PECM30_SPEECH_CALL_RELEASE)
		return speech_call_release(file, argument);
	if (command == PECM30_SPEECH_CALL_INFO || command == PECM30_SPEECH_CALL_CLAIM ||
	    command == PECM30_SPEECH_CALL_CANCEL || command == PECM30_SPEECH_CALL_RESET)
		return speech_call_ioctl(file, command, argument);
	if (command != PECM30_SPEECH_SHM_INFO && command != PECM30_SPEECH_SHM_INIT &&
	    command != PECM30_SPEECH_SHM_PARAMS && !usip)
		return -ENOTTY;
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (command == PECM30_SPEECH_SHM_PARAMS)
		return -EOPNOTSUPP;
	if (usip) {
		io.read = speech_usip_read;
		io.write = speech_usip_write;
	}
	if (copy_from_user(&request, (void __user *)argument, sizeof(request)))
		return -EFAULT;
	if (request.version != PECM30_SPEECH_SHM_ABI || request.flags ||
	    request.next_index || request.reserved[0] || request.reserved[1])
		return -EINVAL;
	if (command == PECM30_SPEECH_USIP_PARAMS) {
		if (request.length != PECM30_SPEECH_USIP_BLOB_SIZE)
			return -EMSGSIZE;
		if (!request.data)
			return -EINVAL;
		parameters = memdup_user(u64_to_user_ptr(request.data), request.length);
		if (IS_ERR(parameters))
			return PTR_ERR(parameters);
	} else if (request.data || request.length || request.write_index)
		return -EINVAL;
	mutex_lock(&at_tx_lock);
	result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result && !inspect &&
	    (request.epoch != speech_epoch || request.generation != (u32)resource_generation))
		result = -ESTALE;
	if (!result && (speech_tx_records || speech_shm_busy))
		result = -EBUSY;
	if (!result && !inspect &&
	    (!speech_shm_alive_known || speech_shm_header_version != 0xaa55 || speech_shm_modem_version != 0x3000 ||
	     request.header_version != speech_shm_header_version || request.modem_version != speech_shm_modem_version))
		result = -EOPNOTSUPP;
	if (!result && command == PECM30_SPEECH_SHM_INIT && (speech_attempted || speech_shm_ready))
		result = -EBUSY;
	if (!result && command == PECM30_SPEECH_USIP_INIT &&
	    (!speech_shm_ready || speech_usip_ready || speech_tx_packets || speech_shm_voice_started))
		result = -EBUSY;
	if (!result && command == PECM30_SPEECH_USIP_PARAMS && (!speech_usip_ready || speech_shm_voice_started))
		result = -EBUSY;
	if (!result && command == PECM30_SPEECH_USIP_PARAMS && speech_call_busy())
		result = -EBUSY;
	if (!result && command == PECM30_SPEECH_USIP_PARAMS && request.write_index != speech_usip_cursor)
		result = -ESTALE;
	if (!result)
		speech_shm_busy = true;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (result)
		goto unlock;
	if (command == PECM30_SPEECH_SHM_INIT) {
		result = speech_shm_read(owner, 36, md_flags, sizeof(md_flags));
		if (!result && (get_unaligned_le32(md_flags) & 2))
			result = -EBUSY;
		if (!result)
			result = pecm30_speech_shm_format(&io, &outcome);
		if (!result)
			result = pecm30_speech_shm_validate(&io, &header);
	} else if (command == PECM30_SPEECH_USIP_INIT) {
		result = pecm30_speech_usip_format(&io, &outcome);
		if (!result)
			result = pecm30_speech_usip_validate(&io);
	} else if (command == PECM30_SPEECH_USIP_PARAMS) {
		result = pecm30_speech_usip_params(&io, parameters, request.length, speech_usip_cursor, &outcome);
	} else if (usip && speech_usip_ready) {
		result = pecm30_speech_usip_validate(&io);
		if (!result)
			request.write_index = speech_usip_cursor;
	} else if (!usip && speech_shm_ready) {
		result = pecm30_speech_shm_validate(&io, &header);
		if (!result)
			request.write_index = header.param_write;
	}
	if (!result)
		result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	speech_attempted |= outcome.touched;
	if (!result && command == PECM30_SPEECH_SHM_INIT)
		speech_shm_ready = true;
	if (!result && command == PECM30_SPEECH_USIP_INIT)
		speech_usip_ready = true;
	if (!result && command == PECM30_SPEECH_USIP_PARAMS) {
		speech_shm_params_copied = true;
		speech_call_parameters(parameters, outcome.write_index);
		speech_usip_cursor = outcome.next_index;
		request.write_index = outcome.write_index;
		request.next_index = outcome.next_index;
	}
	request.epoch = speech_epoch;
	request.generation = resource_generation;
	request.header_version = speech_shm_header_version;
	request.modem_version = speech_shm_modem_version;
	request.flags = (speech_shm_alive_known ? PECM30_SPEECH_SHM_ALIVE : 0) |
		(speech_shm_ready ? PECM30_SPEECH_SHM_READY : 0) |
		(speech_shm_params_copied ? PECM30_SPEECH_SHM_PARAMS_COPIED : 0) |
		(speech_shm_voice_started ? PECM30_SPEECH_SHM_VOICE_STARTED : 0) |
		(speech_usip_ready ? PECM30_SPEECH_SHM_USIP_READY : 0);
	speech_shm_busy = false;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (outcome.uncertain || (result && outcome.touched && result != -EBUSY))
		speech_fail(result ? result : -EIO);
	if (!result && copy_to_user((void __user *)argument, &request, sizeof(request))) {
		if (outcome.touched)
			speech_fail(-EOWNERDEAD);
		result = -EFAULT;
	}
	if (!result) {
		result = speech_shm_scope(owner);
		if (result && outcome.touched)
			speech_fail(result);
	}
unlock:
	mutex_unlock(&at_tx_lock);
	kfree(parameters);
	wake_up_interruptible(&speech_wq);
	return result;
}
