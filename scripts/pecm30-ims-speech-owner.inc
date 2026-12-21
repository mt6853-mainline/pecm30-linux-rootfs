static bool ims_speech_continuous(void)
{
	if (!ims_stop_enabled || READ_ONCE(ims_stop_stage) || READ_ONCE(ims_stop_error) ||
	    !ccism_hs2_seen || !svc_irq_active || md_exceptions || md_src_error || svc_irq_fault ||
	    svc_pm_fault || svc_pm_preparing || svc_pm_suspended || svc_pm_noirq ||
	    !speech_port || !speech_prepared || !speech_registered || !speech_online ||
	    !speech_attempted || !speech_client || speech_released || speech_fault ||
	    speech_rx_rejected || speech_tx_cancelled || speech_epoch != 1 || resource_generation <= 0 ||
	    speech_call.epoch != speech_epoch || speech_call.generation != (u32)resource_generation ||
	    !speech_call.managed || speech_call.legacy_tainted || !speech_call.alive_acked ||
	    !speech_shm_ready || !speech_usip_ready || speech_call.call_id > speech_call.transaction_id)
		return false;
	switch (speech_call.phase) {
	case PECM30_SPEECH_CALL_IDLE:
	case PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED:
		return !speech_call.pending_id && !speech_shm_voice_started;
	case PECM30_SPEECH_CALL_ON_QUEUED:
	case PECM30_SPEECH_CALL_ON_WAIT:
		return speech_call.call_id && speech_call.pending_id == 0x2f20;
	case PECM30_SPEECH_CALL_ACTIVE:
		return speech_call.call_id && !speech_call.pending_id && speech_shm_voice_started;
	case PECM30_SPEECH_CALL_CONTROL_QUEUED:
	case PECM30_SPEECH_CALL_CONTROL_WAIT:
		return speech_call.call_id && speech_shm_voice_started &&
			pecm30_speech_control_kind(speech_call.pending_id) >= 0;
	case PECM30_SPEECH_CALL_OFF_QUEUED:
	case PECM30_SPEECH_CALL_OFF_WAIT:
		return speech_call.call_id && speech_shm_voice_started && speech_call.pending_id == 0x2f21;
	case PECM30_SPEECH_CALL_RESET_REQUIRED:
		return speech_call.call_id && !speech_call.pending_id && speech_shm_voice_started &&
			speech_call.last_ack_id == 0xaf21;
	default:
		return false;
	}
}

static int ims_speech_owner_get(char *buffer, const struct kernel_param *parameter)
{
	struct pecm30_speech_call_request snapshot = {};
	unsigned long flags;
	bool held;

	spin_lock_irqsave(&ccif_irq_lock, flags);
	held = ims_speech_continuous();
	if (held)
		speech_call_snapshot(&snapshot);
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (!held)
		return sysfs_emit(buffer, "unconfirmed\n");
	return sysfs_emit(buffer, "held-v1 %u %u %llu %llu %u %u %u %u\n",
		snapshot.epoch, snapshot.generation, (unsigned long long)snapshot.call_id,
		(unsigned long long)snapshot.transaction_id, snapshot.phase, snapshot.flags,
		snapshot.pending_id, snapshot.last_ack_id);
}

#ifdef __KERNEL__
static const struct kernel_param_ops ims_speech_owner_ops = { .get = ims_speech_owner_get };
module_param_cb(ims_speech_owner, &ims_speech_owner_ops, NULL, 0400);
#endif
