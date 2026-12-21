static u16 speech_call_identifier(const u8 *packet)
{
	return get_unaligned_le16(packet + (get_unaligned_le32(packet) == U32_MAX ? 6 : 14));
}

static bool speech_call_can_write(void)
{
	return !speech_call.managed || speech_call.phase == PECM30_SPEECH_CALL_ACTIVE ||
		(speech_call.phase == PECM30_SPEECH_CALL_IDLE && speech_call.parameters_valid &&
		 kfifo_is_empty(&speech_rx_fifo));
}

static bool speech_call_busy(void)
{
	return speech_call.managed && speech_call.phase != PECM30_SPEECH_CALL_IDLE;
}

static bool speech_call_blob_valid(const u8 *parameters)
{
	u32 output = get_unaligned_le16(parameters + 3084);

	return get_unaligned_le16(parameters + 3072) == 1 &&
		get_unaligned_le16(parameters + 3074) == 11 && get_unaligned_le16(parameters + 3076) == 0x1010 &&
		!get_unaligned_le16(parameters + 3078) && get_unaligned_le16(parameters + 3088) == 12 &&
		get_unaligned_le16(parameters + 3114) == 16 && get_unaligned_le16(parameters + 3208) == 0x0b0b &&
		(output == 1 || output == 2 || output == 4 || output == 8);
}

static void speech_call_parameters(const u8 *parameters, u32 index)
{
	speech_call.parameters_valid = speech_call_blob_valid(parameters);
	speech_call.parameter_output = get_unaligned_le16(parameters + 3084);
	speech_call.parameter_index = index;
	memcpy(speech_call.general_parameters, parameters + 3090, 24);
	memcpy(speech_call.general_parameters + 24, parameters + 3116, 32);
}

static int speech_call_check_tx(const u8 *packet, unsigned int length)
{
	u16 identifier = speech_call_identifier(packet), external;
	const u8 *info;
	int kind = pecm30_speech_control_kind(identifier);

	if (!speech_call.managed)
		return 0;
	if (speech_call.transaction_id == ~(u64)0 ||
	    (identifier == 0x2f20 && speech_call.call_id == ~(u64)0))
		return -EOVERFLOW;
	if (speech_call.phase != PECM30_SPEECH_CALL_IDLE && speech_call.phase != PECM30_SPEECH_CALL_ACTIVE)
		return -EBUSY;
	if (!kfifo_is_empty(&speech_rx_fifo) || speech_tx_records)
		return -EBUSY;
	if (identifier == 0x2f21) {
		if (speech_call.phase != PECM30_SPEECH_CALL_ACTIVE)
			return -EINVAL;
		return length == 16 && get_unaligned_le32(packet) == U32_MAX &&
			!get_unaligned_le16(packet + 4) && !get_unaligned_le32(packet + 12) ? 0 : -EBADMSG;
	}
	if (identifier == 0x2f20 && speech_call.phase != PECM30_SPEECH_CALL_IDLE)
		return -EBUSY;
	if (identifier != 0x2f20) {
		if (kind < 0 || speech_call.phase != PECM30_SPEECH_CALL_ACTIVE)
			return -EOPNOTSUPP;
		if (speech_call.stop_requested)
			return -ECANCELED;
		if (kind < 2) {
			if (speech_call.parameters_staged)
				return -EBUSY;
			return length == 16 && get_unaligned_le32(packet) == U32_MAX &&
				!get_unaligned_le32(packet + 12) &&
				pecm30_speech_control_value_valid(identifier, get_unaligned_le16(packet + 4)) ? 0 : -EBADMSG;
		}
		if (!speech_call.parameters_staged)
			return -EAGAIN;
	}
	if (!speech_shm_ready || !speech_usip_ready || !speech_shm_params_copied ||
	    !speech_call.parameters_valid || (identifier == 0x2f20 ? speech_shm_voice_started : !speech_shm_voice_started))
		return -EAGAIN;
	if (length != 150 || get_unaligned_le32(packet) == U32_MAX || get_unaligned_le16(packet + 18) != 25)
		return -EBADMSG;
	info = packet + 22;
	if (info[0] || info[1] || info[2] > 3 || info[3] || info[4] != 2 || info[5] != 1 ||
	    get_unaligned_le32(info + 6) || get_unaligned_le32(info + 12) || info[16] > 64 ||
	    get_unaligned_le32(info + 20) != PECM30_SPEECH_USIP_BLOB_SIZE ||
	    get_unaligned_le32(info + 24) != speech_call.parameter_index ||
	    memcmp(info + 28, speech_call.general_parameters, 56) || (info[84] != 1 && info[84] != 2))
		return -EBADMSG;
	for (unsigned int index = 85; index < 128; index++)
		if (info[index])
			return -EBADMSG;
	external = get_unaligned_le16(info + 10);
	if (speech_call.parameter_output == 4 || speech_call.parameter_output == 8)
		return external == 6 && !info[16] ? 0 : -EBADMSG;
	if (!external)
		return !info[16] ? 0 : -EBADMSG;
	if (speech_call.parameter_output == 1)
		return external == 3 ? 0 : -EBADMSG;
	return (external == 3 && info[84] == 1) || (external == 7 && info[84] == 2) ? 0 : -EBADMSG;
}

static void speech_call_note_queued(const u8 *packet)
{
	u16 identifier = speech_call_identifier(packet);

	if (!speech_call.managed) {
		if (identifier != 0x2fa0 || get_unaligned_le32(packet) != U32_MAX ||
		    get_unaligned_le16(packet + 4) || get_unaligned_le32(packet + 12) || speech_call.alive_acked)
			speech_call.legacy_tainted = true;
		return;
	}
	speech_call.pending_id = identifier;
	speech_call.transaction_id++;
	speech_call.last_async = false;
	if (identifier == 0x2f20) {
		speech_call.call_id++;
		speech_call.stop_requested = false;
		speech_call.on_cancelled = false;
		speech_call.phase = PECM30_SPEECH_CALL_ON_QUEUED;
	} else if (identifier == 0x2f21) {
		speech_call.parameters_staged = false;
		speech_call.phase = PECM30_SPEECH_CALL_OFF_QUEUED;
	} else
		speech_call.phase = PECM30_SPEECH_CALL_CONTROL_QUEUED;
}

static void speech_call_note_published(const u8 *packet)
{
	if (!speech_call.managed) {
		if (speech_call_identifier(packet) == 0x2fa0) {
			if (speech_call.alive_acked)
				speech_call.legacy_tainted = true;
			speech_call.alive_acked = true;
		}
		return;
	}
	speech_call.deadline = jiffies + msecs_to_jiffies(speech_call.timeout_ms);
	if (speech_call.pending_id == 0x2f20)
		speech_call.phase = PECM30_SPEECH_CALL_ON_WAIT;
	else if (speech_call.pending_id == 0x2f21)
		speech_call.phase = PECM30_SPEECH_CALL_OFF_WAIT;
	else if (pecm30_speech_control_kind(speech_call.pending_id) == 0) {
		speech_call.phase = PECM30_SPEECH_CALL_ACTIVE;
		speech_call.pending_id = 0;
		speech_call.last_async = true;
	} else
		speech_call.phase = PECM30_SPEECH_CALL_CONTROL_WAIT;
}

static bool speech_call_observe(const u8 *packet)
{
	u16 identifier = speech_call_identifier(packet);

	if (speech_call.managed && (speech_call.epoch != speech_epoch ||
	    speech_call.generation != (u32)resource_generation))
		return false;
	if (identifier != 0xaf20 && identifier != 0xaf21 &&
	    pecm30_speech_control_kind(identifier & 0x7fff) < 0)
		return true;
	if (!speech_call.managed) {
		speech_call.legacy_tainted = true;
		return true;
	}
	if (get_unaligned_le32(packet) != U32_MAX ||
	    (speech_call.phase != PECM30_SPEECH_CALL_ON_WAIT && speech_call.phase != PECM30_SPEECH_CALL_OFF_WAIT &&
	     speech_call.phase != PECM30_SPEECH_CALL_CONTROL_WAIT) ||
	    identifier != (speech_call.pending_id | 0x8000) || time_after_eq(jiffies, speech_call.deadline))
		return false;
	speech_call.last_ack_id = identifier;
	speech_call.last_ack_param16 = get_unaligned_le16(packet + 4);
	speech_call.last_ack_param32 = get_unaligned_le32(packet + 12);
	speech_call.pending_id = 0;
	if (identifier == 0xaf20 || identifier == 0xaf2b || identifier == 0xaf7b) {
		speech_call.active_output = speech_call.parameter_output;
		speech_call.parameters_staged = false;
	}
	speech_call.phase = identifier == 0xaf21 ? PECM30_SPEECH_CALL_RESET_REQUIRED : PECM30_SPEECH_CALL_ACTIVE;
	return true;
}

static long speech_call_timeout(void)
{
	unsigned long flags;
	long remaining = MAX_SCHEDULE_TIMEOUT;

	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (speech_call.managed && (speech_call.phase == PECM30_SPEECH_CALL_ON_WAIT ||
	    speech_call.phase == PECM30_SPEECH_CALL_OFF_WAIT || speech_call.phase == PECM30_SPEECH_CALL_CONTROL_WAIT)) {
		if (time_after_eq(jiffies, speech_call.deadline))
			remaining = -ETIMEDOUT;
		else
			remaining = speech_call.deadline - jiffies;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	return remaining;
}

static void speech_call_snapshot(struct pecm30_speech_call_request *request)
{
	request->epoch = speech_epoch;
	request->generation = resource_generation;
	request->flags = (speech_call.managed ? PECM30_SPEECH_CALL_MANAGED : 0) |
		(speech_call.stop_requested ? PECM30_SPEECH_CALL_STOP_REQUESTED : 0) |
		(speech_call.last_async ? PECM30_SPEECH_CALL_LAST_ASYNC : 0) |
		(speech_call.parameters_staged ? PECM30_SPEECH_CALL_PARAMETERS_STAGED : 0) |
		(speech_call.on_cancelled ? PECM30_SPEECH_CALL_ON_CANCELLED : 0) |
		(speech_released ? PECM30_SPEECH_CALL_RELEASED : 0);
	request->phase = speech_call.phase;
	request->pending_id = speech_call.pending_id;
	request->last_ack_id = speech_call.last_ack_id;
	request->timeout_ms = speech_call.timeout_ms;
	request->call_id = speech_call.call_id;
	request->transaction_id = speech_call.transaction_id;
	request->last_ack_param16 = speech_call.last_ack_param16;
	request->last_ack_param32 = speech_call.last_ack_param32;
}

static int speech_call_release_ready(const struct pecm30_speech_call_request *request)
{
	void __iomem *control;
	u32 rx_size, tx_size, rx_read, rx_write, tx_read, tx_write;

	if (request->epoch != speech_epoch || request->generation != (u32)resource_generation ||
	    request->call_id != speech_call.call_id || request->transaction_id != speech_call.transaction_id ||
	    speech_call.epoch != speech_epoch || speech_call.generation != (u32)resource_generation)
		return -ESTALE;
	if (!speech_call.managed || speech_call.legacy_tainted)
		return -EOPNOTSUPP;
	if (svc_pm_preparing || !speech_call.alive_acked || !speech_shm_ready || !speech_usip_ready ||
	    speech_call.phase != PECM30_SPEECH_CALL_IDLE || speech_call.pending_id || speech_tx_records ||
	    !kfifo_is_empty(&speech_tx_fifo) || !kfifo_is_empty(&speech_rx_fifo) ||
	    speech_call.parameters_valid || speech_call.parameters_staged || speech_call.active_output ||
	    speech_shm_params_copied || speech_shm_voice_started || speech_usip_cursor)
		return -EBUSY;
	if (!at_smem)
		return -ENODEV;
	control = at_smem + ccif_queue_offset(0);
	rx_size = readl(control + 16);
	tx_size = readl(control + 28);
	rx_read = readl(control + 8);
	rx_write = readl(control + 12);
	tx_read = readl(control + 20);
	tx_write = readl(control + 24);
	if (rx_size != ccif_rx_queue_size[0] * 1024 || tx_size != ccif_tx_queue_size[0] * 1024 ||
	    rx_read >= rx_size || rx_write >= rx_size || tx_read >= tx_size || tx_write >= tx_size ||
	    ((rx_read | rx_write | tx_read | tx_write) & 7))
		return -EIO;
	return rx_read == rx_write && tx_read == tx_write ? 0 : -EBUSY;
}

static long speech_call_release(struct file *file, unsigned long argument)
{
	struct speech_file_owner *owner = file->private_data;
	struct pecm30_speech_call_request request;
	struct pecm30_speech_shm_header header;
	struct pecm30_speech_shm_io io = {.context = owner, .read = speech_shm_read,
		.write = speech_shm_write, .finish_writes = speech_shm_barrier};
	struct pecm30_speech_shm_io usip = io;
	u8 indices[40];
	unsigned long flags;
	bool changed = false;
	int result;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)argument, sizeof(request)))
		return -EFAULT;
	if (request.version != PECM30_SPEECH_CALL_ABI || request.flags || request.phase || request.pending_id ||
	    request.last_ack_id || request.timeout_ms || request.last_ack_param16 || request.last_ack_param32 ||
	    request.reserved[0] || request.reserved[1])
		return -EINVAL;
	mutex_lock(&at_tx_lock);
	result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	if (!result && speech_shm_busy)
		result = -EBUSY;
	if (!result)
		result = speech_call_release_ready(&request);
	if (!result)
		speech_shm_busy = true;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (result)
		goto unlock;
	usip.read = speech_usip_read;
	usip.write = speech_usip_write;
	result = pecm30_speech_usip_validate(&usip);
	if (!result)
		result = pecm30_speech_shm_validate(&io, &header);
	if (!result && ((header.ap_flags | header.md_flags) & 2))
		result = -EBUSY;
	if (!result)
		result = speech_shm_read(owner, 48, indices, sizeof(indices));
	if (!result)
		for (unsigned int offset = 0; offset <= 32; offset += 16)
			if (get_unaligned_le32(indices + offset) || get_unaligned_le32(indices + offset + 4))
				result = -EBUSY;
	if (!result)
		result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	if (!result)
		result = speech_call_release_ready(&request);
	if (!result) {
		owner->released = speech_released = true;
		speech_call_snapshot(&request);
		changed = true;
	}
	speech_shm_busy = false;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (!result && copy_to_user((void __user *)argument, &request, sizeof(request))) {
		speech_fail(-EOWNERDEAD);
		result = -EFAULT;
	}
	if (!result)
		result = speech_shm_scope_identity(owner);
	if (changed) {
		atomic_inc(&svc_events);
		wake_up(&svc_event_wq);
		wake_up_interruptible(&speech_wq);
	}
unlock:
	mutex_unlock(&at_tx_lock);
	return result;
}

static long speech_call_ioctl(struct file *file, unsigned int command, unsigned long argument)
{
	struct speech_file_owner *owner = file->private_data;
	struct pecm30_speech_call_request request;
	struct pecm30_speech_shm_result outcome = {0};
	struct pecm30_speech_shm_io io = {.context = owner, .read = speech_shm_read,
		.write = speech_shm_write, .finish_writes = speech_shm_barrier};
	unsigned long flags;
	bool reset = command == PECM30_SPEECH_CALL_RESET;
	bool changed = false;
	int result;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)argument, sizeof(request)))
		return -EFAULT;
	if (request.version != PECM30_SPEECH_CALL_ABI || request.flags || request.phase || request.pending_id ||
	    request.last_ack_id || request.last_ack_param16 ||
	    request.last_ack_param32 || request.reserved[0] || request.reserved[1] ||
	    ((command == PECM30_SPEECH_CALL_INFO || command == PECM30_SPEECH_CALL_CLAIM) &&
	     (request.call_id || request.transaction_id)) ||
	    (command != PECM30_SPEECH_CALL_CLAIM && request.timeout_ms))
		return -EINVAL;
	if (command == PECM30_SPEECH_CALL_CLAIM && (request.timeout_ms < 100 || request.timeout_ms > 30000))
		return -EINVAL;
	mutex_lock(&at_tx_lock);
	result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	if (!result && command != PECM30_SPEECH_CALL_INFO &&
	    (request.epoch != speech_epoch || request.generation != (u32)resource_generation))
		result = -ESTALE;
	if (!result && command != PECM30_SPEECH_CALL_INFO && speech_shm_busy)
		result = -EBUSY;
	if (!result && command == PECM30_SPEECH_CALL_CLAIM) {
		if (speech_call.managed || speech_call.legacy_tainted || !speech_call.alive_acked ||
		    !speech_shm_ready || !speech_usip_ready || speech_shm_voice_started ||
		    speech_tx_records || !kfifo_is_empty(&speech_rx_fifo))
			result = -EBUSY;
		else {
			speech_call.managed = true;
			speech_call.epoch = speech_epoch;
			speech_call.generation = resource_generation;
			speech_call.timeout_ms = request.timeout_ms;
			changed = true;
		}
	}
	if (!result && (command == PECM30_SPEECH_CALL_CANCEL || reset) && !speech_call.managed)
		result = -EOPNOTSUPP;
	if (!result && (command == PECM30_SPEECH_CALL_CANCEL || reset) &&
	    (request.call_id != speech_call.call_id || request.transaction_id != speech_call.transaction_id))
		result = -ESTALE;
	if (!result && reset) {
		if ((speech_call.phase != PECM30_SPEECH_CALL_RESET_REQUIRED &&
		     speech_call.phase != PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED) || speech_tx_records ||
		    !kfifo_is_empty(&speech_rx_fifo))
			result = -EBUSY;
		else
			speech_shm_busy = true;
	}
	if (!result && command == PECM30_SPEECH_CALL_CANCEL) {
		if (speech_call.phase == PECM30_SPEECH_CALL_ON_QUEUED ||
		    (speech_call.phase == PECM30_SPEECH_CALL_IDLE && speech_shm_params_copied &&
		     !speech_shm_voice_started)) {
			speech_cancel_locked();
			speech_call.pending_id = 0;
			speech_call.on_cancelled = true;
			speech_call.phase = PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED;
		} else if (speech_call.phase == PECM30_SPEECH_CALL_CONTROL_QUEUED) {
			speech_cancel_locked();
			speech_call.pending_id = 0;
			speech_call.phase = PECM30_SPEECH_CALL_ACTIVE;
		}
		if (speech_call.phase == PECM30_SPEECH_CALL_ACTIVE)
			speech_call.parameters_staged = false;
		speech_call.stop_requested = true;
		changed = true;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (!result && reset) {
		struct pecm30_speech_shm_io usip = io;

		usip.read = speech_usip_read;
		usip.write = speech_usip_write;
		result = pecm30_speech_usip_validate(&usip);
		if (!result)
			result = pecm30_speech_shm_reset_indices(&io, &outcome);
		if (!result)
			result = speech_shm_scope(owner);
		spin_lock_irqsave(&ccif_irq_lock, flags);
		if (!result)
			result = speech_owner_error(owner);
		if (!result) {
			speech_call.phase = PECM30_SPEECH_CALL_IDLE;
			speech_call.parameters_valid = false;
			speech_call.parameters_staged = false;
			speech_call.active_output = 0;
			speech_shm_params_copied = speech_shm_voice_started = false;
			speech_usip_cursor = 0;
			changed = true;
		}
		speech_shm_busy = false;
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		if (outcome.uncertain || (result && outcome.touched && result != -EBUSY))
			speech_fail(result ? result : -EIO);
	}
	if (!result) {
		spin_lock_irqsave(&ccif_irq_lock, flags);
		result = speech_owner_error(owner);
		speech_call_snapshot(&request);
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		if (!result && copy_to_user((void __user *)argument, &request, sizeof(request))) {
			if (changed)
				speech_fail(-EOWNERDEAD);
			result = -EFAULT;
		}
		if (!result)
			result = speech_shm_scope(owner);
	}
	if (changed) {
		atomic_inc(&svc_events);
		wake_up(&svc_event_wq);
		wake_up_interruptible(&speech_wq);
	}
	mutex_unlock(&at_tx_lock);
	return result;
}

static long speech_call_stage(struct file *file, unsigned long argument)
{
	struct speech_file_owner *owner = file->private_data;
	struct pecm30_speech_stage_request request;
	struct pecm30_speech_shm_result outcome = {0};
	struct pecm30_speech_shm_io io = {.context = owner, .read = speech_usip_read,
		.write = speech_usip_write, .finish_writes = speech_shm_barrier};
	unsigned long flags;
	void *parameters;
	int result;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (copy_from_user(&request, (void __user *)argument, sizeof(request)))
		return -EFAULT;
	if (request.version != PECM30_SPEECH_STAGE_ABI || request.flags || request.next_index ||
	    request.output_device || request.reserved || !request.data)
		return -EINVAL;
	if (request.length != PECM30_SPEECH_USIP_BLOB_SIZE)
		return -EMSGSIZE;
	parameters = memdup_user(u64_to_user_ptr(request.data), request.length);
	if (IS_ERR(parameters))
		return PTR_ERR(parameters);
	if (!speech_call_blob_valid(parameters)) {
		kfree(parameters);
		return -EBADMSG;
	}
	mutex_lock(&at_tx_lock);
	result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	if (!result && (request.epoch != speech_epoch || request.generation != (u32)resource_generation ||
	    request.call_id != speech_call.call_id || request.transaction_id != speech_call.transaction_id ||
	    request.write_index != speech_usip_cursor))
		result = -ESTALE;
	if (!result && (!speech_call.managed || speech_call.phase != PECM30_SPEECH_CALL_ACTIVE ||
	    speech_call.parameters_staged || speech_call.stop_requested || speech_shm_busy || speech_tx_records ||
	    !speech_shm_voice_started || !speech_usip_ready || !kfifo_is_empty(&speech_rx_fifo)))
		result = -EBUSY;
	if (!result && (request.header_version != 0xaa55 || request.modem_version != 0x3000 ||
	    request.header_version != speech_shm_header_version || request.modem_version != speech_shm_modem_version))
		result = -EOPNOTSUPP;
	if (!result)
		speech_shm_busy = true;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (result)
		goto unlock;
	result = pecm30_speech_usip_params(&io, parameters, request.length, speech_usip_cursor, &outcome);
	if (!result)
		result = speech_shm_scope(owner);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!result)
		result = speech_owner_error(owner);
	speech_attempted |= outcome.touched;
	if (!result) {
		speech_call_parameters(parameters, outcome.write_index);
		speech_call.parameters_staged = true;
		speech_usip_cursor = outcome.next_index;
		request.flags = PECM30_SPEECH_SHM_ALIVE | PECM30_SPEECH_SHM_READY |
			PECM30_SPEECH_SHM_PARAMS_COPIED | PECM30_SPEECH_SHM_USIP_READY | PECM30_SPEECH_SHM_VOICE_STARTED;
		request.write_index = outcome.write_index;
		request.next_index = outcome.next_index;
		request.output_device = speech_call.parameter_output;
	}
	speech_shm_busy = false;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (outcome.uncertain || (result && outcome.touched))
		speech_fail(result ? result : -EIO);
	if (!result && copy_to_user((void __user *)argument, &request, sizeof(request))) {
		speech_fail(-EOWNERDEAD);
		result = -EFAULT;
	}
	if (!result)
		result = speech_shm_scope(owner);
unlock:
	mutex_unlock(&at_tx_lock);
	kfree(parameters);
	return result;
}
