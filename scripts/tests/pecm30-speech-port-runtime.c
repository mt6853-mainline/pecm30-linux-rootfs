#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/types.h>

#include "pecm30-speech-protocol.h"
#include "pecm30-speech-info.h"
#include "pecm30-speech-controls.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef unsigned int __poll_t;
typedef int poll_table;
typedef int wait_queue_head_t;
struct inode { int unused; };
struct file { void *private_data; int f_flags; };
struct mutex { bool locked; };
struct device { int unused; };
struct platform_device { struct device dev; };
struct file_operations {
	void *owner;
	int (*open)(struct inode *, struct file *);
	ssize_t (*read)(struct file *, char *, size_t, loff_t *);
	ssize_t (*write)(struct file *, const char *, size_t, loff_t *);
	__poll_t (*poll)(struct file *, poll_table *);
	int (*release)(struct inode *, struct file *);
	long (*unlocked_ioctl)(struct file *, unsigned int, unsigned long);
	void *llseek;
};
struct miscdevice { int minor; const char *name; const struct file_operations *fops; unsigned int mode; struct device *parent; };
struct record_fifo { u8 data[65536]; unsigned int input, output; };
struct ccif_retry { unsigned long deadline; unsigned int budget_ms, generation; bool waiting; };
struct ccif_irq_owner { bool requested, masked; unsigned int number; u32 channels; };

#define STRUCT_KFIFO_REC_2(size) struct record_fifo
#define DEFINE_MUTEX(name) struct mutex name
#define module_param(...)
#define __user
#define __iomem
#define U32_MAX UINT32_MAX
#define THIS_MODULE NULL
#define noop_llseek NULL
#define MISC_DYNAMIC_MINOR 1
#define GFP_KERNEL 0
#define BUILD_BUG_ON(condition) _Static_assert(!(condition), "invalid SHM extent")
#define u64_to_user_ptr(value) ((void *)(uintptr_t)(value))
#define CAP_SYS_RAWIO 1
#define BIT(index) (1UL << (index))
#define ARRAY_SIZE(value) (sizeof(value) / sizeof((value)[0]))
#define ALIGN(value, alignment) (((value) + (alignment) - 1) & ~((alignment) - 1))
#define READ_ONCE(value) (value)
#define min(first, second) ((first) < (second) ? (first) : (second))
#define min_t(type, first, second) min((type)(first), (type)(second))
#define max_t(type, first, second) ((type)(first) > (type)(second) ? (type)(first) : (type)(second))
#define MAX_SCHEDULE_TIMEOUT LONG_MAX
#define CCIF_RX_RETRY_MS 1000U
#define time_after_eq(first, second) ((long)((first) - (second)) >= 0)
#define msecs_to_jiffies(value) (value)
#define IS_ERR(pointer) ((uintptr_t)(pointer) >= (uintptr_t)-4095)
#define PTR_ERR(pointer) ((long)(intptr_t)(pointer))
#define pr_info(...)
#define pr_warn(...)
#define scnprintf snprintf
#define INIT_KFIFO(fifo) kfifo_reset(&(fifo))
#define spin_lock_irqsave(lock, flags) do { assert(!spin_locked); spin_locked = true; (flags) = 0; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { (void)(flags); assert(spin_locked); spin_locked = false; } while (0)
#define wait_event_interruptible(queue, condition) ({ if (!(condition)) scripted_wait(); wait_result; })

static bool spin_locked, capable_raw = true, allocation_fault, copy_fault, copy_epoch_change;
static bool speech_port, svc_irq_active, svc_pm_preparing, svc_pm_worker_idle, ccism_hs2_seen;
static bool svc_pm_suspended, ccif_kick_pending;
static struct ccif_irq_owner ccif_irqs[2];
static struct record_fifo at_tty_tx_fifo;
static unsigned int irq_enables, relaxes;
static unsigned int md_exceptions, events, stays, wakeups, publications, io_writes;
static int resource_generation, md_src_error, publish_result, register_result, wait_result, wait_action;
static bool publish_invalidate, publish_ack;
static void managed_ack(u16 identifier);
static void managed_ack_published(void);
static struct mutex at_tx_lock;
static struct platform_device parent;
static struct platform_device *at_parent = &parent;
static u8 memory[32 + (80 + 128) * 1024 + 8], registers[4096];
static u8 audio_memory[53248];
static u8 usip_memory[196608];
static bool hardware_hs1, inject_shm_epoch, inject_shm_concurrent, usip_map_fault;
static bool inject_stage_concurrent;
static unsigned int release_read_event;
static void test_release_read_event(void);
static unsigned int concurrent_shm_checks;
static void test_shm_concurrent_access(void);
static void test_stage_concurrent_access(void);
static void *at_smem = memory, *svc_ccif = registers;
static unsigned int svc_events;
static void *ccif_wakeup;
static wait_queue_head_t svc_event_wq;
static const u32 ccif_rx_queue_size[16] = {80};
static const u32 ccif_tx_queue_size[16] = {128};
static unsigned long jiffies;
static u8 boot_packet[58];

static u16 get_unaligned_le16(const void *data) { const u8 *bytes = data; return bytes[0] | ((u16)bytes[1] << 8); }
static u32 get_unaligned_le32(const void *data) { const u8 *bytes = data; return get_unaligned_le16(bytes) | ((u32)get_unaligned_le16(bytes + 2) << 16); }
static void put_unaligned_le16(u16 value, void *data) { u8 *bytes = data; bytes[0] = value; bytes[1] = value >> 8; }
static void put_unaligned_le32(u32 value, void *data) { u8 *bytes = data; put_unaligned_le16(value, bytes); put_unaligned_le16(value >> 16, bytes + 2); }
static void mutex_lock(struct mutex *lock) { assert(!spin_locked && !lock->locked); lock->locked = true; }
static int mutex_lock_interruptible(struct mutex *lock) { mutex_lock(lock); return 0; }
static void mutex_unlock(struct mutex *lock) { assert(lock->locked); lock->locked = false; }
static bool capable(int capability) { return capable_raw; }
static void *kmalloc(size_t size, int flags) { return allocation_fault ? NULL : malloc(size); }
static void *kzalloc(size_t size, int flags) { return allocation_fault ? NULL : calloc(1, size); }
static void kfree(void *pointer) { free(pointer); }
static void *memdup_user(const void *data, size_t size) { void *result = kmalloc(size, 0); if (!result) return (void *)(intptr_t)-ENOMEM; memcpy(result, data, size); return result; }
static void init_waitqueue_head(wait_queue_head_t *queue) { *queue = 0; }
static void wake_up_interruptible(wait_queue_head_t *queue) { wakeups++; }
#define wake_up(queue) wake_up_interruptible(queue)
static void poll_wait(struct file *file, wait_queue_head_t *queue, poll_table *wait) {}
static int misc_register(struct miscdevice *device) { return register_result; }
static void misc_deregister(struct miscdevice *device) {}
static void atomic_inc(unsigned int *counter) { (*counter)++; events++; }
static unsigned int atomic_read(unsigned int *counter) { return *counter; }
static void __pm_stay_awake(void *source) { stays++; }
static void __pm_relax(void *source) { relaxes++; }
static void enable_irq(unsigned int number) { assert(number < ARRAY_SIZE(ccif_irqs)); irq_enables++; }
static void wmb(void) {}
static void rmb(void) {}
static void mb(void) {}
static void speech_fail(int error);
static bool ccif_sram_is_hs1(void *ccif) { return hardware_hs1; }
static u32 readl(const void *pointer) { return get_unaligned_le32(pointer); }
static void writel(u32 value, void *pointer) { assert(!spin_locked || pointer == (u8 *)at_smem + 24); put_unaligned_le32(value, pointer); io_writes++; }
static void memcpy_toio(void *destination, const void *source, size_t length) { assert(at_tx_lock.locked && !spin_locked); if (inject_shm_concurrent) test_shm_concurrent_access(); if (inject_stage_concurrent) test_stage_concurrent_access(); memcpy(destination, source, length); io_writes++; if (inject_shm_epoch) speech_fail(-ESTALE); }
static void memcpy_fromio(void *destination, const void *source, size_t length) { assert(at_tx_lock.locked && !spin_locked); memcpy(destination, source, length); if (release_read_event) test_release_read_event(); }
static unsigned int ccif_queue_offset(unsigned int queue) { assert(queue == 0); return 0; }
static void speech_fail(int error);
static int ccif_publish_doorbell(void *ccif, unsigned int queue, unsigned int reason) { assert(at_tx_lock.locked && !spin_locked && queue == 0 && reason == 4); publications++; if (publish_invalidate) speech_fail(-ESTALE); if (publish_ack) { publish_ack = false; managed_ack_published(); } return publish_result; }
static void kfifo_reset(struct record_fifo *fifo) { fifo->input = fifo->output = 0; }
static bool kfifo_is_empty(struct record_fifo *fifo) { return fifo->input == fifo->output; }
static unsigned int kfifo_avail(struct record_fifo *fifo) { unsigned int available = sizeof(fifo->data) - (fifo->input - fifo->output); return available < 2 ? 0 : available - 2; }
static unsigned int kfifo_peek_len(struct record_fifo *fifo) { return fifo->data[fifo->output % sizeof(fifo->data)] | ((unsigned int)fifo->data[(fifo->output + 1) % sizeof(fifo->data)] << 8); }
static unsigned int kfifo_in(struct record_fifo *fifo, const void *data, unsigned int length)
{
	const u8 *bytes = data;
	assert(spin_locked);
	if (kfifo_avail(fifo) < length) return 0;
	fifo->data[fifo->input++ % sizeof(fifo->data)] = length;
	fifo->data[fifo->input++ % sizeof(fifo->data)] = length >> 8;
	for (unsigned int index = 0; index < length; index++) fifo->data[fifo->input++ % sizeof(fifo->data)] = bytes[index];
	return length;
}
static unsigned int kfifo_out_peek(struct record_fifo *fifo, void *data, unsigned int length)
{
	u8 *bytes = data;
	assert(spin_locked && length == kfifo_peek_len(fifo));
	for (unsigned int index = 0; index < length; index++) bytes[index] = fifo->data[(fifo->output + 2 + index) % sizeof(fifo->data)];
	return length;
}
static void kfifo_skip(struct record_fifo *fifo) { assert(spin_locked); fifo->output += kfifo_peek_len(fifo) + 2; }
static void speech_fail(int error);
static void speech_stop(void);
static void scripted_wait(void);
static void scripted_terminal_release(void);
static unsigned long copy_to_user(void *destination, const void *source, size_t size)
{
	assert(!spin_locked);
	if (copy_fault) return size;
	memcpy(destination, source, size);
	if (copy_epoch_change) speech_fail(-ESTALE);
	return 0;
}
static unsigned long copy_from_user(void *destination, const void *source, size_t size) { memcpy(destination, source, size); return 0; }

#include "actual-definitions.inc"
#include "pecm30-speech-port.inc"

static unsigned int control_last_msg, tx_power_req_seen, battery_req_seen, control_ack_seen;
static unsigned int ctl4_seen, ctl4_sent, ctl4_plen, ctl4_reply, swtp_mode, battery_mv;
static u8 ctl4_payload[256];
static unsigned long hs2_jiffies;
static unsigned int fs_seq_counter, system_replies, raw_replies;
static void *ioremap(unsigned long address, size_t length) { if (address == AP_MD_C_BASE + 0x5400000) { assert(length == sizeof(usip_memory)); return usip_map_fault ? NULL : usip_memory; } return length == sizeof(audio_memory) ? audio_memory : memory; }
static void iounmap(void *mapping) {}
static void fs_ring_copy(void *ring, u32 length, u32 position, void *output, u32 count) { u8 *bytes = output; for (u32 index = 0; index < count; index++) bytes[index] = ((u8 *)ring)[(position + index) % length]; }
static int q0_send_msg(void *ccif, u32 message, u32 reserved) { system_replies++; return 0; }
static int q_send_raw(void *ccif, u32 queue, u32 data0, u32 data1, u32 channel, u32 reserved, const u8 *payload, u32 length) { raw_replies++; return 0; }

#include "pecm30-speech-shm.inc"
#include "pecm30-speech-call.inc"
#include "actual-control.inc"
#include "actual-retry.inc"
#include "actual-rearm.inc"

static void scripted_wait(void)
{
	assert(wait_action == 1 || wait_action == 2);
	if (wait_action == 1)
		speech_stop();
	else
		scripted_terminal_release();
}

static void reset(void)
{
	assert(!spin_locked && !at_tx_lock.locked && !speech_read_lock.locked);
	memset(memory, 0, sizeof(memory));
	memset(registers, 0, sizeof(registers));
	memset(audio_memory, 0, sizeof(audio_memory));
	memset(usip_memory, 0x5a, sizeof(usip_memory));
	hardware_hs1 = inject_shm_epoch = inject_shm_concurrent = usip_map_fault = false;
	inject_stage_concurrent = false;
	release_read_event = 0;
	concurrent_shm_checks = 0;
	speech_port = svc_irq_active = ccism_hs2_seen = true;
	svc_pm_preparing = svc_pm_worker_idle = false;
	svc_pm_suspended = ccif_kick_pending = false;
	memset(ccif_irqs, 0, sizeof(ccif_irqs));
	memset(&at_tty_tx_fifo, 0, sizeof(at_tty_tx_fifo));
	irq_enables = relaxes = 0;
	speech_prepared = speech_registered = speech_online = speech_client = speech_attempted = false;
	speech_rx_sequence_known = false;
	speech_epoch = speech_sequence = speech_tx_records = 0;
	speech_rx_packets = speech_rx_rejected = speech_tx_packets = speech_tx_cancelled = 0;
	speech_fault = md_src_error = md_exceptions = publish_result = register_result = wait_result = wait_action = 0;
	publications = events = stays = wakeups = io_writes = system_replies = raw_replies = 0;
	copy_fault = copy_epoch_change = allocation_fault = false;
	publish_invalidate = publish_ack = false;
	capable_raw = true;
	resource_generation = 7;
	at_smem = memory;
	svc_ccif = registers;
	put_unaligned_le32(80 * 1024, memory + 16);
	put_unaligned_le32(128 * 1024, memory + 28);
	speech_prepare();
	assert(speech_register() == 0);
	speech_set_online();
}

static struct file open_client(void)
{
	struct file file = {.f_flags = O_NONBLOCK};
	assert(speech_dev_open(NULL, &file) == 0);
	return file;
}

static void mailbox(u8 *packet, u16 identifier, bool receive, u16 sequence)
{
	memset(packet, 0, 16);
	put_unaligned_le32(U32_MAX, packet);
	put_unaligned_le16(identifier, packet + 6);
	put_unaligned_le32((receive ? 4 : 5) | ((u32)sequence << 16), packet + 8);
}

static void queue_control(const u8 *packet, unsigned int length, bool valid_tail)
{
	u8 frame[4096] = {0};
	u32 stride = 16 + ALIGN(length, 8);
	u32 write = readl(memory + 12), ring_size = readl(memory + 16);

	put_unaligned_le32(RINGBUF_HDR_MAGIC, frame);
	put_unaligned_le32(length, frame + 4);
	memcpy(frame + 8, packet, length);
	put_unaligned_le32(valid_tail ? RINGBUF_TAIL_MAGIC : 0, frame + stride - 8);
	put_unaligned_le32(RINGBUF_TAIL_MAGIC, frame + stride - 4);
	for (u32 index = 0; index < stride; index++) memory[32 + (write + index) % ring_size] = frame[index];
	put_unaligned_le32((write + stride) % ring_size, memory + 12);
}

static void test_captured_receive_and_record_copy_failures(void)
{
	u8 output[3456];
	struct file file;

	reset();
	queue_control(boot_packet, sizeof(boot_packet), true);
	handle_control_queue(registers);
	assert(speech_rx_packets == 1 && publications == 0 && !speech_attempted);
	file = open_client();
	assert(speech_dev_poll(&file, NULL) & EPOLLIN);
	assert(speech_dev_read(&file, (char *)output, 57, NULL) == -EMSGSIZE);
	assert(!kfifo_is_empty(&speech_rx_fifo));
	copy_fault = true;
	assert(speech_dev_read(&file, (char *)output, sizeof(output), NULL) == -EFAULT);
	assert(!kfifo_is_empty(&speech_rx_fifo));
	copy_fault = false;
	assert(speech_dev_read(&file, (char *)output, sizeof(output), NULL) == 58);
	assert(memcmp(output, boot_packet, 58) == 0);
	assert(speech_dev_read(&file, (char *)output, sizeof(output), NULL) == -EAGAIN);
	assert(speech_dev_release(NULL, &file) == 0 && speech_fault == 0);
}

static void test_transmit_is_async_normalized_sequenced_and_close_is_not_cleanup(void)
{
	u8 packet[3456], output[3456];
	struct pecm30_speech_message message = {.message_id = PECM30_SPEECH_ON, .buffer_type = PECM30_SPEECH_PAYLOAD,
		.payload_type = 25, .payload = output, .payload_size = 128};
	struct file file;
	size_t length;
	bool progress;
	u8 *ring;

	reset();
	file = open_client();
	memset(output, 0x83, sizeof(output));
	assert(pecm30_speech_encode_ap_user(&message, packet, sizeof(packet), &length) == 0);
	assert(speech_dev_write(&file, (char *)packet, length, NULL) == (int)length);
	assert(speech_tx_records == 1 && publications == 0 && io_writes == 0 && events && stays);
	assert(speech_busy_locked());
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(!speech_tx_records && speech_sequence == 1 && speech_tx_packets == 1);
	ring = memory + 32 + 80 * 1024;
	assert(readl(ring) == RINGBUF_HDR_MAGIC && readl(ring + 4) == length);
	assert(readl(ring + 12) == length && readl(ring + 16) == 0x80000005);
	assert(memcmp(ring + 30, output, 128) == 0);
	assert(readl(ring + 8 + ALIGN(length, 8)) == RINGBUF_TAIL_MAGIC);
	assert(publications == 1);
	speech_dev_release(NULL, &file);
	assert(speech_fault == -EOWNERDEAD);
	assert(speech_dev_open(NULL, &file) == -EOWNERDEAD);
}

static void test_ring_wrap_sequence_wrap_and_mailbox_parameters(void)
{
	u8 packet[16], frame[32];
	u32 ring_size = 128 * 1024;
	struct file file;
	bool progress;

	reset();
	file = open_client();
	mailbox(packet, 0x2fa0, false, 0);
	put_unaligned_le16(0x1234, packet + 4);
	put_unaligned_le32(0xabcdef01, packet + 12);
	put_unaligned_le32(ring_size - 8, memory + 20);
	put_unaligned_le32(ring_size - 8, memory + 24);
	speech_sequence = 0x7fff;
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == 16);
	assert(speech_tx_drain(&progress) == 0 && progress);
	fs_ring_copy(memory + 32 + 80 * 1024, ring_size, ring_size - 8, frame, sizeof(frame));
	assert(readl(frame + 16) == 0xffff0005);
	assert(get_unaligned_le16(frame + 12) == 0x1234 && get_unaligned_le16(frame + 14) == 0x2fa0);
	assert(readl(frame + 20) == 0xabcdef01 && readl(memory + 24) == 24);
	put_unaligned_le32(24, memory + 20);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == 16);
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(readl(memory + 32 + 80 * 1024 + 24 + 16) == 0x80000005);
	speech_dev_release(NULL, &file);
}

static void test_generation_change_during_publication_does_not_pop_a_cancelled_queue(void)
{
	u8 packet[16];
	struct file file;
	bool progress;

	reset();
	file = open_client();
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	publish_invalidate = true;
	assert(speech_tx_drain(&progress) == -ESTALE && !progress);
	assert(speech_fault == -ESTALE && !speech_tx_records && kfifo_is_empty(&speech_tx_fifo));
	assert(speech_tx_cancelled == 1 && speech_tx_packets == 1);
	assert(speech_tx_drain(&progress) == 0 && !progress && publications == 1);
	speech_dev_release(NULL, &file);
}

static void test_full_ring_has_bounded_retry_and_post_publication_failure_is_never_replayed(void)
{
	u8 packet[16];
	struct file file;
	struct ccif_retry retry = {.budget_ms = 5000};
	bool progress;

	reset();
	file = open_client();
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	put_unaligned_le32(8, memory + 20);
	assert(speech_tx_drain(&progress) == -EAGAIN && !progress);
	assert(speech_tx_records == 1 && speech_sequence == 0 && !publications && !io_writes);
	jiffies = 100;
	assert(ccif_retry_timeout(&retry, true, progress) == 2);
	jiffies = 5100;
	assert(ccif_retry_timeout(&retry, true, false) == -ETIMEDOUT);
	speech_fail(-ETIMEDOUT);
	assert(speech_fault == -ETIMEDOUT && !speech_tx_records);
	speech_dev_release(NULL, &file);

	for (unsigned int index = 0; index < 3; index++) {
		const int errors[] = {-EIO, -EAGAIN, -ETIMEDOUT};

		reset();
		file = open_client();
		assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
		publish_result = errors[index];
		assert(speech_tx_drain(&progress) == errors[index] && !progress);
		assert(speech_attempted && speech_tx_packets == 1 && speech_fault == errors[index] && !speech_tx_records);
		assert(readl(memory + 24) == 32 && publications == 1);
		assert(speech_tx_drain(&progress) == 0 && !progress && publications == 1);
		speech_dev_release(NULL, &file);
	}
}

static void test_access_exclusivity_pm_cancel_and_generation(void)
{
	u8 packet[16];
	struct file file = {0}, second = {0};
	bool progress;

	reset();
	capable_raw = false;
	assert(speech_dev_open(NULL, &file) == -EPERM);
	capable_raw = true;
	file = open_client();
	assert(speech_dev_open(NULL, &second) == -EBUSY);
	mailbox(packet, 0x2fa0, false, 0);
	svc_pm_preparing = true;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -EHOSTDOWN && !speech_tx_records);
	svc_pm_preparing = false;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	speech_dev_release(NULL, &file);
	assert(speech_fault == 0 && speech_tx_cancelled == 1 && !speech_attempted);
	file = open_client();
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	speech_fail(-ESTALE);
	assert(speech_dev_poll(&file, NULL) == (EPOLLERR | EPOLLHUP));
	assert(speech_tx_drain(&progress) == 0 && !progress && !publications);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -ESTALE);
	speech_dev_release(NULL, &file);
}

static void test_receive_sequence_gap_overflow_and_failing_copy_identity(void)
{
	u8 packet[3456] = {0}, output[3456];
	struct file file;

	reset();
	mailbox(packet, 0xaf70, true, 0x8000);
	speech_receive_packet(packet, 16);
	mailbox(packet, 0xaf70, true, 0x8002);
	speech_receive_packet(packet, 16);
	assert(speech_fault == -EPROTO && speech_rx_rejected == 1 && svc_irq_active);
	reset();
	for (unsigned int index = 0; index < 4000 && !speech_fault; index++) {
		mailbox(packet, 0xaf70, true, 0x8000 | index);
		speech_receive_packet(packet, 16);
	}
	assert(speech_fault == -ENOBUFS && svc_irq_active && !publications);
	reset();
	speech_receive_packet(boot_packet, 58);
	file = open_client();
	copy_epoch_change = true;
	assert(speech_dev_read(&file, (char *)output, sizeof(output), NULL) == -ESTALE);
	assert(!kfifo_is_empty(&speech_rx_fifo));
	speech_dev_release(NULL, &file);
}

static void test_control_audio_is_not_system_message_and_bad_footer_is_not_consumed(void)
{
	u8 packet[272] = {0};
	u32 before;

	reset();
	put_unaligned_le32(sizeof(packet), packet + 4);
	put_unaligned_le32(0x80000004, packet + 8);
	put_unaligned_le32(0xaf700100, packet + 12);
	put_unaligned_le16(0x1234, packet + 16);
	put_unaligned_le16(sizeof(packet) - 26, packet + 20);
	queue_control(packet, sizeof(packet), true);
	handle_control_queue(registers);
	assert(speech_rx_packets == 1 && system_replies == 0 && raw_replies == 0);
	reset();
	queue_control(boot_packet, 58, false);
	before = readl(memory + 8);
	handle_control_queue(registers);
	assert(speech_fault == -EPROTO && readl(memory + 8) == before && !speech_rx_packets);
}

static void test_blocking_reader_shutdown_and_constructor_failure(void)
{
	u8 output[16];
	struct file file;

	reset();
	file = open_client();
	file.f_flags = 0;
	wait_action = 1;
	assert(speech_dev_read(&file, (char *)output, sizeof(output), NULL) == -ENODEV);
	assert(!speech_online);
	speech_dev_release(NULL, &file);
	speech_unregister();
	assert(!speech_registered);
	reset();
	speech_unregister();
	register_result = -ENOMEM;
	assert(speech_register() == -ENOMEM && !speech_registered);
	speech_port = false;
	assert(speech_register() == 0);
	speech_stop();
	assert(!speech_registered);
}

static void test_all_wire_lengths_and_invalid_formats(void)
{
	u8 packet[3456], payload[3434] = {0};
	struct pecm30_speech_message message = {.message_id = 0x2f20, .buffer_type = PECM30_SPEECH_PAYLOAD,
		.payload_type = 25, .payload = payload};
	size_t length;

	assert(SPEECH_PACKET_MAX == PECM30_SPEECH_PACKET_MAX);
	for (unsigned int count = 0; count <= sizeof(payload); count++) {
		message.payload_size = count;
		assert(pecm30_speech_encode_ap_user(&message, packet, sizeof(packet), &length) == 0);
		assert(speech_packet_valid(packet, length, true));
		put_unaligned_le32(length, packet + 4);
		assert(!speech_packet_valid(packet, length, true));
	}
	for (unsigned int count = 0; count <= PECM30_SPEECH_MD_PAYLOAD_MAX; count++) {
		memset(packet, 0, sizeof(packet));
		put_unaligned_le32(0x04035cb4, packet);
		put_unaligned_le32(count + 26, packet + 4);
		put_unaligned_le32(0x80000004, packet + 8);
		put_unaligned_le16(0xafa0, packet + 14);
		put_unaligned_le16(0x1234, packet + 16);
		put_unaligned_le16(count, packet + 20);
		assert(speech_packet_valid(packet, count + 26, false));
		put_unaligned_le16(0xa2a2, packet + 16);
		assert(!speech_packet_valid(packet, count + 26, false));
	}
	mailbox(packet, 0x2fa0, false, 0);
	for (unsigned int count = 0; count < 16; count++)
		assert(!speech_packet_valid(packet, count, true));
	put_unaligned_le16(1, packet + 10);
	assert(!speech_packet_valid(packet, 16, true));
	put_unaligned_le16(0, packet + 10);
	put_unaligned_le16(0xafa0, packet + 6);
	assert(!speech_packet_valid(packet, 16, true));
}

static void test_fifo_capacity_budget_and_maximum_packet(void)
{
	u8 packet[3456], payload[3434] = {0};
	struct pecm30_speech_message message = {.message_id = 0x2f20, .buffer_type = PECM30_SPEECH_PAYLOAD,
		.payload_type = 25, .payload = payload, .payload_size = sizeof(payload)};
	struct file file;
	size_t length;
	unsigned int records = 0;
	bool progress;

	reset();
	file = open_client();
	assert(pecm30_speech_encode_ap_user(&message, packet, sizeof(packet), &length) == 0);
	while (speech_dev_write(&file, (char *)packet, length, NULL) == (int)length) records++;
	assert(records == 18 && speech_tx_records == 18 && publications == 0);
	assert(!(speech_dev_poll(&file, NULL) & EPOLLOUT));
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(speech_tx_records == 18 - SPEECH_TX_BUDGET && publications == SPEECH_TX_BUDGET);
	assert(speech_dev_poll(&file, NULL) & EPOLLOUT);
	assert(readl(memory + 24) == SPEECH_TX_BUDGET * (3456 + 16));
	speech_dev_release(NULL, &file);
	assert(speech_fault == -EOWNERDEAD && speech_tx_cancelled == 10);
}

static void test_invalid_ring_metadata_allocation_and_owner_generation(void)
{
	u8 packet[16];
	struct file file = {0};
	bool progress;

	reset();
	allocation_fault = true;
	assert(speech_dev_open(NULL, &file) == -ENOMEM && !speech_client);
	allocation_fault = false;
	file = open_client();
	mailbox(packet, 0x2fa0, false, 0);
	allocation_fault = true;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -ENOMEM && !speech_tx_records);
	allocation_fault = false;
	resource_generation++;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -ENODEV);
	resource_generation--;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	put_unaligned_le32(80 * 1024 - 8, memory + 16);
	assert(speech_tx_drain(&progress) == -EIO && !progress);
	assert(speech_fault == -EIO && !speech_attempted && !publications && !io_writes);
	speech_dev_release(NULL, &file);
}

static struct pecm30_speech_shm_request shm_request(void)
{
	struct pecm30_speech_shm_request request = {.version = PECM30_SPEECH_SHM_ABI,
		.epoch = speech_epoch, .generation = resource_generation,
		.header_version = 0xaa55, .modem_version = 0x3000};

	return request;
}

static struct file *concurrent_shm_file;

static void test_shm_concurrent_access(void)
{
	u8 packet[16];
	__poll_t state;

	assert(speech_shm_busy && at_tx_lock.locked && !spin_locked);
	state = speech_dev_poll(concurrent_shm_file, NULL);
	assert((state & (EPOLLIN | EPOLLRDNORM)) == (EPOLLIN | EPOLLRDNORM));
	assert(!(state & (EPOLLOUT | EPOLLWRNORM | EPOLLERR | EPOLLHUP)));
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(concurrent_shm_file, (char *)packet, sizeof(packet), NULL) == -EBUSY);
	assert(!speech_tx_records && !publications);
	concurrent_shm_checks++;
}

static void test_shm_busy_poll_and_write_agree_throughout_format_and_parameter_copy(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	u8 parameters[PECM30_SPEECH_USIP_BLOB_SIZE];
	unsigned int format_checks;

	reset();
	file = open_client();
	concurrent_shm_file = &file;
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	inject_shm_concurrent = true;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
	assert(!speech_shm_busy && concurrent_shm_checks > 400 && !publications);
	assert(speech_dev_poll(&file, NULL) & EPOLLOUT);
	format_checks = concurrent_shm_checks;
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == 0);
	assert(speech_usip_ready && !speech_usip_cursor && !speech_shm_busy);
	memset(parameters, 0xa6, sizeof(parameters));
	request = shm_request();
	request.data = (uintptr_t)parameters;
	request.length = sizeof(parameters);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == 0);
	assert(concurrent_shm_checks > format_checks && !speech_shm_busy);
	assert(speech_dev_poll(&file, NULL) & EPOLLOUT);
	inject_shm_concurrent = false;
	concurrent_shm_file = NULL;
	speech_dev_release(NULL, &file);
}

static void test_explicit_shm_initialization_parameter_upload_and_stale_receipt(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	u8 parameters[PECM30_SPEECH_USIP_BLOB_SIZE];
	unsigned int writes;

	reset();
	file = open_client();
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INFO, (unsigned long)&request) == 0);
	assert(request.flags == 0 && !io_writes && !speech_attempted);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EOPNOTSUPP);
	assert(!io_writes && !speech_shm_ready);
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
	assert(speech_shm_ready && speech_attempted && !publications && !speech_tx_records);
	assert(request.flags == (PECM30_SPEECH_SHM_ALIVE | PECM30_SPEECH_SHM_READY));
	assert(pecm30_shm_get32(audio_memory + 32) == 1 && pecm30_shm_get32(audio_memory + 124) == 124);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == 0);
	assert(request.flags == (PECM30_SPEECH_SHM_ALIVE | PECM30_SPEECH_SHM_READY | PECM30_SPEECH_SHM_USIP_READY));
	assert(usip_memory[0] == 0x5a && usip_memory[3112] == 0x5a && usip_memory[16384] == 0x5a);
	memset(parameters, 0xa6, sizeof(parameters));
	request = shm_request();
	request.data = (uintptr_t)parameters;
	request.length = sizeof(parameters);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_PARAMS, (unsigned long)&request) == -EOPNOTSUPP);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == 0);
	assert(request.write_index == 0 && request.next_index == sizeof(parameters) && speech_shm_params_copied);
	assert(memcmp(usip_memory + 16384, parameters, sizeof(parameters)) == 0 && !readl(audio_memory + 52));
	assert(!publications && !speech_tx_records && !speech_shm_voice_started);
	writes = io_writes;
	request.flags = request.next_index = 0;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -ESTALE);
	assert(io_writes == writes && !speech_fault);
	speech_dev_release(NULL, &file);
	assert(speech_fault == -EOWNERDEAD);
}

static void test_shm_profile_epoch_pm_reader_and_hardware_guards(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;

	reset();
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	request.epoch++;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -ESTALE);
	request = shm_request();
	request.modem_version++;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EOPNOTSUPP);
	request = shm_request();
	svc_pm_preparing = true;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EHOSTDOWN);
	svc_pm_preparing = false;
	put_unaligned_le32(2, audio_memory + 36);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EBUSY);
	put_unaligned_le32(0, audio_memory + 36);
	put_unaligned_le32(BIT(16), registers + CCIF_RCHNUM);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -ESTALE);
	put_unaligned_le32(CCIF_HS1, registers + CCIF_RCHNUM);
	hardware_hs1 = true;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -ESTALE);
	assert(!io_writes && !speech_shm_ready && !speech_attempted);
	speech_dev_release(NULL, &file);
}

static void test_shm_partial_epoch_loss_and_successful_copy_with_lost_receipt_do_not_retry(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	unsigned int writes;

	reset();
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	inject_shm_epoch = true;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -ESTALE);
	assert(speech_fault == -ESTALE && speech_attempted && !speech_shm_ready && io_writes == 1);
	writes = io_writes;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -ESTALE);
	assert(io_writes == writes);
	speech_dev_release(NULL, &file);

	reset();
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	copy_fault = true;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EFAULT);
	assert(speech_shm_ready && speech_attempted && speech_fault == -EOWNERDEAD);
	writes = io_writes;
	copy_fault = false;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == -EOWNERDEAD);
	assert(io_writes == writes);
	speech_dev_release(NULL, &file);
}

static void test_shm_never_reconfigures_after_voice_tx_and_rejects_a_new_alive(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	u8 packet[58], parameters[PECM30_SPEECH_USIP_BLOB_SIZE] = {0};
	unsigned int writes;
	bool progress;

	reset();
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == 0);
	mailbox(packet, 0x2f20, false, 0);
	speech_shm_busy = true;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -EBUSY);
	speech_shm_busy = false;
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	assert(speech_tx_drain(&progress) == 0 && progress && speech_shm_voice_started);
	writes = io_writes;
	request = shm_request();
	request.data = (uintptr_t)parameters;
	request.length = sizeof(parameters);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -EBUSY);
	assert(io_writes == writes && !speech_shm_params_copied);
	memcpy(packet, boot_packet, sizeof(packet));
	put_unaligned_le16(0x8001, packet + 10);
	speech_receive_packet(packet, sizeof(packet));
	assert(speech_fault == -ESTALE);
	speech_dev_release(NULL, &file);
}

static void test_usip_uninitialized_short_oversized_and_queued_requests_do_not_write(void)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	u8 packet[16], parameters[PECM30_SPEECH_USIP_BLOB_SIZE] = {0};
	unsigned int writes;

	reset();
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INFO, (unsigned long)&request) == 0);
	assert(request.flags == PECM30_SPEECH_SHM_ALIVE && !io_writes);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == -EBUSY);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
	request = shm_request();
	request.data = (uintptr_t)parameters;
	request.length = sizeof(parameters);
	writes = io_writes;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -EBUSY);
	request.length = 12272;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -EMSGSIZE);
	request.length = sizeof(parameters) + 1;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -EMSGSIZE);
	assert(io_writes == writes && !speech_usip_ready);
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == -EBUSY);
	assert(io_writes == writes && !publications);
	speech_dev_release(NULL, &file);
}

static void test_usip_partial_copy_lost_receipt_and_changed_scope_never_allow_retry(void)
{
	static u8 parameters[PECM30_SPEECH_USIP_BLOB_SIZE];
	struct pecm30_speech_shm_request request;
	struct file file;
	unsigned int writes;
	int expected;

	for (unsigned int fault = 0; fault < 3; fault++) {
		reset();
		file = open_client();
		speech_receive_packet(boot_packet, sizeof(boot_packet));
		request = shm_request();
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
		request = shm_request();
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == 0);
		request = shm_request();
		request.data = (uintptr_t)parameters;
		request.length = sizeof(parameters);
		writes = io_writes;
		inject_shm_epoch = fault == 0;
		copy_fault = fault == 1;
		copy_epoch_change = fault == 2;
		expected = fault == 1 ? -EFAULT : -ESTALE;
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == expected);
		if (fault == 0) {
			assert(io_writes == writes + 1 && !speech_usip_cursor && !speech_shm_params_copied);
		} else {
			assert(speech_usip_cursor == sizeof(parameters) && speech_shm_params_copied);
			assert(!publications && !speech_tx_records);
		}
		assert(speech_fault == (fault == 1 ? -EOWNERDEAD : -ESTALE));
		writes = io_writes;
		inject_shm_epoch = copy_fault = copy_epoch_change = false;
		request = shm_request();
		request.data = (uintptr_t)parameters;
		request.length = sizeof(parameters);
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == speech_fault);
		assert(io_writes == writes);
		speech_dev_release(NULL, &file);
	}
}

static void test_usip_mapping_failure_leaves_no_partial_ccci_mapping(void)
{
	reset();
	speech_unregister();
	usip_map_fault = true;
	assert(speech_register() == -ENOMEM);
	assert(!speech_registered && !speech_shm_mapping && !speech_usip_mapping);
	usip_map_fault = false;
}

static u8 managed_parameters[49152];
static u8 managed_route_parameters[3][49152];
static struct pecm30_speech_shm_request managed_receipt;

static struct pecm30_speech_call_request call_request(void)
{
	struct pecm30_speech_call_request request = {.version = PECM30_SPEECH_CALL_ABI,
		.epoch = speech_epoch, .generation = resource_generation};

	return request;
}

static long call_ioctl(struct file *file, unsigned int command)
{
	struct pecm30_speech_call_request request = call_request();

	if (command == PECM30_SPEECH_CALL_CLAIM)
		request.timeout_ms = 300;
	if (command == PECM30_SPEECH_CALL_CANCEL || command == PECM30_SPEECH_CALL_RESET ||
	    command == PECM30_SPEECH_CALL_RELEASE) {
		request.call_id = speech_call.call_id;
		request.transaction_id = speech_call.transaction_id;
	}
	return speech_shm_ioctl(file, command, (unsigned long)&request);
}

static void consume_packet(struct file *file)
{
	u8 packet[3456];

	assert(speech_dev_read(file, (char *)packet, sizeof(packet), NULL) > 0);
}

static void managed_copy_parameters(struct file *file)
{
	managed_receipt = shm_request();
	managed_receipt.data = (uintptr_t)managed_parameters;
	managed_receipt.length = sizeof(managed_parameters);
	managed_receipt.write_index = speech_usip_cursor;
	assert(speech_shm_ioctl(file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&managed_receipt) == 0);
	assert(speech_call.parameters_valid);
}

static struct file managed_client(bool claim)
{
	struct pecm30_speech_shm_request request;
	struct file file;
	u8 packet[16];
	bool progress;

	reset();
	jiffies = 0;
	file = open_client();
	speech_receive_packet(boot_packet, sizeof(boot_packet));
	consume_packet(&file);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_SHM_INIT, (unsigned long)&request) == 0);
	request = shm_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_INIT, (unsigned long)&request) == 0);
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	assert(speech_tx_drain(&progress) == 0 && progress);
	put_unaligned_le32(readl(memory + 24), memory + 20);
	if (claim)
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_CLAIM) == 0);
	managed_copy_parameters(&file);
	return file;
}

static void managed_on_packet(u8 *packet)
{
	struct pecm30_speech_info_config config = {.sample_rate = 32000, .output_device = 1};
	u8 info[128];
	struct pecm30_speech_message message = {.buffer_type = PECM30_SPEECH_PAYLOAD, .message_id = 0x2f20,
		.payload_type = 25, .payload_size = sizeof(info), .payload = info};
	size_t length;

	assert(pecm30_speech_info_encode(&config, speech_epoch, resource_generation, &managed_receipt,
		managed_parameters, sizeof(managed_parameters), info, sizeof(info)) == 0);
	assert(pecm30_speech_encode_ap_user(&message, packet, 150, &length) == 0 && length == 150);
}

static void managed_on(struct file *file)
{
	u8 packet[150];
	bool progress;

	managed_on_packet(packet);
	assert(speech_dev_write(file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	assert(speech_call.phase == PECM30_SPEECH_CALL_ON_QUEUED);
	assert(speech_call_timeout() == MAX_SCHEDULE_TIMEOUT && speech_call_busy());
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(speech_call.phase == PECM30_SPEECH_CALL_ON_WAIT && speech_call.pending_id == 0x2f20);
	assert(speech_call_timeout() == 300);
}

static void managed_ack(u16 identifier)
{
	u8 packet[16];

	mailbox(packet, identifier, true, 0x8000 | ((speech_rx_sequence + 1) & 0x7fff));
	put_unaligned_le16(0xffff, packet + 4);
	put_unaligned_le32(0xffffffff, packet + 12);
	speech_receive_packet(packet, sizeof(packet));
}

static void managed_ack_published(void)
{
	managed_ack(speech_call.pending_id | 0x8000);
}

static void managed_off(struct file *file)
{
	u8 packet[16];
	bool progress;

	mailbox(packet, 0x2f21, false, 0);
	assert(speech_dev_write(file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	assert(speech_call.phase == PECM30_SPEECH_CALL_OFF_QUEUED);
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(speech_call.phase == PECM30_SPEECH_CALL_OFF_WAIT);
}

static void test_managed_call_ack_reset_and_second_call_keep_owner_and_memory_boundaries(void)
{
	struct file file = managed_client(true);
	struct pecm30_speech_call_request status;
	struct pecm30_speech_shm_request request;
	static u8 expected_audio[53248], expected_usip[196608];
	u8 packet[150];
	unsigned int published;

	_Static_assert(sizeof(status) == 64, "call ioctl ABI changed");
	_Static_assert(offsetof(struct pecm30_speech_call_request, call_id) == 32, "call ioctl alignment changed");
	managed_on(&file);
	request = shm_request();
	request.data = (uintptr_t)managed_parameters;
	request.length = sizeof(managed_parameters);
	request.write_index = speech_usip_cursor;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_PARAMS, (unsigned long)&request) == -EBUSY);
	status = call_request();
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_INFO, (unsigned long)&status) == 0);
	assert(status.flags == PECM30_SPEECH_CALL_MANAGED && status.call_id == 1 && status.transaction_id == 1);
	assert(status.phase == PECM30_SPEECH_CALL_ON_WAIT && status.pending_id == 0x2f20);
	managed_ack(0xaf20);
	assert(!speech_fault && speech_call.phase == PECM30_SPEECH_CALL_ACTIVE);
	assert(speech_call.last_ack_param16 == 0xffff && speech_call.last_ack_param32 == 0xffffffff);
	consume_packet(&file);
	published = publications;
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0 && publications == published);
	assert(speech_call.stop_requested && speech_call.phase == PECM30_SPEECH_CALL_ACTIVE);
	managed_off(&file);
	managed_ack(0xaf21);
	assert(!speech_fault && speech_call.phase == PECM30_SPEECH_CALL_RESET_REQUIRED);
	assert(speech_shm_voice_started && speech_shm_params_copied && speech_busy_locked());
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EBUSY);
	consume_packet(&file);
	for (unsigned int offset = 48; offset <= 80; offset += 16) {
		put_unaligned_le32(8, audio_memory + offset);
		put_unaligned_le32(16, audio_memory + offset + 4);
	}
	put_unaligned_le32(2, audio_memory + 36);
	memcpy(expected_audio, audio_memory, sizeof(expected_audio));
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EBUSY && !speech_fault);
	assert(memcmp(expected_audio, audio_memory, sizeof(expected_audio)) == 0);
	put_unaligned_le32(0, audio_memory + 36);
	memcpy(expected_audio, audio_memory, sizeof(expected_audio));
	memcpy(expected_usip, usip_memory, sizeof(expected_usip));
	for (unsigned int offset = 48; offset <= 80; offset += 16)
		memset(expected_audio + offset, 0, 8);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0 && !speech_fault);
	assert(memcmp(expected_audio, audio_memory, sizeof(expected_audio)) == 0);
	assert(memcmp(expected_usip, usip_memory, sizeof(expected_usip)) == 0);
	assert(speech_call.phase == PECM30_SPEECH_CALL_IDLE && !speech_call.parameters_valid &&
	       !speech_shm_voice_started && !speech_shm_params_copied && !speech_usip_cursor);
	assert(!speech_busy_locked() && !(speech_dev_poll(&file, NULL) & EPOLLOUT));
	managed_copy_parameters(&file);
	managed_on_packet(packet);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	published = publications;
	assert(speech_call.call_id == 2 && speech_call.transaction_id == 3);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0 && publications == published);
	assert(!speech_tx_records && speech_call.phase == PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED && !speech_call.pending_id);
	assert(!speech_shm_voice_started && speech_call.stop_requested);
	assert(speech_call.on_cancelled && speech_busy_locked());
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
	assert(speech_call.phase == PECM30_SPEECH_CALL_IDLE && speech_call.on_cancelled);
	assert(!speech_usip_cursor && !speech_shm_params_copied && !speech_busy_locked());
	speech_dev_release(NULL, &file);
	assert(speech_fault == -EOWNERDEAD);
}

static void test_cancelled_on_requires_reset_without_forging_off_ack(void)
{
	for (unsigned int queued = 0; queued < 2; queued++) {
		struct file file = managed_client(true);
		struct pecm30_speech_call_request request;
		u8 packet[150];
		unsigned int published = publications;

		managed_on_packet(packet);
		if (queued)
			assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0);
		assert(publications == published && speech_busy_locked() && !speech_shm_voice_started);
		assert(speech_call.phase == PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED && speech_call.on_cancelled);
		assert(!speech_call.last_ack_id && !speech_tx_records && !speech_call.pending_id);
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EBUSY);
		put_unaligned_le32(2, audio_memory + 36);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EBUSY && speech_busy_locked());
		put_unaligned_le32(0, audio_memory + 36);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0 && !speech_busy_locked());
		request = call_request();
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_INFO, (unsigned long)&request) == 0);
		assert(request.flags == (PECM30_SPEECH_CALL_MANAGED | PECM30_SPEECH_CALL_STOP_REQUESTED |
			PECM30_SPEECH_CALL_ON_CANCELLED));
		assert(request.call_id == queued && request.transaction_id == queued && !request.last_ack_id);
		assert(!speech_shm_params_copied && !speech_usip_cursor && speech_attempted);
		managed_copy_parameters(&file);
		managed_on(&file);
		assert(!speech_call.on_cancelled && !speech_call.stop_requested);
		assert(speech_call.call_id == queued + 1 && speech_call.transaction_id == queued + 1);
		speech_dev_release(NULL, &file);
		assert(speech_fault == -EOWNERDEAD);
	}
}

static void test_managed_wrong_early_duplicate_stale_and_late_ack_never_complete_a_transaction(void)
{
	struct file file;
	u8 packet[150];
	unsigned int phase, writes;

	for (unsigned int scenario = 0; scenario < 7; scenario++) {
		file = managed_client(true);
		if (scenario == 1) {
			managed_on_packet(packet);
			assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		} else if (scenario != 0)
			managed_on(&file);
		if (scenario == 3) {
			managed_ack(0xaf20);
			consume_packet(&file);
		}
		phase = speech_call.phase;
		writes = io_writes;
		if (scenario == 4) {
			jiffies = speech_call.deadline;
			assert(speech_call_timeout() == -ETIMEDOUT);
			speech_fail(-ETIMEDOUT);
		}
		if (scenario == 5)
			resource_generation++;
		if (scenario == 6) {
			memset(packet, 0, 26);
			put_unaligned_le32(26, packet + 4);
			put_unaligned_le32(4 | ((u32)(0x8000 | ((speech_rx_sequence + 1) & 0x7fff)) << 16), packet + 8);
			put_unaligned_le16(0xaf20, packet + 14);
			put_unaligned_le16(0x1234, packet + 16);
			speech_receive_packet(packet, 26);
		} else
			managed_ack(scenario == 0 || scenario == 2 ? 0xaf21 : 0xaf20);
		assert(speech_fault && speech_call.phase == phase && io_writes == writes);
		assert(speech_call.last_ack_id == (scenario == 3 ? 0xaf20 : 0));
		speech_dev_release(NULL, &file);
	}
}

static void test_managed_cancel_waits_for_on_ack_off_ack_and_never_replays_publication_errors(void)
{
	struct file file = managed_client(true);
	struct pecm30_speech_call_request stale;
	u8 packet[150];
	bool progress;
	unsigned int published;

	managed_on(&file);
	stale = call_request();
	stale.call_id = speech_call.call_id;
	stale.transaction_id = speech_call.transaction_id;
	published = publications;
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0 && publications == published);
	assert(speech_call.phase == PECM30_SPEECH_CALL_ON_WAIT && speech_call.stop_requested);
	managed_ack(0xaf20);
	consume_packet(&file);
	managed_on_packet(packet);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EBUSY);
	mailbox(packet, 0x2f21, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0 && speech_tx_records == 1);
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(speech_call.phase == PECM30_SPEECH_CALL_OFF_WAIT);
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_CANCEL, (unsigned long)&stale) == -ESTALE);
	assert(speech_call.phase == PECM30_SPEECH_CALL_OFF_WAIT && speech_call.pending_id == 0x2f21);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0);
	assert(speech_call.phase == PECM30_SPEECH_CALL_OFF_WAIT);
	speech_dev_release(NULL, &file);

	file = managed_client(true);
	managed_on_packet(packet);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	publish_result = -EAGAIN;
	assert(speech_tx_drain(&progress) == -EAGAIN && !progress && speech_fault == -EAGAIN);
	published = publications;
	assert(speech_call.phase == PECM30_SPEECH_CALL_ON_WAIT && speech_shm_voice_started);
	assert(speech_tx_drain(&progress) == 0 && !progress && publications == published);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EAGAIN);
	speech_dev_release(NULL, &file);
}

static void test_managed_claim_scope_bad_info_foreign_messages_and_lost_receipts_are_not_bypasses(void)
{
	struct file file = managed_client(true);
	struct pecm30_speech_call_request request;
	u8 packet[150];
	const unsigned int corrupt[] = {0, 1, 3, 4, 5, 6, 12, 14, 20, 24, 28, 52, 84, 85};
	bool progress;

	for (unsigned int index = 0; index < sizeof(corrupt) / sizeof(corrupt[0]); index++) {
		managed_on_packet(packet);
		packet[22 + corrupt[index]] ^= 0x80;
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EBADMSG);
		assert(!speech_tx_records && !speech_call.call_id && !speech_call.transaction_id);
	}
	mailbox(packet, 0x2f21, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -EINVAL);
	mailbox(packet, 0x2f7b, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -EOPNOTSUPP);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EBUSY);
	request = call_request();
	request.epoch++;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_CANCEL, (unsigned long)&request) == -ESTALE);
	request = call_request();
	request.reserved[0] = 1;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_INFO, (unsigned long)&request) == -EINVAL);
	request = call_request();
	request.call_id = 1;
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_CANCEL, (unsigned long)&request) == -ESTALE);
	speech_call.transaction_id = ~(u64)0;
	managed_on_packet(packet);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EOVERFLOW);
	speech_call.transaction_id = 0;
	speech_dev_release(NULL, &file);

	file = managed_client(false);
	mailbox(packet, 0x2f00, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	assert(speech_tx_drain(&progress) == 0 && progress);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CLAIM) == -EBUSY && !speech_call.managed);
	speech_dev_release(NULL, &file);

	file = managed_client(false);
	copy_fault = true;
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CLAIM) == -EFAULT);
	assert(speech_fault == -EOWNERDEAD && speech_call.managed);
	copy_fault = false;
	speech_dev_release(NULL, &file);

	file = managed_client(true);
	managed_on(&file);
	managed_ack(0xaf20);
	consume_packet(&file);
	managed_off(&file);
	managed_ack(0xaf21);
	consume_packet(&file);
	copy_fault = true;
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == -EFAULT);
	assert(speech_fault == -EOWNERDEAD && speech_call.phase == PECM30_SPEECH_CALL_IDLE && speech_attempted);
	copy_fault = false;
	speech_dev_release(NULL, &file);
}

static void test_managed_publication_and_ack_are_atomic_and_timer_does_not_start_at_enqueue(void)
{
	struct file file = managed_client(true);
	u8 packet[150];
	bool progress;
	u32 cursor;
	unsigned int published;

	managed_on_packet(packet);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
	put_unaligned_le32((readl(memory + 24) + 8) % (128 * 1024), memory + 20);
	assert(speech_tx_drain(&progress) == -EAGAIN && !progress && !speech_fault);
	assert(speech_call.phase == PECM30_SPEECH_CALL_ON_QUEUED && speech_call_timeout() == MAX_SCHEDULE_TIMEOUT);
	jiffies = 250;
	put_unaligned_le32(readl(memory + 24), memory + 20);
	publish_ack = true;
	assert(speech_tx_drain(&progress) == 0 && progress && !speech_fault);
	assert(speech_call.deadline == 550 && speech_call.phase == PECM30_SPEECH_CALL_ACTIVE);
	assert(!speech_tx_records && speech_call.last_ack_id == 0xaf20);
	consume_packet(&file);
	mailbox(packet, 0x2f21, false, 0);
	assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
	publish_ack = true;
	assert(speech_tx_drain(&progress) == 0 && progress && !speech_fault);
	assert(speech_call.phase == PECM30_SPEECH_CALL_RESET_REQUIRED && speech_call.last_ack_id == 0xaf21);
	consume_packet(&file);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
	speech_dev_release(NULL, &file);

	for (unsigned int scenario = 0; scenario < 2; scenario++) {
		file = managed_client(true);
		managed_on_packet(packet);
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		cursor = readl(memory + 24);
		published = publications;
		if (scenario == 0)
			inject_shm_epoch = true;
		else {
			put_unaligned_le32(CCIF_HS1, registers + CCIF_RCHNUM);
			hardware_hs1 = true;
		}
		assert(speech_tx_drain(&progress) == -ESTALE && !progress && speech_fault == -ESTALE);
		assert(readl(memory + 24) == cursor && publications == published && speech_tx_packets == 1);
		assert(speech_call.phase == PECM30_SPEECH_CALL_ON_QUEUED && !speech_shm_voice_started);
		speech_dev_release(NULL, &file);
	}
}

static void test_managed_pm_busy_still_rearms_real_interrupts_until_off_reset_is_complete(void)
{
	struct file file = managed_client(true);

	managed_on(&file);
	for (unsigned int index = 0; index < ARRAY_SIZE(ccif_irqs); index++) {
		ccif_irqs[index].number = index;
		ccif_irqs[index].channels = BIT(index);
		ccif_irqs[index].requested = ccif_irqs[index].masked = true;
	}
	svc_events = 0;
	ccif_irqs_rearm(true);
	assert(!svc_pm_worker_idle && !relaxes && irq_enables == 2);
	assert(!ccif_irqs[0].masked && !ccif_irqs[1].masked);
	managed_ack(0xaf20);
	consume_packet(&file);
	managed_off(&file);
	managed_ack(0xaf21);
	consume_packet(&file);
	svc_events = 0;
	ccif_irqs_rearm(true);
	assert(!svc_pm_worker_idle && !relaxes && irq_enables == 2);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
	svc_events = 0;
	ccif_irqs_rearm(true);
	assert(svc_pm_worker_idle && relaxes == 1 && irq_enables == 2);
	speech_dev_release(NULL, &file);
}

static void managed_active(struct file *file)
{
	*file = managed_client(true);
	managed_on(file);
	managed_ack(0xaf20);
	consume_packet(file);
	assert(speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && speech_call.active_output == 1);
}

static struct pecm30_speech_stage_request stage_request(const u8 *parameters)
{
	struct pecm30_speech_stage_request request = {.version = PECM30_SPEECH_STAGE_ABI,
		.epoch = speech_epoch, .generation = resource_generation, .call_id = speech_call.call_id,
		.transaction_id = speech_call.transaction_id, .data = (uintptr_t)parameters,
		.length = 49152, .write_index = speech_usip_cursor, .header_version = 0xaa55, .modem_version = 0x3000};

	return request;
}

static void staged_packet(u8 *packet, u16 identifier, const u8 *parameters,
			  const struct pecm30_speech_stage_request *stage)
{
	struct pecm30_speech_info_config config = {.sample_rate = 32000, .output_device = stage->output_device};
	u8 info[128];
	struct pecm30_speech_message message = {.buffer_type = PECM30_SPEECH_PAYLOAD, .message_id = identifier,
		.payload_type = 25, .payload_size = 128, .payload = info};
	size_t length;

	assert(pecm30_speech_info_encode_staged(&config, speech_epoch, resource_generation,
		speech_call.call_id, speech_call.transaction_id, stage, parameters, 49152, info, sizeof(info)) == 0);
	assert(pecm30_speech_encode_ap_user(&message, packet, 150, &length) == 0 && length == 150);
}

static void scalar_packet(u8 *packet, u16 identifier, int value)
{
	struct pecm30_speech_message message;
	size_t length;

	assert(pecm30_speech_control_message(identifier, value, &message) == 0);
	assert(pecm30_speech_encode_ap_user(&message, packet, 16, &length) == 0 && length == 16);
}

static void test_active_gain_and_mute_controls_distinguish_publication_from_md_ack(void)
{
	const u16 identifiers[] = {0x2f00, 0x2f01, 0x2f05, 0x2f09, 0x2f02, 0x2f03, 0x2f08, 0x2f0a};
	struct file file;
	u8 packet[16];
	bool progress;
	struct pecm30_speech_call_request status;
	u64 transaction;

	managed_active(&file);
	for (unsigned int index = 0; index < ARRAY_SIZE(identifiers); index++) {
		u16 previous_ack = speech_call.last_ack_id;
		int kind = pecm30_speech_control_kind(identifiers[index]);

		scalar_packet(packet, identifiers[index], 1);
		transaction = speech_call.transaction_id;
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		assert(speech_call.phase == PECM30_SPEECH_CALL_CONTROL_QUEUED && speech_call.transaction_id == transaction + 1);
		assert(speech_call_timeout() == MAX_SCHEDULE_TIMEOUT);
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EBUSY);
		assert(speech_tx_drain(&progress) == 0 && progress);
		if (kind == 0) {
			assert(speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && !speech_call.pending_id && speech_call.last_async);
			assert(speech_call.last_ack_id == previous_ack && speech_call_timeout() == MAX_SCHEDULE_TIMEOUT);
		} else {
			assert(speech_call.phase == PECM30_SPEECH_CALL_CONTROL_WAIT && !speech_call.last_async);
			assert(speech_call.pending_id == identifiers[index] && speech_call_timeout() == 300);
			managed_ack(identifiers[index] | 0x8000);
			consume_packet(&file);
			assert(speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && !speech_call.pending_id && !speech_fault);
		}
		status = call_request();
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_INFO, (unsigned long)&status) == 0);
		assert(!!(status.flags & PECM30_SPEECH_CALL_LAST_ASYNC) == !kind);
	}
	managed_off(&file);
	managed_ack(0xaf21);
	consume_packet(&file);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
	speech_dev_release(NULL, &file);
}

static struct file *stage_concurrent_file;
static unsigned int stage_concurrent_checks;

static void test_stage_concurrent_access(void)
{
	u8 packet[16];

	assert(speech_shm_busy && at_tx_lock.locked && !spin_locked);
	assert(!(speech_dev_poll(stage_concurrent_file, NULL) & EPOLLOUT));
	scalar_packet(packet, 0x2f00, 0);
	assert(speech_dev_write(stage_concurrent_file, (char *)packet, sizeof(packet), NULL) == -EBUSY);
	assert(!speech_tx_records);
	stage_concurrent_checks++;
}

static void test_live_route_and_parameter_updates_stage_real_profiles_before_one_serialized_ack(void)
{
	struct file file;
	struct pecm30_speech_stage_request stage, retry;
	u8 packet[150], scalar[16];
	bool progress;
	u32 cursor, previous_output;

	managed_active(&file);
	stage_concurrent_file = &file;
	stage_concurrent_checks = 0;
	for (unsigned int round = 0; round < 8; round++) {
		const u8 *parameters = round % 4 ? managed_route_parameters[round % 4 - 1] : managed_parameters;
		u32 output = get_unaligned_le16(parameters + 3084);
		u16 identifier = round & 1 ? 0x2f7b : 0x2f2b;

		previous_output = speech_call.active_output;
		cursor = speech_usip_cursor;
		stage = stage_request(parameters);
		inject_stage_concurrent = true;
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) == 0);
		inject_stage_concurrent = false;
		assert(stage_concurrent_checks > 0 && speech_call.parameters_staged && speech_call.active_output == previous_output);
		assert(stage.flags == 31 && stage.output_device == output && stage.write_index == (cursor + 49152 > 180192 ? 0 : cursor));
		assert(memcmp(usip_memory + 16384 + stage.write_index, parameters, 49152) == 0);
		assert(usip_memory[0] == 0x5a && usip_memory[3112] == 0x5a && usip_memory[16383] == 0x5a);
		retry = stage_request(parameters);
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&retry) == -EBUSY);
		scalar_packet(scalar, 0x2f00, 1);
		assert(speech_dev_write(&file, (char *)scalar, sizeof(scalar), NULL) == -EBUSY);
		staged_packet(packet, identifier, parameters, &stage);
		packet[22 + 24] ^= 1;
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -EBADMSG);
		packet[22 + 24] ^= 1;
		assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		assert(speech_call.phase == PECM30_SPEECH_CALL_CONTROL_QUEUED && speech_call.active_output == previous_output);
		assert(speech_tx_drain(&progress) == 0 && progress && speech_call.phase == PECM30_SPEECH_CALL_CONTROL_WAIT);
		assert(speech_call.active_output == previous_output);
		managed_ack(identifier | 0x8000);
		consume_packet(&file);
		assert(speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && !speech_call.parameters_staged && !speech_fault);
		assert(speech_call.active_output == output && speech_shm_voice_started && speech_call.call_id == 1);
	}
	stage_concurrent_file = NULL;
	managed_off(&file);
	managed_ack(0xaf21);
	consume_packet(&file);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0 && !speech_call.active_output);
	speech_dev_release(NULL, &file);
}

static void test_live_stage_and_control_cancellation_never_pretend_a_published_update_was_withdrawn(void)
{
	struct file file;
	struct pecm30_speech_stage_request stage;
	u8 packet[150], scalar[16];
	bool progress;
	unsigned int published;

	for (unsigned int scenario = 0; scenario < 3; scenario++) {
		managed_active(&file);
		stage = stage_request(managed_route_parameters[0]);
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) == 0);
		if (scenario) {
			staged_packet(packet, 0x2f2b, managed_route_parameters[0], &stage);
			assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
			if (scenario == 2)
				assert(speech_tx_drain(&progress) == 0 && progress);
		}
		published = publications;
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0 && publications == published);
		assert(speech_call.stop_requested && speech_shm_voice_started && speech_call.active_output == 1);
		if (scenario == 2) {
			assert(speech_call.phase == PECM30_SPEECH_CALL_CONTROL_WAIT && speech_call.parameters_staged);
			mailbox(packet, 0x2f21, false, 0);
			assert(speech_dev_write(&file, (char *)packet, 16, NULL) == -EBUSY);
			managed_ack(0xaf2b);
			consume_packet(&file);
			assert(speech_call.active_output == 2);
		} else
			assert(!speech_tx_records);
		assert(speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && !speech_call.parameters_staged);
		scalar_packet(scalar, 0x2f00, 1);
		assert(speech_dev_write(&file, (char *)scalar, sizeof(scalar), NULL) == -ECANCELED);
		managed_off(&file);
		managed_ack(0xaf21);
		consume_packet(&file);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
		speech_dev_release(NULL, &file);
	}
}

static void test_live_controls_wrong_early_async_and_expired_ack_cannot_publish_success(void)
{
	struct file file;
	struct pecm30_speech_stage_request stage;
	u8 packet[150];
	bool progress;
	u32 phase, output;
	unsigned int writes;

	for (unsigned int scenario = 0; scenario < 5; scenario++) {
		managed_active(&file);
		if (scenario == 0) {
			scalar_packet(packet, 0x2f00, 1);
			assert(speech_dev_write(&file, (char *)packet, 16, NULL) == 16);
			assert(speech_tx_drain(&progress) == 0 && progress);
		} else {
			stage = stage_request(managed_route_parameters[0]);
			assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) == 0);
			staged_packet(packet, 0x2f2b, managed_route_parameters[0], &stage);
			assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
			if (scenario != 1)
				assert(speech_tx_drain(&progress) == 0 && progress);
		}
		phase = speech_call.phase;
		output = speech_call.active_output;
		writes = io_writes;
		if (scenario == 3)
			jiffies = speech_call.deadline;
		if (scenario == 4)
			resource_generation++;
		managed_ack(scenario == 0 ? 0xaf00 : scenario == 2 ? 0xaf7b : 0xaf2b);
		assert(speech_fault && speech_call.phase == phase && speech_call.active_output == output && io_writes == writes);
		assert(speech_call.last_ack_id == 0xaf20);
		speech_dev_release(NULL, &file);
	}
}

static void test_live_staging_scope_bad_input_partial_copy_and_lost_receipt_stay_faulted(void)
{
	struct file file;
	struct pecm30_speech_stage_request stage;
	unsigned int writes;

	managed_active(&file);
	for (unsigned int scenario = 0; scenario < 7; scenario++) {
		stage = stage_request(managed_route_parameters[0]);
		writes = io_writes;
		switch (scenario) {
		case 0: stage.call_id++; break;
		case 1: stage.transaction_id++; break;
		case 2: stage.epoch++; break;
		case 3: stage.generation++; break;
		case 4: stage.write_index++; break;
		case 5: stage.length--; break;
		case 6: stage.reserved = 1; break;
		}
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) < 0);
		assert(io_writes == writes && !speech_fault && !speech_call.parameters_staged && speech_call.active_output == 1);
	}
	speech_dev_release(NULL, &file);
	for (unsigned int scenario = 0; scenario < 3; scenario++) {
		managed_active(&file);
		stage = stage_request(managed_route_parameters[0]);
		inject_shm_epoch = scenario == 0;
		copy_fault = scenario == 1;
		copy_epoch_change = scenario == 2;
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) < 0);
		assert(speech_fault && speech_call.phase == PECM30_SPEECH_CALL_ACTIVE && speech_call.active_output == 1);
		assert(speech_shm_voice_started && !speech_tx_records);
		writes = io_writes;
		inject_shm_epoch = copy_fault = copy_epoch_change = false;
		stage = stage_request(managed_route_parameters[0]);
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_USIP_STAGE, (unsigned long)&stage) == speech_fault);
		assert(io_writes == writes);
		speech_dev_release(NULL, &file);
	}
}

static struct file release_ready_client(void)
{
	struct file file = managed_client(true);

	managed_on(&file);
	managed_ack(0xaf20);
	consume_packet(&file);
	managed_off(&file);
	managed_ack(0xaf21);
	consume_packet(&file);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
	put_unaligned_le32(readl(memory + 24), memory + 20);
	return file;
}

static void test_release_read_event(void)
{
	unsigned int event = release_read_event;
	u8 packet[16];

	release_read_event = 0;
	assert(speech_shm_busy);
	if (event == 1)
		speech_fail(-ESTALE);
	else if (event == 2) {
		mailbox(packet, 0xafa1, true, 0x8000 | ((speech_rx_sequence + 1) & 0x7fff));
		speech_receive_packet(packet, sizeof(packet));
	} else if (event == 3)
		svc_pm_preparing = true;
	else if (event == 4)
		put_unaligned_le32((readl(memory + 24) + 8) % (128 * 1024), memory + 24);
	else
		assert(false);
}

static struct file *release_waiter;

static void scripted_terminal_release(void)
{
	assert(release_waiter && speech_read_lock.locked && !at_tx_lock.locked);
	assert(call_ioctl(release_waiter, PECM30_SPEECH_CALL_RELEASE) == 0);
}

static void test_terminal_release_wakes_a_blocked_reader_without_waiting_on_its_read_mutex(void)
{
	struct file file = release_ready_client();
	u8 packet[16];

	file.f_flags = 0;
	wait_action = 2;
	release_waiter = &file;
	assert(speech_dev_read(&file, (char *)packet, sizeof(packet), NULL) == -ESHUTDOWN);
	assert(!speech_read_lock.locked && !at_tx_lock.locked && speech_released && !speech_fault);
	release_waiter = NULL;
	speech_dev_release(NULL, &file);
	assert(!speech_fault);
}

static void test_clean_release_is_explicit_terminal_and_never_clears_memory_or_sends(void)
{
	struct file file = release_ready_client(), other = {0};
	struct pecm30_speech_call_request request = call_request();
	u8 saved_audio[53248], saved_usip[196608], packet[16];
	unsigned int epoch = speech_epoch, writes = io_writes, published = publications;
	unsigned long cancelled = speech_tx_cancelled;

	request.call_id = speech_call.call_id;
	request.transaction_id = speech_call.transaction_id;
	memcpy(saved_audio, audio_memory, sizeof(saved_audio));
	memcpy(saved_usip, usip_memory, sizeof(saved_usip));
	assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_RELEASE, (unsigned long)&request) == 0);
	assert(request.flags == (PECM30_SPEECH_CALL_MANAGED | PECM30_SPEECH_CALL_RELEASED));
	assert(request.phase == PECM30_SPEECH_CALL_IDLE && request.last_ack_id == 0xaf21);
	assert(request.call_id == 1 && request.transaction_id == 2 && request.timeout_ms == 300);
	assert(speech_released && speech_attempted && speech_client && !speech_fault && speech_epoch == epoch);
	assert(memcmp(saved_audio, audio_memory, sizeof(saved_audio)) == 0);
	assert(memcmp(saved_usip, usip_memory, sizeof(saved_usip)) == 0);
	assert(io_writes == writes && publications == published && speech_tx_cancelled == cancelled);
	assert(speech_dev_open(NULL, &other) == -ESHUTDOWN && !other.private_data);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -ESHUTDOWN);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_INFO) == -ESHUTDOWN);
	assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == -ESHUTDOWN);
	assert(speech_dev_read(&file, (char *)packet, sizeof(packet), NULL) == -ESHUTDOWN);
	mailbox(packet, 0x2fa0, false, 0);
	assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == -ESHUTDOWN);
	assert(speech_dev_poll(&file, NULL) == (EPOLLERR | EPOLLHUP));
	assert(speech_dev_release(NULL, &file) == 0 && !speech_fault && !speech_client);
	assert(speech_released && speech_attempted && speech_epoch == epoch && speech_tx_cancelled == cancelled);
	assert(speech_dev_open(NULL, &other) == -ESHUTDOWN);
}

static void test_cancelled_start_requires_reset_before_terminal_release_without_inventing_off_ack(void)
{
	for (unsigned int queued = 0; queued < 2; queued++) {
		struct file file = managed_client(true);
		u8 packet[150];

		if (queued) {
			managed_on_packet(packet);
			assert(speech_dev_write(&file, (char *)packet, sizeof(packet), NULL) == sizeof(packet));
		}
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -EBUSY);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_CANCEL) == 0);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -EBUSY);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RESET) == 0);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == 0);
		assert(speech_released && speech_call.on_cancelled && !speech_call.last_ack_id);
		assert(speech_call.call_id == queued && speech_call.transaction_id == queued);
		speech_dev_release(NULL, &file);
		assert(!speech_fault);
	}
}

static void test_release_refuses_every_nonidle_phase_and_software_owner_obligation(void)
{
	for (unsigned int phase = 1; phase <= PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED; phase++) {
		struct file file = release_ready_client();
		unsigned int writes = io_writes;

		speech_call.phase = phase;
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -EBUSY);
		assert(!speech_released && !speech_fault && io_writes == writes);
		speech_dev_release(NULL, &file);
		assert(speech_fault == -EOWNERDEAD);
	}
	for (unsigned int scenario = 0; scenario < 17; scenario++) {
		struct file file = release_ready_client();
		u8 packet[16] = {0};
		unsigned int writes = io_writes;

		switch (scenario) {
		case 0: speech_shm_busy = true; break;
		case 1: speech_call.pending_id = 0x2f21; break;
		case 2: speech_call.parameters_valid = true; break;
		case 3: speech_call.parameters_staged = true; break;
		case 4: speech_call.active_output = 2; break;
		case 5: speech_shm_params_copied = true; break;
		case 6: speech_shm_voice_started = true; break;
		case 7: speech_usip_cursor = 49152; break;
		case 8: speech_tx_records = 1; break;
		case 9: spin_locked = true; kfifo_in(&speech_tx_fifo, packet, sizeof(packet)); spin_locked = false; break;
		case 10: spin_locked = true; kfifo_in(&speech_rx_fifo, packet, sizeof(packet)); spin_locked = false; break;
		case 11: speech_shm_ready = false; break;
		case 12: speech_usip_ready = false; break;
		case 13: speech_call.alive_acked = false; break;
		case 14: speech_call.legacy_tainted = true; break;
		case 15: svc_pm_preparing = true; break;
		case 16: speech_call.managed = false; break;
		}
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) < 0);
		assert(!speech_released && !speech_fault && io_writes == writes);
		speech_shm_busy = false;
		speech_dev_release(NULL, &file);
		assert(speech_fault == -EOWNERDEAD);
	}
}

static void test_release_request_permissions_and_binding_fail_without_side_effects(void)
{
	for (unsigned int scenario = 0; scenario < 18; scenario++) {
		struct file file = release_ready_client();
		struct pecm30_speech_call_request request = call_request();
		unsigned int writes = io_writes;

		request.call_id = speech_call.call_id;
		request.transaction_id = speech_call.transaction_id;
		switch (scenario) {
		case 0: request.version++; break;
		case 1: request.flags = PECM30_SPEECH_CALL_RELEASED; break;
		case 2: request.phase = 1; break;
		case 3: request.pending_id = 1; break;
		case 4: request.last_ack_id = 1; break;
		case 5: request.timeout_ms = 300; break;
		case 6: request.last_ack_param16 = 1; break;
		case 7: request.last_ack_param32 = 1; break;
		case 8: request.reserved[0] = 1; break;
		case 9: request.reserved[1] = 1; break;
		case 10: request.epoch++; break;
		case 11: request.generation++; break;
		case 12: request.call_id++; break;
		case 13: request.transaction_id++; break;
		case 14: capable_raw = false; break;
		case 15: hardware_hs1 = true; put_unaligned_le32(CCIF_HS1, registers + CCIF_RCHNUM); break;
		case 16: put_unaligned_le32(BIT(16), registers + CCIF_RCHNUM); break;
		case 17: resource_generation++; break;
		}
		assert(speech_shm_ioctl(&file, PECM30_SPEECH_CALL_RELEASE, (unsigned long)&request) < 0);
		assert(!speech_released && !speech_fault && io_writes == writes);
		capable_raw = true;
		speech_dev_release(NULL, &file);
	}
}

static void test_release_requires_consumed_hardware_rings_and_unchanged_zero_shared_indices(void)
{
	for (unsigned int scenario = 0; scenario < 21; scenario++) {
		struct file file = release_ready_client();
		unsigned int writes = io_writes, published = publications;

		switch (scenario) {
		case 0: put_unaligned_le32(8, memory + 12); break;
		case 1: put_unaligned_le32((readl(memory + 24) + 8) % (128 * 1024), memory + 24); break;
		case 2: put_unaligned_le32(1, memory + 8); break;
		case 3: put_unaligned_le32(1, memory + 20); break;
		case 4: put_unaligned_le32(80 * 1024, memory + 12); break;
		case 5: put_unaligned_le32(128 * 1024, memory + 24); break;
		case 6: put_unaligned_le32(0, memory + 16); break;
		case 7: put_unaligned_le32(0, memory + 28); break;
		case 8: put_unaligned_le32(3, audio_memory + 32); break;
		case 9: put_unaligned_le32(2, audio_memory + 36); break;
		case 10: audio_memory[0] = 0; break;
		case 11: usip_memory[3072] = 0; break;
		case 12: put_unaligned_le32(8, audio_memory + 48); break;
		case 13: put_unaligned_le32(8, audio_memory + 52); break;
		case 14: put_unaligned_le32(8, audio_memory + 64); break;
		case 15: put_unaligned_le32(8, audio_memory + 68); break;
		case 16: put_unaligned_le32(8, audio_memory + 80); break;
		case 17: put_unaligned_le32(8, audio_memory + 84); break;
		case 18: at_smem = NULL; break;
		case 19: svc_irq_active = false; break;
		case 20: md_exceptions++; break;
		}
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) < 0);
		assert(!speech_released && io_writes == writes && publications == published);
		speech_dev_release(NULL, &file);
	}
}

static void test_release_revalidates_after_actual_shared_reads_before_committing(void)
{
	for (unsigned int event = 1; event <= 4; event++) {
		struct file file = release_ready_client();
		unsigned int writes = io_writes;

		release_read_event = event;
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) < 0);
		assert(!release_read_event && !speech_released && !speech_shm_busy && io_writes == writes);
		if (event == 2)
			assert(!kfifo_is_empty(&speech_rx_fifo));
		speech_dev_release(NULL, &file);
	}
}

static void test_clean_busy_rejection_keeps_the_owner_and_can_be_retried_after_actual_drain(void)
{
	for (unsigned int pending = 0; pending < 3; pending++) {
		struct file file = release_ready_client();
		unsigned int writes = io_writes, published = publications;
		u8 packet[16];

		if (!pending)
			put_unaligned_le32((readl(memory + 24) + 8) % (128 * 1024), memory + 24);
		else if (pending == 1)
			put_unaligned_le32(2, audio_memory + 36);
		else {
			mailbox(packet, 0xafa1, true, 0x8000 | ((speech_rx_sequence + 1) & 0x7fff));
			speech_receive_packet(packet, sizeof(packet));
		}
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == -EBUSY);
		assert(!speech_released && speech_client && !speech_fault && !speech_shm_busy);
		assert(io_writes == writes && publications == published);
		if (!pending)
			put_unaligned_le32(readl(memory + 24), memory + 20);
		else if (pending == 1)
			put_unaligned_le32(0, audio_memory + 36);
		else
			consume_packet(&file);
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == 0);
		assert(speech_released && !speech_fault && io_writes == writes && publications == published);
		speech_dev_release(NULL, &file);
		assert(!speech_fault);
	}
}

static void test_release_lost_receipt_or_epoch_never_reopens_or_forges_success(void)
{
	for (unsigned int lost = 0; lost < 2; lost++) {
		struct file file = release_ready_client(), other = {0};

		copy_fault = !lost;
		copy_epoch_change = lost;
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == (lost ? -ESTALE : -EFAULT));
		assert(speech_released && speech_fault == (lost ? -ESTALE : -EOWNERDEAD));
		copy_fault = copy_epoch_change = false;
		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == speech_fault);
		assert(speech_dev_release(NULL, &file) == 0);
		assert(speech_dev_open(NULL, &other) == speech_fault);
	}
}

static void test_late_speech_after_terminal_release_faults_instead_of_discarding_or_reusing(void)
{
	for (unsigned int closed = 0; closed < 2; closed++) {
		struct file file = release_ready_client();
		unsigned long rejected = speech_rx_rejected;

		assert(call_ioctl(&file, PECM30_SPEECH_CALL_RELEASE) == 0);
		if (closed)
			speech_dev_release(NULL, &file);
		managed_ack(0xaf21);
		assert(speech_fault == -ESHUTDOWN && speech_rx_rejected == rejected + 1);
		assert(kfifo_is_empty(&speech_rx_fifo));
		if (!closed)
			speech_dev_release(NULL, &file);
	}
}

int main(int argc, char **argv)
{
	FILE *capture;

	assert(argc == 6);
	capture = fopen(argv[1], "rb");
	assert(capture && fread(boot_packet, 1, sizeof(boot_packet), capture) == sizeof(boot_packet));
	fclose(capture);
	for (unsigned int index = 0; index < 3; index++) {
		capture = fopen(argv[3 + index], "rb");
		assert(capture && fread(managed_route_parameters[index], 1, 49152, capture) == 49152);
		assert(fgetc(capture) == EOF);
		fclose(capture);
	}
	capture = fopen(argv[2], "rb");
	assert(capture && fread(managed_parameters, 1, sizeof(managed_parameters), capture) == sizeof(managed_parameters));
	assert(fgetc(capture) == EOF);
	fclose(capture);
	test_captured_receive_and_record_copy_failures();
	test_transmit_is_async_normalized_sequenced_and_close_is_not_cleanup();
	test_ring_wrap_sequence_wrap_and_mailbox_parameters();
	test_full_ring_has_bounded_retry_and_post_publication_failure_is_never_replayed();
	test_access_exclusivity_pm_cancel_and_generation();
	test_receive_sequence_gap_overflow_and_failing_copy_identity();
	test_control_audio_is_not_system_message_and_bad_footer_is_not_consumed();
	test_blocking_reader_shutdown_and_constructor_failure();
	test_all_wire_lengths_and_invalid_formats();
	test_fifo_capacity_budget_and_maximum_packet();
	test_invalid_ring_metadata_allocation_and_owner_generation();
	test_generation_change_during_publication_does_not_pop_a_cancelled_queue();
	test_explicit_shm_initialization_parameter_upload_and_stale_receipt();
	test_shm_profile_epoch_pm_reader_and_hardware_guards();
	test_shm_partial_epoch_loss_and_successful_copy_with_lost_receipt_do_not_retry();
	test_shm_never_reconfigures_after_voice_tx_and_rejects_a_new_alive();
	test_shm_busy_poll_and_write_agree_throughout_format_and_parameter_copy();
	test_usip_uninitialized_short_oversized_and_queued_requests_do_not_write();
	test_usip_partial_copy_lost_receipt_and_changed_scope_never_allow_retry();
	test_usip_mapping_failure_leaves_no_partial_ccci_mapping();
	test_managed_call_ack_reset_and_second_call_keep_owner_and_memory_boundaries();
	test_managed_wrong_early_duplicate_stale_and_late_ack_never_complete_a_transaction();
	test_managed_cancel_waits_for_on_ack_off_ack_and_never_replays_publication_errors();
	test_cancelled_on_requires_reset_without_forging_off_ack();
	test_managed_claim_scope_bad_info_foreign_messages_and_lost_receipts_are_not_bypasses();
	test_managed_publication_and_ack_are_atomic_and_timer_does_not_start_at_enqueue();
	test_managed_pm_busy_still_rearms_real_interrupts_until_off_reset_is_complete();
	test_active_gain_and_mute_controls_distinguish_publication_from_md_ack();
	test_live_route_and_parameter_updates_stage_real_profiles_before_one_serialized_ack();
	test_live_stage_and_control_cancellation_never_pretend_a_published_update_was_withdrawn();
	test_live_controls_wrong_early_async_and_expired_ack_cannot_publish_success();
	test_live_staging_scope_bad_input_partial_copy_and_lost_receipt_stay_faulted();
	test_clean_release_is_explicit_terminal_and_never_clears_memory_or_sends();
	test_cancelled_start_requires_reset_before_terminal_release_without_inventing_off_ack();
	test_release_refuses_every_nonidle_phase_and_software_owner_obligation();
	test_release_request_permissions_and_binding_fail_without_side_effects();
	test_release_requires_consumed_hardware_rings_and_unchanged_zero_shared_indices();
	test_release_revalidates_after_actual_shared_reads_before_committing();
	test_release_lost_receipt_or_epoch_never_reopens_or_forges_success();
	test_late_speech_after_terminal_release_faults_instead_of_discarding_or_reusing();
	test_terminal_release_wakes_a_blocked_reader_without_waiting_on_its_read_mutex();
	test_clean_busy_rejection_keeps_the_owner_and_can_be_retried_after_actual_drain();
	puts("PASS 42 actual speech port/control/retry/SHM/USIP/managed-call/live-controls/terminal-release ioctl groups under ASan/UBSan");
	return 0;
}
