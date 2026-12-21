#define SPEECH_PACKET_MAX 3456U
#define SPEECH_FIFO_SIZE 65536U
#define SPEECH_TX_BUDGET 8U

#include "pecm30-speech-call-uapi.h"
#include "pecm30-speech-control-core.h"

static struct {
	bool managed, legacy_tainted, alive_acked, stop_requested, parameters_valid;
	bool parameters_staged, last_async, on_cancelled;
	u32 phase, timeout_ms, parameter_index, parameter_output, epoch, generation;
	u32 active_output;
	u16 pending_id, last_ack_id, last_ack_param16;
	u32 last_ack_param32;
	u64 call_id, transaction_id;
	unsigned long deadline;
	u8 general_parameters[56];
} speech_call;

static int speech_call_check_tx(const u8 *packet, unsigned int length);
static void speech_call_note_queued(const u8 *packet);
static void speech_call_note_published(const u8 *packet);
static bool speech_call_observe(const u8 *packet);
static bool speech_call_can_write(void);
static bool speech_call_busy(void);
static long speech_call_timeout(void);
static void speech_call_parameters(const u8 *parameters, u32 index);
static long speech_call_ioctl(struct file *file, unsigned int command, unsigned long argument);
static long speech_call_stage(struct file *file, unsigned long argument);
static long speech_call_release(struct file *file, unsigned long argument);

static void speech_shm_prepare(void);
static bool speech_shm_observe(const u8 *packet, unsigned int length);
static bool speech_shm_busy_locked(void);
static void speech_shm_note_tx(const u8 *packet);
static int speech_shm_map(void);
static void speech_shm_unmap(void);
static long speech_shm_ioctl(struct file *file, unsigned int command, unsigned long argument);

static STRUCT_KFIFO_REC_2(SPEECH_FIFO_SIZE) speech_rx_fifo;
static STRUCT_KFIFO_REC_2(SPEECH_FIFO_SIZE) speech_tx_fifo;
static DEFINE_MUTEX(speech_read_lock);
static wait_queue_head_t speech_wq;
static bool speech_prepared, speech_registered, speech_online, speech_client;
static bool speech_attempted;
static bool speech_released;
static bool speech_rx_sequence_known;
static u16 speech_rx_sequence;
static unsigned int speech_epoch, speech_sequence;
static unsigned int speech_tx_records;
static unsigned long speech_rx_packets, speech_rx_rejected, speech_tx_packets;
static unsigned long speech_tx_cancelled;
static int speech_fault;
static u8 speech_tx_buffer[SPEECH_PACKET_MAX];
static u8 speech_ring_buffer[SPEECH_PACKET_MAX + 24];
module_param(speech_online, bool, 0444);
module_param(speech_client, bool, 0444);
module_param(speech_epoch, uint, 0444);
module_param(speech_fault, int, 0444);
module_param(speech_released, bool, 0444);
module_param(speech_tx_records, uint, 0444);
module_param(speech_rx_packets, ulong, 0444);
module_param(speech_rx_rejected, ulong, 0444);
module_param(speech_tx_packets, ulong, 0444);
module_param(speech_tx_cancelled, ulong, 0444);

struct speech_file_owner {
	unsigned int epoch;
	int resource_generation;
	bool released;
};

static bool speech_packet_valid(const u8 *packet, unsigned int length, bool transmit)
{
	u16 identifier;

	if (length < 16 || length > SPEECH_PACKET_MAX ||
	    get_unaligned_le16(packet + 8) != (transmit ? 5 : 4))
		return false;
	if (transmit && get_unaligned_le16(packet + 10))
		return false;
	if (get_unaligned_le32(packet) == U32_MAX) {
		if (length != 16)
			return false;
		identifier = get_unaligned_le16(packet + 6);
	} else {
		unsigned int metadata = transmit ? 6 : 10;

		if (length < 16 + metadata ||
		    get_unaligned_le32(packet + 4) != (transmit ? length - 16 : length) ||
		    get_unaligned_le16(packet + 16) != (transmit ? 0xa2a2 : 0x1234) ||
		    get_unaligned_le16(packet + 20) != length - 16 - metadata)
			return false;
		if (transmit && (get_unaligned_le32(packet) ||
		    get_unaligned_le16(packet + 12) != length - 16))
			return false;
		identifier = get_unaligned_le16(packet + 14);
	}
	return (identifier >> 8) == (transmit ? 0x2f : 0xaf);
}

static void speech_cancel_locked(void)
{
	speech_tx_cancelled += speech_tx_records;
	speech_tx_records = 0;
	kfifo_reset(&speech_tx_fifo);
}

static void speech_fail(int error)
{
	unsigned long flags;

	if (!speech_port || !speech_prepared)
		return;
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!speech_fault) {
		speech_fault = error < 0 ? error : -EIO;
		speech_epoch++;
	}
	speech_cancel_locked();
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	wake_up_interruptible(&speech_wq);
}

static void speech_receive_packet(const u8 *packet, unsigned int length)
{
	unsigned long flags;
	int error = 0;

	if (!speech_port || !speech_prepared)
		return;
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (speech_fault) {
		speech_rx_rejected++;
	} else if (speech_released) {
		speech_rx_rejected++;
		error = -ESHUTDOWN;
	} else if (!speech_packet_valid(packet, length, false)) {
		speech_rx_rejected++;
		error = -EBADMSG;
	} else if ((get_unaligned_le16(packet + 10) & 0x8000) && speech_rx_sequence_known &&
		   (((get_unaligned_le16(packet + 10) & 0x7fff) - speech_rx_sequence) & 0x7fff) != 1) {
		speech_rx_rejected++;
		error = -EPROTO;
	} else if (!speech_shm_observe(packet, length)) {
		speech_rx_rejected++;
		error = -ESTALE;
	} else if (!speech_call_observe(packet)) {
		speech_rx_rejected++;
		error = -EPROTO;
	} else if (kfifo_avail(&speech_rx_fifo) < length ||
		   kfifo_in(&speech_rx_fifo, packet, length) != length) {
		speech_rx_rejected++;
		error = -ENOBUFS;
	} else {
		speech_rx_packets++;
		speech_rx_sequence_known = true;
		speech_rx_sequence = get_unaligned_le16(packet + 10) & 0x7fff;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (error)
		speech_fail(error);
	wake_up_interruptible(&speech_wq);
}

static int speech_owner_identity_error(const struct speech_file_owner *owner)
{
	if (speech_fault)
		return speech_fault;
	if (!speech_online || !svc_irq_active || !owner || !speech_client ||
	    owner->epoch != speech_epoch || owner->resource_generation != resource_generation ||
	    md_exceptions || md_src_error)
		return -ENODEV;
	return 0;
}

static int speech_owner_error(const struct speech_file_owner *owner)
{
	int result = speech_owner_identity_error(owner);

	return result ? result : (owner->released ? -ESHUTDOWN : 0);
}

static int speech_dev_open(struct inode *inode, struct file *file)
{
	struct speech_file_owner *owner;
	unsigned long flags;
	int result = 0;

	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	owner = kzalloc(sizeof(*owner), GFP_KERNEL);
	if (!owner)
		return -ENOMEM;
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (speech_fault)
		result = speech_fault;
	else if (speech_released)
		result = -ESHUTDOWN;
	else if (!speech_online || !svc_irq_active || !ccism_hs2_seen || md_exceptions || md_src_error ||
		 resource_generation <= 0)
		result = -ENODEV;
	else if (speech_client)
		result = -EBUSY;
	else {
		speech_client = true;
		owner->epoch = speech_epoch;
		owner->resource_generation = resource_generation;
		file->private_data = owner;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	if (result)
		kfree(owner);
	return result;
}

static ssize_t speech_dev_read(struct file *file, char __user *output, size_t capacity,
			       loff_t *position)
{
	struct speech_file_owner *owner = file->private_data;
	unsigned long flags;
	unsigned int length = 0;
	u8 *buffer;
	int result;

	if (!capacity)
		return 0;
	buffer = kmalloc(SPEECH_PACKET_MAX, GFP_KERNEL);
	if (!buffer)
		return -ENOMEM;
	result = mutex_lock_interruptible(&speech_read_lock);
	if (result)
		goto free;
	for (;;) {
		spin_lock_irqsave(&ccif_irq_lock, flags);
		result = speech_owner_error(owner);
		if (!result && !kfifo_is_empty(&speech_rx_fifo)) {
			length = kfifo_peek_len(&speech_rx_fifo);
			if (capacity < length)
				result = -EMSGSIZE;
			else if (!length || length > SPEECH_PACKET_MAX ||
				 kfifo_out_peek(&speech_rx_fifo, buffer, length) != length)
				result = -EIO;
		}
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		if (result || length)
			break;
		if (file->f_flags & O_NONBLOCK) {
			result = -EAGAIN;
			break;
		}
		result = wait_event_interruptible(speech_wq, !READ_ONCE(speech_online) ||
			READ_ONCE(speech_fault) || READ_ONCE(owner->released) || !kfifo_is_empty(&speech_rx_fifo));
		if (result)
			break;
	}
	if (!result && copy_to_user(output, buffer, length))
		result = -EFAULT;
	if (!result) {
		spin_lock_irqsave(&ccif_irq_lock, flags);
		result = speech_owner_error(owner);
		if (!result) {
			kfifo_skip(&speech_rx_fifo);
			result = length;
		}
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
	}
	mutex_unlock(&speech_read_lock);
free:
	kfree(buffer);
	return result;
}

static ssize_t speech_dev_write(struct file *file, const char __user *input, size_t length,
				loff_t *position)
{
	struct speech_file_owner *owner = file->private_data;
	unsigned long flags;
	u8 *packet;
	int result;

	if (length < 16 || length > SPEECH_PACKET_MAX)
		return -EMSGSIZE;
	packet = memdup_user(input, length);
	if (IS_ERR(packet))
		return PTR_ERR(packet);
	if (!speech_packet_valid(packet, length, true)) {
		kfree(packet);
		return -EBADMSG;
	}
	spin_lock_irqsave(&ccif_irq_lock, flags);
	result = speech_owner_error(owner);
	if (!result && svc_pm_preparing)
		result = -EHOSTDOWN;
	if (!result && speech_shm_busy_locked())
		result = -EBUSY;
	if (!result)
		result = speech_call_check_tx(packet, length);
	if (!result && kfifo_avail(&speech_tx_fifo) < length)
		result = -EAGAIN;
	if (!result && kfifo_in(&speech_tx_fifo, packet, length) != length)
		result = -EIO;
	if (!result) {
		speech_call_note_queued(packet);
		speech_tx_records++;
		svc_pm_worker_idle = false;
		atomic_inc(&svc_events);
		__pm_stay_awake(ccif_wakeup);
		result = length;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	kfree(packet);
	if (result > 0)
		wake_up(&svc_event_wq);
	return result;
}

static __poll_t speech_dev_poll(struct file *file, poll_table *wait)
{
	unsigned long flags;
	__poll_t result = 0;

	poll_wait(file, &speech_wq, wait);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (speech_owner_error(file->private_data))
		result = EPOLLERR | EPOLLHUP;
	else {
		if (!kfifo_is_empty(&speech_rx_fifo))
			result |= EPOLLIN | EPOLLRDNORM;
		if (!svc_pm_preparing && !speech_shm_busy_locked() && speech_call_can_write() &&
		    kfifo_avail(&speech_tx_fifo) >= SPEECH_PACKET_MAX)
			result |= EPOLLOUT | EPOLLWRNORM;
	}
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	return result;
}

static int speech_dev_release(struct inode *inode, struct file *file)
{
	struct speech_file_owner *owner = file->private_data;
	unsigned long flags;

	mutex_lock(&at_tx_lock);
	if (speech_attempted && (!owner || !owner->released))
		speech_fail(-EOWNERDEAD);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	if (!owner || !owner->released)
		speech_cancel_locked();
	speech_client = false;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	mutex_unlock(&at_tx_lock);
	kfree(file->private_data);
	file->private_data = NULL;
	wake_up(&svc_event_wq);
	return 0;
}

static int speech_send_packet(u8 *packet, unsigned int length, bool *published, unsigned int epoch)
{
	const u32 offset = ccif_queue_offset(0);
	const u32 stride = 16 + ALIGN(length, 8);
	u32 rx_size, tx_size, read, write, used, first, received;
	unsigned long flags;
	int result;
	void __iomem *control, *ring;

	*published = false;
	if (!at_smem || !svc_ccif || !ccism_hs2_seen || md_exceptions || md_src_error)
		return -ENODEV;
	control = at_smem + offset;
	rx_size = readl(control + 16);
	tx_size = readl(control + 28);
	read = readl(control + 20);
	write = readl(control + 24);
	if (rx_size != ccif_rx_queue_size[0] * 1024 || tx_size != ccif_tx_queue_size[0] * 1024 ||
	    read >= tx_size || write >= tx_size || (read & 7) || (write & 7))
		return -EIO;
	used = write >= read ? write - read : tx_size - read + write;
	if (tx_size - used - 1 < stride)
		return -EAGAIN;
	memset(speech_ring_buffer, 0, stride);
	put_unaligned_le32(RINGBUF_HDR_MAGIC, speech_ring_buffer);
	put_unaligned_le32(length, speech_ring_buffer + 4);
	memcpy(speech_ring_buffer + 8, packet, length);
	if (length != 16)
		put_unaligned_le32(length, speech_ring_buffer + 12);
	put_unaligned_le32(5 | BIT(31) | ((speech_sequence & 0x7fff) << 16), speech_ring_buffer + 16);
	put_unaligned_le32(RINGBUF_TAIL_MAGIC, speech_ring_buffer + 8 + ALIGN(length, 8));
	put_unaligned_le32(RINGBUF_TAIL_MAGIC, speech_ring_buffer + 12 + ALIGN(length, 8));
	ring = control + 32 + rx_size;
	first = min(stride, tx_size - write);
	memcpy_toio(ring + write, speech_ring_buffer, first);
	if (first < stride)
		memcpy_toio(ring, speech_ring_buffer + first, stride - first);
	wmb();
	spin_lock_irqsave(&ccif_irq_lock, flags);
	received = readl(svc_ccif + CCIF_RCHNUM);
	if (speech_fault || speech_epoch != epoch || !speech_online || !speech_client ||
	    !svc_irq_active || md_exceptions || md_src_error ||
	    (received & BIT(16)) || ((received & CCIF_HS1) && ccif_sram_is_hs1(svc_ccif)) ||
	    (speech_call.managed && (speech_call.epoch != speech_epoch ||
	     speech_call.generation != (u32)resource_generation ||
	     (speech_call.phase != PECM30_SPEECH_CALL_ON_QUEUED && speech_call.phase != PECM30_SPEECH_CALL_OFF_QUEUED &&
	      speech_call.phase != PECM30_SPEECH_CALL_CONTROL_QUEUED)))) {
		result = speech_fault ? speech_fault : -ESTALE;
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		return result;
	}
	writel((write + stride) % tx_size, control + 24);
	wmb();
	*published = true;
	speech_attempted = true;
	speech_shm_note_tx(packet);
	speech_call_note_published(packet);
	speech_sequence++;
	speech_tx_packets++;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	return ccif_publish_doorbell(svc_ccif, 0, 4);
}

static bool speech_busy_locked(void)
{
	return speech_port && speech_prepared &&
		(!kfifo_is_empty(&speech_tx_fifo) || speech_call_busy());
}

static int speech_tx_drain(bool *progress)
{
	int result = 0;

	*progress = false;
	if (!speech_port || !speech_prepared)
		return 0;
	for (unsigned int budget = 0; budget < SPEECH_TX_BUDGET; budget++) {
		unsigned long flags;
		unsigned int length = 0;
		unsigned int epoch = 0;
		bool published = false;

		mutex_lock(&at_tx_lock);
		spin_lock_irqsave(&ccif_irq_lock, flags);
		if (speech_online && svc_irq_active && !speech_fault && speech_client && !svc_pm_preparing &&
		    !kfifo_is_empty(&speech_tx_fifo)) {
			epoch = speech_epoch;
			length = kfifo_peek_len(&speech_tx_fifo);
			if (!length || length > SPEECH_PACKET_MAX ||
			    kfifo_out_peek(&speech_tx_fifo, speech_tx_buffer, length) != length)
				result = -EIO;
		}
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		if (!result && length)
			result = speech_send_packet(speech_tx_buffer, length, &published, epoch);
		spin_lock_irqsave(&ccif_irq_lock, flags);
		if (length && speech_epoch != epoch)
			result = speech_fault ? speech_fault : -ESTALE;
		if (!result && length) {
			kfifo_skip(&speech_tx_fifo);
			speech_tx_records--;
			*progress = true;
		}
		spin_unlock_irqrestore(&ccif_irq_lock, flags);
		if (result && (result != -EAGAIN || published))
			speech_fail(result);
		mutex_unlock(&at_tx_lock);
		if (result || !length)
			break;
	}
	if (*progress)
		wake_up_interruptible(&speech_wq);
	return result;
}

static const struct file_operations speech_fops = {
	.owner = THIS_MODULE,
	.open = speech_dev_open,
	.read = speech_dev_read,
	.write = speech_dev_write,
	.poll = speech_dev_poll,
	.release = speech_dev_release,
	.unlocked_ioctl = speech_shm_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = compat_ptr_ioctl,
#endif
	.llseek = noop_llseek,
};

static struct miscdevice speech_device = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "ccci_aud",
	.fops = &speech_fops,
	.mode = 0600,
};

static void speech_prepare(void)
{
	if (!speech_port)
		return;
	INIT_KFIFO(speech_rx_fifo);
	INIT_KFIFO(speech_tx_fifo);
	init_waitqueue_head(&speech_wq);
	speech_shm_prepare();
	memset(&speech_call, 0, sizeof(speech_call));
	speech_epoch = 1;
	speech_released = false;
	speech_prepared = true;
}

static int speech_register(void)
{
	int result;

	if (!speech_port)
		return 0;
	result = speech_shm_map();
	if (result)
		return result;
	speech_device.parent = &at_parent->dev;
	result = misc_register(&speech_device);
	if (!result)
		speech_registered = true;
	else
		speech_shm_unmap();
	return result;
}

static void speech_set_online(void)
{
	unsigned long flags;

	if (!speech_port)
		return;
	spin_lock_irqsave(&ccif_irq_lock, flags);
	speech_online = speech_registered && !speech_fault;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
}

static void speech_stop(void)
{
	unsigned long flags;

	if (!speech_port || !speech_prepared)
		return;
	spin_lock_irqsave(&ccif_irq_lock, flags);
	speech_online = false;
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	speech_fail(-ENODEV);
}

static void speech_unregister(void)
{
	if (speech_registered) {
		misc_deregister(&speech_device);
		speech_registered = false;
	}
	speech_shm_unmap();
}
