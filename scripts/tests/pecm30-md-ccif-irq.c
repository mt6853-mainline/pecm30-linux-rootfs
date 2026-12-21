#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

typedef uint32_t u32;
typedef uint8_t u8;
typedef uint64_t u64;
typedef int irqreturn_t;
typedef struct { int value; } atomic_t;
struct device_node { int unused; };
struct irq_domain { int unused; };
struct irq_data { unsigned long hwirq; struct irq_data *parent_data; };
struct irq_fwspec { unsigned int param_count, param[3]; void *fwnode; };
struct wakeup_source { bool active; };
struct task_struct { unsigned int __state; };
struct device { bool wakeup; };
struct tty_struct { unsigned long flags; };
struct tty_port { int unused; };

#define __iomem
#define BIT(bit) (1UL << (bit))
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define IRQ_TYPE_LEVEL_HIGH 4
#define IRQF_NO_AUTOEN 1
#define IRQF_TRIGGER_HIGH 2
#define IRQCHIP_STATE_PENDING 0
#define TASK_FROZEN 0x8000U
#define TTY_DO_WRITE_WAKEUP 2
#define smp_mb__after_atomic() ((void)0)
#define DOMAIN_BUS_ANY 0
#define MAX_SCHEDULE_TIMEOUT LONG_MAX
#define READ_ONCE(value) (value)
#define WRITE_ONCE(value, update) ((value) = (update))
#define min(first, second) ((first) < (second) ? (first) : (second))
#define min_t(type, first, second) min((type)(first), (type)(second))
#define max_t(type, first, second) ((type)(first) > (type)(second) ? (type)(first) : (type)(second))
#define time_after_eq(first, second) ((long)((first) - (second)) >= 0)
#define msecs_to_jiffies(milliseconds) ((unsigned long)(milliseconds))
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
#define pr_warn(...) ((void)0)
#define spin_lock_irqsave(lock, flags) do { assert(!locked); locked = true; (flags) = 0; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { (void)(flags); assert(locked); locked = false; after_unlock(); } while (0)
#define wait_event_freezable_timeout(queue, condition, timeout) \
	({ if (!(condition)) scripted_wait(timeout); 0L; })
#define wait_event_freezable(queue, condition) \
	({ assert(expect_fault); stopped = true; 0; })

struct fake_irq {
	bool mapped, requested;
	unsigned int depth, synchronizations, frees;
	unsigned int wake_depth, wake_enables, wake_disables;
	bool pending;
	struct irq_data data, parent;
	void *owner;
};

static unsigned char registers[256], memory[16 * 64];
static void *svc_ccif = registers, *svc_md_ccif;
static void *at_smem = memory;
static bool locked, stopped, expect_fault, ccism_scp_supported, ccism_hs2_seen;
static bool service_irq = true, md_fs_root_valid, md_fs_root_init_valid;
static bool svc_pm_preparing, svc_pm_suspended, svc_pm_noirq, svc_pm_worker_idle;
static int svc_pm_fault;
static unsigned long svc_pm_attempts, svc_pm_refused;
static unsigned long svc_pm_suspends, svc_pm_noirq_count, svc_pm_resumes;
static unsigned int md_src_held;
static bool tx_locked, worker_frozen, freezable, forbid_mmio;
static unsigned int mmio_reads, tx_submissions, wake_fail_irq, wake_disable_fail_irq;
static unsigned int inject_while_arming, chip_fail_irq;
static bool inject_pm_during_stop;
static int at_tx_lock;
static void *at_tty_driver = (void *)1;
static struct tty_port at_tty_port;
static unsigned int tty_wakes, tty_port_wakes;
static bool atomic_context, enqueue_during_send;
static int tx_result, ims_result;
static u8 wire[131072];
static unsigned int wire_length;
struct record_fifo { u8 data[65536]; unsigned int input, output; };
static struct record_fifo at_tty_tx_fifo;
static u8 at_tty_tx_buffer[4096];
static bool at_tty_tx_open;
static unsigned int at_tty_tx_pending, at_tty_tx_records;
static unsigned int at_tty_tx_generation;
static unsigned long at_tty_tx_sent_bytes, at_tty_tx_cancelled_bytes;
static int at_tty_tx_fault;
static struct device pm_device = { .wakeup = true };
static void *md_fs_root, *md_fs_root_init;
static struct task_struct task, *svc_task;
static atomic_t svc_events;
static struct wakeup_source wake_source, *ccif_wakeup;
static bool svc_irq_active;
static unsigned int svc_irq_numbers[2];
static unsigned long svc_irq_events, svc_irq_waits, svc_irq_retries;
static unsigned long svc_irq_empty_events;
static unsigned long svc_loops, svc_rch_events, svc_q0, svc_q1, svc_q4;
static unsigned int svc_stop_reason, md_exceptions, ccif_tx_deferred;
static unsigned long ccif_kick_pending;
static int svc_irq_fault;
static bool fs_rx_stream_active, fs_rx_stream_discard;
static unsigned int fs_finds[4];
static struct fake_irq fake_irqs[512];
static unsigned long jiffies;
static unsigned int failure, failure_spi, pending_delivery, wait_step;
static unsigned int ack_count, ack_bits, packets, doorbells, queries, snapshots;
static unsigned int operations, snapshot_order, ack_order, query_order;
static unsigned int loops_guard, root_puts, unmaps, cases;
static unsigned int batch_packets, inject_on_ack, inject_on_rearm, inject_on_kick;
static int runtime_result, query_result, scenario;
static struct device_node node;
static struct irq_domain domain;
static bool have_node = true, have_domain = true;

static irqreturn_t ccif_service_irq(int number, void *data);
static void after_unlock(void);
static void scripted_wait(long timeout);
static int ccif_pm_disarm(void);
static void run_pm_worker_cycle(void);
static int ccif_pm_suspend(struct device *device);
static void ccif_pm_complete(struct device *device);
static ssize_t at_tty_write(struct tty_struct *tty, const u8 *data, size_t count);

static unsigned int kfifo_len(struct record_fifo *fifo) { return fifo->input - fifo->output; }
static bool kfifo_is_empty(struct record_fifo *fifo) { return !kfifo_len(fifo); }
static unsigned int kfifo_avail(struct record_fifo *fifo)
{
	unsigned int space = sizeof(fifo->data) - kfifo_len(fifo);
	return space > 2 ? space - 2 : 0;
}
static void kfifo_reset(struct record_fifo *fifo) { fifo->input = fifo->output = 0; }
static unsigned int kfifo_peek_len(struct record_fifo *fifo)
{
	assert(locked && !kfifo_is_empty(fifo));
	return fifo->data[fifo->output & 65535] |
	       (unsigned int)fifo->data[(fifo->output + 1) & 65535] << 8;
}
static unsigned int kfifo_in(struct record_fifo *fifo, const u8 *data, unsigned int length)
{
	assert(locked && length <= 4096);
	if (length > kfifo_avail(fifo))
		return 0;
	fifo->data[fifo->input & 65535] = length & 255;
	fifo->data[(fifo->input + 1) & 65535] = length >> 8;
	for (unsigned int index = 0; index < length; index++)
		fifo->data[(fifo->input + 2 + index) & 65535] = data[index];
	fifo->input += length + 2;
	return length;
}
static unsigned int kfifo_out_peek(struct record_fifo *fifo, u8 *data, unsigned int length)
{
	unsigned int copied = min(length, kfifo_peek_len(fifo));
	for (unsigned int index = 0; index < copied; index++)
		data[index] = fifo->data[(fifo->output + 2 + index) & 65535];
	return copied;
}
static void kfifo_skip(struct record_fifo *fifo) { fifo->output += kfifo_peek_len(fifo) + 2; }

static int atomic_read(atomic_t *value) { return value->value; }
static void atomic_inc(atomic_t *value) { value->value++; }
static int atomic_xchg(atomic_t *value, int update)
{
	int previous = value->value;
	value->value = update;
	return previous;
}
static void set_bit(unsigned int bit, unsigned long *value) { *value |= BIT(bit); }
static bool test_and_clear_bit(unsigned int bit, unsigned long *value)
{
	bool previous = *value & BIT(bit);
	*value &= ~BIT(bit);
	return previous;
}
static void wake_up(void *queue) {}
static int svc_event_wq;
static u32 ccif_queue_offset(unsigned int queue) { return queue * 64; }
static u32 raw_read(const void *address)
{
	u32 value;
	memcpy(&value, address, sizeof(value));
	return value;
}
static void raw_write(u32 value, void *address) { memcpy(address, &value, sizeof(value)); }
static u32 readl(const void *address)
{
	assert(!forbid_mmio && !atomic_context);
	mmio_reads++;
	if (inject_on_rearm && locked && address == registers + 0x10) {
		inject_on_rearm = 0;
		raw_write(BIT(5), registers + 0x10);
	}
	return raw_read(address);
}
static void writel(u32 value, void *address)
{
	assert(!atomic_context);
	if (address == registers + 0x14) {
		ack_count++;
		ack_bits |= value;
		ack_order = ++operations;
		raw_write(raw_read(registers + 0x10) & ~value, registers + 0x10);
		if (inject_on_ack) {
			raw_write(raw_read(registers + 0x10) | inject_on_ack, registers + 0x10);
			inject_on_ack = 0;
		}
	} else {
		raw_write(value, address);
	}
	if (address == registers + 0x0c)
		doorbells++;
	if (address == registers + 0x04 && inject_on_kick) {
		set_bit(inject_on_kick, &ccif_kick_pending);
		inject_on_kick = 0;
	}
}
static void disable_irq_nosync(unsigned int number)
{
	assert(locked && fake_irqs[number].requested && !fake_irqs[number].depth);
	fake_irqs[number].depth++;
}
static void enable_irq(unsigned int number)
{
	assert(locked && fake_irqs[number].requested && fake_irqs[number].depth == 1);
	fake_irqs[number].depth--;
}
static void synchronize_irq(unsigned int number)
{
	assert(!locked && fake_irqs[number].requested && fake_irqs[number].depth == 1);
	fake_irqs[number].synchronizations++;
}
static void __pm_stay_awake(struct wakeup_source *source)
{
	assert(source == &wake_source);
	source->active = true;
}
static void __pm_relax(struct wakeup_source *source)
{
	assert(source == &wake_source);
	source->active = false;
}
static struct wakeup_source *wakeup_source_register(void *device, const char *name)
{
	return failure == 1 ? NULL : &wake_source;
}
static void wakeup_source_unregister(struct wakeup_source *source) { assert(!source->active); }
static struct device_node *of_find_compatible_node(void *from, void *type, const char *compatible)
{
	assert(!strcmp(compatible, "mediatek,mt6577-sysirq"));
	return have_node ? &node : NULL;
}
static void *of_fwnode_handle(struct device_node *value) { return value; }
static void of_node_put(struct device_node *value) {}
static struct irq_domain *irq_find_matching_fwspec(struct irq_fwspec *spec, int bus)
{
	assert(spec->param_count == 3 && spec->param[0] == 0 && spec->param[2] == 4);
	return have_domain ? &domain : NULL;
}
static unsigned int irq_find_mapping(struct irq_domain *value, unsigned int spi)
{
	if (failure == 2 && failure_spi == spi) {
		fake_irqs[spi + 100].mapped = true;
		return spi + 100;
	}
	return 0;
}
static unsigned int irq_create_fwspec_mapping(struct irq_fwspec *spec)
{
	unsigned int spi = spec->param[1], number = spi + 100;
	if (failure == 3 && failure_spi == spi)
		return 0;
	assert(!fake_irqs[number].mapped);
	fake_irqs[number].mapped = true;
	fake_irqs[number].data.hwirq = spi;
	fake_irqs[number].parent.hwirq = spi + 32;
	fake_irqs[number].data.parent_data = &fake_irqs[number].parent;
	return number;
}
static struct irq_data *irq_get_irq_data(unsigned int number)
{
	if (failure_spi + 100 == number) {
		if (failure == 4)
			fake_irqs[number].parent.hwirq++;
		if (failure == 6)
			return NULL;
		if (failure == 7)
			fake_irqs[number].data.parent_data = NULL;
		if (failure == 8)
			fake_irqs[number].data.hwirq++;
	}
	return &fake_irqs[number].data;
}
static int request_irq(unsigned int number, irqreturn_t (*handler)(int, void *),
		       unsigned long flags, const char *name, void *owner)
{
	assert(flags == (IRQF_NO_AUTOEN | IRQF_TRIGGER_HIGH));
	assert(handler == ccif_service_irq && !fake_irqs[number].requested);
	if (failure == 5 && failure_spi + 100 == number)
		return -EBUSY;
	fake_irqs[number].requested = true;
	fake_irqs[number].depth = 1;
	fake_irqs[number].owner = owner;
	return 0;
}
static void free_irq(unsigned int number, void *owner)
{
	assert(fake_irqs[number].requested && fake_irqs[number].owner == owner);
	assert(fake_irqs[number].depth == 1 && fake_irqs[number].synchronizations);
	assert(!fake_irqs[number].wake_depth);
	fake_irqs[number].requested = false;
	fake_irqs[number].frees++;
}
static void irq_dispose_mapping(unsigned int number)
{
	assert(fake_irqs[number].mapped && !fake_irqs[number].requested);
	fake_irqs[number].mapped = false;
}
static void queue_packet(unsigned int queue, unsigned int count)
{
	raw_write(1024, memory + queue * 64 + 16);
	raw_write(count * 32, memory + queue * 64 + 12);
}
static void drain_queue(unsigned int queue)
{
	u32 before = raw_read(memory + queue * 64 + 8);
	u32 end = raw_read(memory + queue * 64 + 12);
	u32 available = end >= before ? end - before : 1024 - before + end;
	u32 consumed = min(available, batch_packets * 32);
	packets += consumed / 32;
	raw_write((before + consumed) % 1024, memory + queue * 64 + 8);
}
static void handle_control_queue(void *ccif) { drain_queue(0); }
static void handle_rpc_queue(void *ccif) { drain_queue(1); }
static void handle_fs_queue(void *ccif) { drain_queue(4); }
static void handle_at_queue(void) { drain_queue(5); }
static int handle_unowned_ims_queue(void *smem)
{
	if (ims_result)
		return ims_result;
	drain_queue(6);
	return 0;
}
static void ccism_poll(void *ccif) {}
static void dump_md_exception_smem(void) {}
static void dump_mdss_dbg_smem(void) {}
static void fs_close_all(void) {}
static void send_ccif_channel(void *ccif, unsigned int channel) { doorbells |= BIT(channel); }
static bool ccif_sram_is_hs1(void *ccif) { return true; }
static void snapshot_hs1_features(void *ccif) { snapshots++; snapshot_order = ++operations; }
static int prepare_runtime_data(void) { operations++; return runtime_result; }
static int send_runtime_query(void *ccif) { queries++; query_order = ++operations; return query_result; }
static bool kthread_should_stop(void) { assert(++loops_guard < 10000); return stopped; }
static bool kthread_freezable_should_stop(bool *was_frozen)
{
	assert(freezable && !tx_locked && !locked && !worker_frozen);
	return kthread_should_stop();
}
static void set_freezable(void) { freezable = true; }
static bool device_may_wakeup(struct device *device) { return device->wakeup; }
static void mutex_lock(void *lock)
{
	assert(lock == &at_tx_lock && !tx_locked && !locked && !atomic_context);
	tx_locked = true;
}
static void mutex_unlock(void *lock)
{
	assert(lock == &at_tx_lock && tx_locked && !locked);
	tx_locked = false;
}
static void tty_port_tty_wakeup(struct tty_port *port)
{
	assert(port == &at_tty_port && at_tty_driver && !locked && !atomic_context);
	assert(svc_irq_active && !svc_pm_preparing);
	tty_port_wakes++;
}
static int at_send_packet(const u8 *data, u32 length)
{
	assert(tx_locked && !locked && !atomic_context);
	tx_submissions++;
	if (enqueue_during_send) {
		struct tty_struct tty = {};
		static const u8 next[] = "second";
		enqueue_during_send = false;
		atomic_context = true;
		assert(at_tty_write(&tty, next, sizeof(next) - 1) == sizeof(next) - 1);
		atomic_context = false;
	}
	if (tx_result)
		return tx_result;
	assert(wire_length + length <= sizeof(wire));
	memcpy(wire + wire_length, data, length);
	wire_length += length;
	return length;
}
static int enable_irq_wake(unsigned int number)
{
	assert(tx_locked && !locked && fake_irqs[number].requested);
	assert(!fake_irqs[number].wake_depth);
	if (wake_fail_irq == number)
		return -EIO;
	fake_irqs[number].wake_depth++;
	fake_irqs[number].wake_enables++;
	if (inject_while_arming) {
		unsigned int previous = mmio_reads;
		inject_while_arming = 0;
		assert(ccif_service_irq(294, fake_irqs[294].owner) == IRQ_HANDLED);
		assert(mmio_reads == previous);
	}
	return 0;
}
static int disable_irq_wake(unsigned int number)
{
	assert(!locked && fake_irqs[number].requested && fake_irqs[number].wake_depth == 1);
	if (wake_disable_fail_irq == number) {
		wake_disable_fail_irq = 0;
		return -EIO;
	}
	fake_irqs[number].wake_depth--;
	fake_irqs[number].wake_disables++;
	return 0;
}
static int irq_get_irqchip_state(unsigned int number, unsigned int which, bool *pending)
{
	assert(which == IRQCHIP_STATE_PENDING && fake_irqs[number].requested && !locked);
	if (chip_fail_irq == number)
		return -EOPNOTSUPP;
	*pending = fake_irqs[number].pending;
	return 0;
}
static void kthread_stop(struct task_struct *value)
{
	assert(value == &task && !svc_irq_active && !tx_locked);
	for (unsigned int number = 294; number <= 295; number++)
		assert(fake_irqs[number].depth == 1 && fake_irqs[number].synchronizations);
	if (inject_pm_during_stop) {
		inject_pm_during_stop = false;
		assert(ccif_pm_suspend(&pm_device) == -EBUSY);
		ccif_pm_complete(&pm_device);
	}
	stopped = true;
}
static void at_dev_exit(void)
{
	assert(!svc_irq_active && (!svc_task || stopped));
	at_smem = NULL;
	at_tty_driver = NULL;
}
static void iounmap(void *address)
{
	assert(!svc_irq_active && !svc_task);
	assert(!fake_irqs[294].requested && !fake_irqs[295].requested);
	unmaps++;
}
static void path_put(void *path) { root_puts++; }

#include "actual-irq.inc"

static void after_unlock(void)
{
	if (pending_delivery) {
		unsigned int number = pending_delivery;
		pending_delivery = 0;
		assert(ccif_service_irq(number, fake_irqs[number].owner) == IRQ_HANDLED);
	}
}
static void raise_irq(u32 channels)
{
	unsigned int number = channels & 0xffffU ? 294 : 295;
	raw_write(raw_read(registers + CCIF_RCHNUM) | channels, registers + CCIF_RCHNUM);
	assert(!fake_irqs[number].depth);
	assert(ccif_service_irq(number, fake_irqs[number].owner) == IRQ_HANDLED);
}
static void scripted_wait(long timeout)
{
	wait_step++;
	assert(timeout > 0 && wait_step < 4000);
	if (scenario == 1) {
		if (wait_step == 1) {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && !wake_source.active);
			raise_irq(BIT(5));
		} else if (wait_step == 2) {
			assert(timeout == 2 && wake_source.active && ack_count == 1);
			jiffies += timeout;
			queue_packet(5, 1);
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && !wake_source.active);
			stopped = true;
		}
	} else if (scenario == 2) {
		if (wait_step == 1) {
			assert(timeout == 2 && ccif_kick_pending == BIT(4));
			jiffies += timeout;
			raw_write(0, registers + CCIF_BUSY);
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && !ccif_kick_pending);
			stopped = true;
		}
	} else if (scenario == 3) {
		if (jiffies < 1000) {
			assert(timeout == 2 && ack_count);
			jiffies += timeout;
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && !wake_source.active);
			stopped = true;
		}
	} else if (scenario == 4) {
		if (wait_step == 1) {
			assert(timeout == 2000);
			jiffies += timeout;
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && (doorbells & BIT(17)));
			stopped = true;
		}
	} else if (scenario == 5) {
		assert(timeout == 2);
		jiffies += timeout;
	} else if (scenario == 6) {
		if (wait_step == 1) {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && svc_pm_worker_idle && freezable);
			run_pm_worker_cycle();
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && packets == 1 && !svc_pm_preparing);
			stopped = true;
		}
	} else if (scenario == 7) {
		assert(timeout == 2 && at_tty_tx_pending == 3);
		jiffies += timeout;
	} else if (scenario == 8) {
		if (wait_step == 1) {
			assert(timeout == 2 && at_tty_tx_records == 1);
			jiffies += timeout;
		} else {
			assert(timeout == MAX_SCHEDULE_TIMEOUT && !at_tty_tx_pending);
			stopped = true;
		}
	} else {
		assert(timeout == MAX_SCHEDULE_TIMEOUT);
		stopped = true;
	}
}
static void reset(void)
{
	ccif_irqs_release();
	memset(fake_irqs, 0, sizeof(fake_irqs));
	memset(registers, 0, sizeof(registers));
	memset(memory, 0, sizeof(memory));
	memset(&svc_events, 0, sizeof(svc_events));
	for (unsigned int index = 0; index < 2; index++)
		ccif_irqs[index].masked = true;
	svc_ccif = registers;
	at_smem = memory;
	svc_md_ccif = NULL;
	svc_task = NULL;
	md_fs_root_valid = md_fs_root_init_valid = false;
	stopped = expect_fault = ccism_scp_supported = false;
	service_irq = pm_device.wakeup = true;
	tx_locked = worker_frozen = freezable = forbid_mmio = false;
	task.__state = 0;
	svc_pm_preparing = svc_pm_suspended = svc_pm_noirq = svc_pm_worker_idle = false;
	svc_pm_fault = 0;
	svc_pm_attempts = svc_pm_refused = svc_pm_suspends = svc_pm_noirq_count = svc_pm_resumes = 0;
	md_src_held = mmio_reads = tx_submissions = wake_fail_irq = wake_disable_fail_irq = 0;
	inject_while_arming = chip_fail_irq = 0;
	inject_pm_during_stop = false;
	at_tty_driver = (void *)1;
	tty_wakes = tty_port_wakes = 0;
	atomic_context = enqueue_during_send = false;
	tx_result = at_tty_tx_fault = ims_result = 0;
	at_tty_tx_open = true;
	at_tty_tx_pending = at_tty_tx_records = wire_length = 0;
	at_tty_tx_generation = 0;
	at_tty_tx_sent_bytes = at_tty_tx_cancelled_bytes = 0;
	kfifo_reset(&at_tty_tx_fifo);
	ccism_hs2_seen = have_node = have_domain = true;
	ack_count = ack_bits = packets = doorbells = queries = snapshots = 0;
	operations = snapshot_order = ack_order = query_order = loops_guard = 0;
	wait_step = failure = failure_spi = pending_delivery = 0;
	svc_irq_events = svc_irq_waits = svc_irq_retries = svc_loops = svc_rch_events = 0;
	svc_irq_empty_events = 0;
	svc_q0 = svc_q1 = svc_q4 = svc_stop_reason = md_exceptions = 0;
	svc_irq_fault = runtime_result = query_result = scenario = 0;
	ccif_kick_pending = ccif_tx_deferred = jiffies = 0;
	batch_packets = 16;
	inject_on_ack = inject_on_rearm = inject_on_kick = 0;
	root_puts = unmaps = 0;
}
static void start(void)
{
	assert(!ccif_irqs_request());
	svc_irq_active = true;
}
static void test_request_failures(void)
{
	reset(); have_node = false; assert(ccif_irqs_request() == -ENODEV); cases++;
	reset(); have_domain = false; assert(ccif_irqs_request() == -ENODEV); cases++;
	for (unsigned int mode = 1; mode <= 8; mode++) {
		for (unsigned int spi = 194; spi <= 195; spi++) {
			reset(); failure = mode; failure_spi = spi;
			assert(ccif_irqs_request() < 0);
			assert(!ccif_wakeup && !svc_irq_numbers[0] && !svc_irq_numbers[1]);
			for (unsigned int number = 294; number <= 295; number++) {
				assert(fake_irqs[number].mapped == (mode == 2 && number == spi + 100));
				if (mode == 2 && number == spi + 100)
					assert(!fake_irqs[number].frees);
			}
			cases++;
		}
	}
}
static void test_mask_rearm_stop(void)
{
	reset(); start(); ccif_irqs_rearm(true);
	assert(!fake_irqs[294].depth && !fake_irqs[295].depth);
	raise_irq(BIT(5));
	assert(fake_irqs[294].depth == 1 && !ack_count && wake_source.active);
	assert(ccif_service_irq(295, &ccif_irqs[1]) == IRQ_NONE);
	assert(ccif_service_irq(294, &ccif_irqs[0]) == IRQ_HANDLED);
	assert(fake_irqs[294].depth == 1);
	atomic_xchg(&svc_events, 0);
	ccif_irqs_rearm(false);
	assert(atomic_read(&svc_events) && fake_irqs[294].depth == 1);
	writel(BIT(5), registers + CCIF_ACK);
	atomic_xchg(&svc_events, 0);
	ccif_irqs_rearm(true);
	assert(!fake_irqs[294].depth && !wake_source.active);
	raise_irq(BIT(18));
	assert(!fake_irqs[294].depth && fake_irqs[295].depth == 1);
	ccif_irqs_quiesce();
	ccif_irqs_rearm(true);
	assert(fake_irqs[294].depth == 1 && fake_irqs[295].depth == 1);
	assert(ccif_service_irq(294, &ccif_irqs[0]) == IRQ_NONE);
	ccif_irqs_release(); ccif_irqs_release(); cases++;
}
static void test_rearm_races(void)
{
	reset(); start(); inject_on_rearm = 1;
	ccif_irqs_rearm(true);
	assert(atomic_read(&svc_events) == 1 && fake_irqs[294].depth == 1);
	assert(wake_source.active);
	writel(BIT(5), registers + CCIF_ACK);
	atomic_xchg(&svc_events, 0);
	ccif_irqs_rearm(true);
	raw_write(BIT(5), registers + CCIF_RCHNUM);
	pending_delivery = 294;
	ccif_irqs_rearm(true);
	assert(fake_irqs[294].depth == 1 && atomic_read(&svc_events) >= 1);
	cases++;
}
static void test_ack_and_ring_drain(void)
{
	struct ccif_retry retry = {};
	bool late = false;
	reset(); start();
	assert(ccif_irq_ready_channels(memory, BIT(5) | BIT(18) | CCIF_HS1) == (BIT(18) | CCIF_HS1));
	queue_packet(5, 17);
	assert(ccif_irq_ready_channels(memory, BIT(5)) == BIT(5));
	assert(ccif_irq_drain(memory, 5, &retry, &late) == 2 && packets == 16);
	assert(ccif_irq_drain(memory, 5, &retry, &late) == MAX_SCHEDULE_TIMEOUT && packets == 17);
	queue_packet(1, 20);
	assert(ccif_irq_drain(memory, 1, &retry, &late) == 2);
	assert(ccif_irq_drain(memory, 1, &retry, &late) == MAX_SCHEDULE_TIMEOUT);
	assert(svc_q1 == 2 && packets == 37);
	raw_write(992, memory + 5 * 64 + 8); raw_write(32, memory + 5 * 64 + 12);
	assert(svc_ring_used(memory, 5) == 64);
	assert(ccif_irq_drain(memory, 5, &retry, &late) == MAX_SCHEDULE_TIMEOUT && packets == 39);
	raw_write(0, memory + 16); assert(!svc_ring_used(memory, 0));
	raw_write(1024, memory + 16); raw_write(1024, memory + 8); assert(!svc_ring_used(memory, 0));
	cases++;
}

static void test_ims_worker_dispatch(void)
{
	struct ccif_retry retry = {};
	bool late = false;

	reset(); start();
	assert(!ccif_irq_ready_channels(memory, BIT(6)));
	queue_packet(6, 17);
	assert(ccif_irq_ready_channels(memory, BIT(6)) == BIT(6));
	assert(ccif_irq_drain(memory, 6, &retry, &late) == 2 && packets == 16);
	assert(ccif_irq_drain(memory, 6, &retry, &late) == MAX_SCHEDULE_TIMEOUT && packets == 17);
	cases++;
	reset(); start(); queue_packet(6, 2);
	assert(!md_service_irq_thread(NULL));
	assert(packets == 2 && !svc_irq_fault && svc_pm_worker_idle);
	cases++;
	reset(); start(); queue_packet(6, 1); ims_result = -EPROTO; expect_fault = true;
	assert(md_service_irq_thread(NULL) == -EPROTO);
	assert(svc_irq_fault == -EPROTO && !svc_irq_active && !packets);
	cases++;
}
static void test_retry_and_tx_race(void)
{
	struct ccif_retry retry = {}, other = {};
	struct ccif_retry tx_retry = { .budget_ms = CCIF_TX_RETRY_MS };
	reset();
	assert(ccif_retry_timeout(&retry, false, false) == MAX_SCHEDULE_TIMEOUT);
	assert(ccif_retry_timeout(&retry, true, false) == 2);
	jiffies = 999; assert(ccif_retry_timeout(&retry, true, false) == 1);
	assert(ccif_retry_timeout(&other, true, true) == 2);
	jiffies = 1000; assert(ccif_retry_timeout(&retry, true, false) == -ETIMEDOUT);
	assert(ccif_retry_timeout(&retry, true, true) == 2);
	jiffies = ULONG_MAX - 2; retry.waiting = false;
	assert(ccif_retry_timeout(&retry, true, false) == 2);
	jiffies += 1000; assert(ccif_retry_timeout(&retry, true, false) == -ETIMEDOUT);
	jiffies = 0;
	assert(ccif_retry_timeout(&tx_retry, true, false) == 2);
	jiffies = 1200; assert(ccif_retry_timeout(&tx_retry, true, false) == 2);
	jiffies = CCIF_TX_RETRY_MS; assert(ccif_retry_timeout(&tx_retry, true, false) == -ETIMEDOUT);
	ccif_defer_channel(4); inject_on_kick = 4;
	ccif_deferred_kick(registers);
	assert(ccif_kick_pending == BIT(4) && ccif_tx_deferred == 1);
	cases++;
}
static void test_worker_scenarios(void)
{
	reset(); start();
	assert(!md_service_irq_thread(NULL));
	assert(svc_loops == 1 && !svc_irq_retries && wait_step == 1 && !svc_irq_events); cases++;
	reset(); start(); scenario = 1;
	assert(!md_service_irq_thread(NULL));
	assert(packets == 1 && ack_count == 1 && svc_loops == 3 && svc_irq_retries == 1); cases++;
	reset(); start(); scenario = 2;
	ccif_defer_channel(4); raw_write(BIT(4), registers + CCIF_BUSY);
	assert(!md_service_irq_thread(NULL));
	assert(ccif_tx_deferred == 1 && doorbells == 1 && svc_loops == 2); cases++;
	reset(); start(); scenario = 3;
	raw_write(BIT(5), registers + CCIF_RCHNUM);
	assert(!md_service_irq_thread(NULL));
	assert(!svc_irq_fault && ack_count == 1 && svc_irq_empty_events == 1 && !doorbells); cases++;
	reset(); start(); scenario = 5; expect_fault = true; batch_packets = 0;
	queue_packet(5, 1); raw_write(BIT(5), registers + CCIF_RCHNUM);
	assert(md_service_irq_thread(NULL) == -ETIMEDOUT);
	assert(svc_irq_fault == -ETIMEDOUT && !svc_irq_active && ack_count == 1 && !doorbells); cases++;
	reset(); start(); scenario = 4;
	raw_write(BIT(17) | BIT(18), registers + CCIF_RCHNUM);
	assert(!md_service_irq_thread(NULL));
	assert((doorbells & BIT(17)) && ack_count == 1); cases++;
	reset(); start(); expect_fault = true; runtime_result = -EOPNOTSUPP;
	raw_write(CCIF_HS1, registers + CCIF_RCHNUM);
	assert(md_service_irq_thread(NULL) == -EOPNOTSUPP);
	assert(snapshots == 1 && snapshot_order < ack_order && !queries); cases++;
	reset(); start();
	raw_write(CCIF_HS1, registers + CCIF_RCHNUM);
	assert(!md_service_irq_thread(NULL));
	assert(snapshots == 1 && queries == 1 && snapshot_order < ack_order && ack_order < query_order);
	assert(ack_count == 1); cases++;
	reset(); start(); expect_fault = true; ccism_scp_supported = true;
	assert(md_service_irq_thread(NULL) == -EOPNOTSUPP);
	assert(!ack_count && !queries && !svc_irq_active); cases++;
	reset(); start(); scenario = 3;
	queue_packet(5, 1); raw_write(BIT(5), registers + CCIF_RCHNUM); inject_on_ack = BIT(5);
	assert(!md_service_irq_thread(NULL));
	assert(packets == 1 && ack_count == 2 && svc_irq_empty_events == 1 && !svc_irq_fault); cases++;
}
static void test_runtime_errors_and_teardown(void)
{
	reset(); runtime_result = -ENOMEM;
	assert(resend_runtime_query(registers) == -ENOMEM && !queries);
	runtime_result = 0; query_result = -EBUSY;
	assert(resend_runtime_query(registers) == -EBUSY && queries == 1);
	start(); ccif_irqs_rearm(true); svc_task = &task;
	svc_md_ccif = registers;
	md_fs_root_valid = md_fs_root_init_valid = true;
	md_service_stop();
	assert(!svc_task && !svc_ccif && !svc_md_ccif && !at_smem && !ccif_wakeup);
	assert(unmaps == 2 && root_puts == 2);
	assert(fake_irqs[294].frees == 1 && fake_irqs[295].frees == 1);
	md_service_stop(); assert(unmaps == 2 && root_puts == 2); cases++;
}

static void pm_setup(void)
{
	static const unsigned int queues[] = { 0, 1, 4, 5, 6 };

	reset(); start(); svc_task = &task; worker_frozen = true; task.__state = TASK_FROZEN;
	for (unsigned int index = 0; index < ARRAY_SIZE(queues); index++) {
		raw_write(1024, memory + queues[index] * 64 + 16);
		raw_write(1024, memory + queues[index] * 64 + 28);
	}
	ccif_irqs_rearm(true);
	assert(svc_pm_worker_idle && !wake_source.active);
}

static void test_pm_idle_guards(void)
{
	for (unsigned int mode = 0; mode < 16; mode++) {
		pm_setup();
		switch (mode) {
		case 0: svc_pm_worker_idle = false; break;
		case 1: worker_frozen = false; task.__state = 0; break;
		case 2: atomic_inc(&svc_events); break;
		case 3: ccif_kick_pending = BIT(4); break;
		case 4: md_src_held = 1; break;
		case 5: raw_write(BIT(5), registers + CCIF_RCHNUM); break;
		case 6: queue_packet(5, 1); break;
		case 7: raw_write(32, memory + 5 * 64 + 24); break;
		case 8: md_exceptions = 1; break;
		case 9: svc_irq_fault = -EIO; break;
		case 10: queue_packet(2, 1); break;
		case 11: raw_write(0, memory + 16); break;
		case 12: raw_write(1024, memory + 5 * 64 + 20); break;
		case 13: raw_write(UINT32_MAX, memory + 16); break;
		case 14: queue_packet(6, 1); break;
		case 15: raw_write(32, memory + 6 * 64 + 24); break;
		}
		assert(ccif_pm_prepare(&pm_device) < 0);
		assert(!svc_pm_preparing && svc_pm_attempts == 1 && svc_pm_refused == 1);
		assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
		cases++;
	}
	pm_setup(); pm_device.wakeup = false;
	assert(ccif_pm_prepare(&pm_device) == -EOPNOTSUPP && !svc_pm_preparing); cases++;
	pm_setup(); service_irq = false;
	assert(ccif_pm_prepare(&pm_device) == -EOPNOTSUPP);
	assert(ccif_pm_suspend(&pm_device) == -EOPNOTSUPP);
	assert(ccif_pm_suspend_noirq(&pm_device) == -EOPNOTSUPP);
	assert(ccif_pm_hibernate(&pm_device) == -EOPNOTSUPP);
	assert(!ccif_pm_resume(&pm_device)); ccif_pm_complete(&pm_device); cases++;
}

static void test_pm_roundtrip_and_tx(void)
{
	static const u8 command[] = "AT\r";

	pm_setup();
	assert(!ccif_pm_prepare(&pm_device) && svc_pm_preparing);
	assert(at_send(command, 3) == -EHOSTDOWN && !tx_submissions);
	assert(!ccif_pm_suspend(&pm_device) && svc_pm_suspended);
	assert(fake_irqs[294].wake_depth == 1 && fake_irqs[295].wake_depth == 1);
	assert(ccif_pm_suspend(&pm_device) == -EBUSY);
	assert(fake_irqs[294].wake_enables == 1 && fake_irqs[295].wake_enables == 1);
	forbid_mmio = true;
	assert(!ccif_pm_suspend_noirq(&pm_device) && svc_pm_noirq);
	assert(!ccif_pm_resume_noirq(&pm_device) && !svc_pm_noirq);
	assert(!ccif_pm_resume(&pm_device) && !svc_pm_suspended);
	forbid_mmio = false;
	assert(at_send(command, 3) == -EHOSTDOWN && !tx_submissions);
	assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
	ccif_pm_complete(&pm_device);
	assert(!svc_pm_preparing && !svc_pm_suspended && !svc_pm_noirq);
	assert(atomic_read(&svc_events) == 1 && wake_source.active);
	ccif_pm_complete(&pm_device);
	assert(atomic_read(&svc_events) == 1);
	assert(tty_port_wakes == 1);
	worker_frozen = false; task.__state = 0;
	assert(at_send(command, 3) == 3 && tx_submissions == 1);
	assert(svc_pm_suspends == 1 && svc_pm_noirq_count == 1 && svc_pm_resumes == 1);
	cases++;
}

static void test_pm_failures_and_pending(void)
{
	for (unsigned int number = 294; number <= 295; number++) {
		pm_setup(); wake_fail_irq = number;
		assert(!ccif_pm_prepare(&pm_device));
		assert(ccif_pm_suspend(&pm_device) == -EIO);
		assert(!svc_pm_suspended && !fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
		ccif_pm_complete(&pm_device);
		assert(!svc_pm_preparing && !svc_pm_fault); cases++;
	}
	pm_setup(); inject_while_arming = 1;
	assert(!ccif_pm_prepare(&pm_device));
	assert(ccif_pm_suspend(&pm_device) == -EBUSY);
	assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
	assert(svc_pm_preparing && !svc_pm_suspended && fake_irqs[294].depth == 1);
	forbid_mmio = true; ccif_irqs_rearm(true); forbid_mmio = false;
	assert(fake_irqs[294].depth == 1);
	ccif_pm_complete(&pm_device); assert(!svc_pm_preparing && atomic_read(&svc_events)); cases++;
	for (unsigned int mode = 0; mode < 3; mode++) {
		pm_setup();
		assert(!ccif_pm_prepare(&pm_device) && !ccif_pm_suspend(&pm_device));
		if (mode < 2)
			fake_irqs[294 + mode].pending = true;
		else
			chip_fail_irq = 294;
		forbid_mmio = true;
		assert(ccif_pm_suspend_noirq(&pm_device) == (mode < 2 ? -EBUSY : -EOPNOTSUPP));
		assert(!svc_pm_noirq && !svc_pm_noirq_count);
		assert(!ccif_pm_resume_noirq(&pm_device) && !ccif_pm_resume(&pm_device));
		forbid_mmio = false;
		ccif_pm_complete(&pm_device);
		assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth); cases++;
	}
	pm_setup();
	assert(!ccif_pm_prepare(&pm_device) && !ccif_pm_suspend(&pm_device));
	wake_disable_fail_irq = 295;
	assert(ccif_pm_resume(&pm_device) == -EIO && svc_pm_fault == -EIO);
	assert(fake_irqs[295].wake_depth == 1 && ccif_irqs[1].wake_enabled);
	assert(!fake_irqs[294].wake_depth);
	ccif_pm_complete(&pm_device);
	assert(!fake_irqs[295].wake_depth && !svc_pm_fault); cases++;
}

static void run_pm_worker_cycle(void)
{
	unsigned int previous;

	svc_task = &task; worker_frozen = true; task.__state = TASK_FROZEN;
	assert(!ccif_pm_prepare(&pm_device) && !ccif_pm_suspend(&pm_device));
	forbid_mmio = true;
	assert(!ccif_pm_suspend_noirq(&pm_device));
	previous = mmio_reads;
	assert(ccif_service_irq(294, &ccif_irqs[0]) == IRQ_HANDLED);
	assert(mmio_reads == previous && svc_pm_preparing && atomic_read(&svc_events));
	assert(!ccif_pm_resume_noirq(&pm_device) && !ccif_pm_resume(&pm_device));
	forbid_mmio = false;
	queue_packet(5, 1); raw_write(BIT(5), registers + CCIF_RCHNUM);
	ccif_pm_complete(&pm_device);
	assert(fake_irqs[294].depth == 1 && !svc_pm_preparing);
	worker_frozen = false; task.__state = 0;
}

static void test_pm_worker_and_stop(void)
{
	pm_setup(); worker_frozen = false; task.__state = 0; scenario = 6;
	assert(!md_service_irq_thread(NULL));
	assert(packets == 1 && svc_pm_noirq_count == 1 && svc_pm_resumes == 1);
	assert(!svc_irq_fault && !svc_pm_preparing && !fake_irqs[294].depth); cases++;
	pm_setup();
	assert(!ccif_pm_prepare(&pm_device));
	assert(ccif_pm_hibernate(&pm_device) == -EOPNOTSUPP);
	ccif_pm_complete(&pm_device);
	assert(!svc_pm_preparing && !fake_irqs[294].wake_enables); cases++;
	pm_setup();
	assert(!ccif_pm_prepare(&pm_device) && !ccif_pm_suspend(&pm_device));
	md_service_stop();
	assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
	assert(fake_irqs[294].frees == 1 && fake_irqs[295].frees == 1);
	ccif_pm_complete(&pm_device);
	assert(!svc_pm_preparing && !svc_pm_suspended); cases++;
	assert(at_send((const u8 *)"AT\r", 3) == -ENODEV && !tx_submissions); cases++;
	pm_setup();
	assert(!ccif_pm_prepare(&pm_device) && !ccif_pm_suspend(&pm_device));
	inject_pm_during_stop = true;
	md_service_stop();
	assert(!fake_irqs[294].wake_depth && !fake_irqs[295].wake_depth);
	assert(fake_irqs[294].wake_enables == 1 && fake_irqs[295].wake_enables == 1);
	assert(!svc_irq_active && !svc_pm_preparing && !svc_task); cases++;
}

static void test_pm_tty_backpressure(void)
{
	static const u8 command[] = "AT\r";
	struct tty_struct tty = {};
	bool progress;

	pm_setup();
	assert(at_tty_write_room(&tty) == AT_PKT_MAX);
	assert(!ccif_pm_prepare(&pm_device));
	assert(!at_tty_write_room(&tty));
	atomic_context = true;
	assert(at_tty_write(&tty, command, 3) == -ENOSPC && !tx_submissions);
	atomic_context = false;
	assert((tty.flags & BIT(TTY_DO_WRITE_WAKEUP)) && !tty_wakes);
	ccif_pm_complete(&pm_device);
	assert(tty_port_wakes == 1 && at_tty_write_room(&tty) == AT_PKT_MAX);
	atomic_context = true;
	assert(at_tty_write(&tty, command, 3) == 3 && !tx_submissions);
	atomic_context = false;
	worker_frozen = false; task.__state = 0;
	assert(!at_tty_tx_drain(&progress) && progress && tx_submissions == 1);
	assert(wire_length == 3 && !memcmp(wire, command, 3)); cases++;
	pm_setup(); tty.flags = 0;
	assert(!ccif_pm_prepare(&pm_device));
	ccif_pm_complete(&pm_device);
	atomic_context = true;
	assert(at_tty_write(&tty, command, 3) == 3 && !tx_submissions);
	atomic_context = false;
	assert(!svc_pm_preparing && tty_port_wakes == 1 && !tty.flags);
	assert(at_tty_tx_pending == 3 && at_tty_tx_records == 1); cases++;
}

static ssize_t atomic_write(struct tty_struct *tty, const u8 *data, size_t count)
{
	ssize_t result;

	assert(!atomic_context);
	atomic_context = true;
	result = at_tty_write(tty, data, count);
	atomic_context = false;
	return result;
}

static void test_async_tty_records_and_wrap(void)
{
	static u8 frame[4097];
	struct tty_struct tty = {};
	bool progress;

	reset(); start();
	assert(!atomic_write(&tty, frame, 0));
	assert(atomic_write(&tty, frame, sizeof(frame)) == -EMSGSIZE && !tx_submissions);
	for (unsigned int index = 0; index < 15; index++) {
		memset(frame, index, 4096);
		assert(atomic_write(&tty, frame, 4096) == 4096);
	}
	assert(at_tty_tx_pending == 15 * 4096 && at_tty_tx_records == 15 && !tx_submissions);
	atomic_context = true;
	assert(at_tty_write_room(&tty) == 4064);
	atomic_context = false;
	assert(atomic_write(&tty, frame, 4096) == -ENOSPC);
	assert(at_tty_tx_records == 15 && (tty.flags & BIT(TTY_DO_WRITE_WAKEUP)));
	assert(!at_tty_tx_drain(&progress) && progress && at_tty_tx_records == 7);
	assert(wire_length == 8 * 4096 && tty_port_wakes == 8);
	memset(frame, 15, 4096);
	assert(atomic_write(&tty, frame, 4096) == 4096);
	assert(at_tty_tx_fifo.input > 65536);
	assert(!at_tty_tx_drain(&progress) && progress && !at_tty_tx_pending);
	assert(wire_length == 16 * 4096 && at_tty_tx_sent_bytes == wire_length);
	for (unsigned int index = 0; index < wire_length; index++)
		assert(wire[index] == index / 4096);
	assert(kfifo_is_empty(&at_tty_tx_fifo) && !at_tty_tx_records); cases++;
	reset(); start();
	at_tty_tx_fifo.input = at_tty_tx_fifo.output = UINT_MAX - 5;
	memset(frame, 0x73, 9);
	assert(atomic_write(&tty, frame, 9) == 9);
	assert(!at_tty_tx_drain(&progress) && progress && kfifo_is_empty(&at_tty_tx_fifo));
	assert(wire_length == 9 && !memcmp(frame, wire, 9)); cases++;
}

static void test_async_tty_retries_and_interleavings(void)
{
	static const u8 first[] = "first";
	struct tty_struct tty = {};
	bool progress;

	reset(); start();
	assert(atomic_write(&tty, first, sizeof(first) - 1) == sizeof(first) - 1);
	tx_result = -EAGAIN;
	assert(!at_tty_tx_drain(&progress) && !progress && at_tty_tx_records == 1);
	tx_result = -ENOMEM;
	assert(!at_tty_tx_drain(&progress) && !progress && at_tty_tx_pending == 5);
	assert(!wire_length && !at_tty_tx_sent_bytes && !at_tty_tx_cancelled_bytes);
	tx_result = 0; enqueue_during_send = true;
	assert(!at_tty_tx_drain(&progress) && progress && !at_tty_tx_pending);
	assert(wire_length == 11 && !memcmp(wire, "firstsecond", 11)); cases++;
	reset(); start();
	assert(atomic_write(&tty, first, 5) == 5);
	tx_result = -EIO;
	assert(at_tty_tx_drain(&progress) == -EIO && !progress && at_tty_tx_records == 1);
	tx_result = 1;
	assert(at_tty_tx_drain(&progress) == -EIO && at_tty_tx_records == 1);
	at_tty_tx_set_open(false);
	assert(!at_tty_tx_pending && !at_tty_tx_records && at_tty_tx_cancelled_bytes == 5);
	assert(atomic_write(&tty, first, 5) == -ENODEV);
	at_tty_tx_set_open(true); tx_result = 0;
	assert(atomic_write(&tty, first, 5) == 5);
	assert(!at_tty_tx_drain(&progress) && progress && wire_length == 5); cases++;
}

static void test_async_tty_pm_and_stop(void)
{
	static const u8 command[] = "AT\r";
	struct tty_struct tty = {};

	pm_setup();
	assert(atomic_write(&tty, command, 3) == 3);
	svc_pm_worker_idle = true; atomic_xchg(&svc_events, 0);
	assert(ccif_pm_prepare(&pm_device) == -EBUSY && !svc_pm_preparing);
	ccif_irqs_rearm(true);
	assert(!svc_pm_worker_idle && wake_source.active);
	assert(at_tty_tx_records == 1);
	md_service_stop();
	assert(!at_tty_tx_pending && at_tty_tx_cancelled_bytes == 3);
	assert(atomic_write(&tty, command, 3) == -ENODEV && !tx_submissions); cases++;
	reset(); start(); scenario = 7; expect_fault = true; tx_result = -EAGAIN;
	assert(atomic_write(&tty, command, 3) == 3);
	assert(md_service_irq_thread(NULL) == -ETIMEDOUT);
	assert(at_tty_tx_fault == -ETIMEDOUT && at_tty_tx_pending == 3 && !svc_irq_active);
	assert(!wire_length && !at_tty_tx_cancelled_bytes);
	at_tty_tx_set_open(false);
	assert(at_tty_tx_cancelled_bytes == 3); cases++;
	reset(); start(); scenario = 8;
	for (unsigned int index = 0; index < 9; index++)
		assert(atomic_write(&tty, command, 3) == 3);
	assert(!md_service_irq_thread(NULL));
	assert(wire_length == 27 && at_tty_tx_sent_bytes == 27 && !at_tty_tx_records);
	assert(svc_irq_retries == 1 && svc_loops == 2 && !svc_irq_fault); cases++;
}

static void test_async_tty_reopen_resets_retry_epoch(void)
{
	static const u8 command[] = "AT\r";
	struct ccif_retry retry = { .budget_ms = CCIF_TX_RETRY_MS };
	struct tty_struct tty = {};

	reset(); start();
	assert(atomic_write(&tty, command, 3) == 3);
	assert(at_tty_tx_retry(&retry, false) == 2);
	jiffies = 5000;
	at_tty_tx_set_open(false);
	at_tty_tx_set_open(true);
	assert(atomic_write(&tty, command, 3) == 3);
	assert(at_tty_tx_retry(&retry, false) == 2);
	assert(retry.deadline == 10000 && at_tty_tx_cancelled_bytes == 3);
	jiffies = 10000;
	assert(at_tty_tx_retry(&retry, false) == -ETIMEDOUT); cases++;
}

int main(void)
{
	test_request_failures();
	test_mask_rearm_stop();
	test_rearm_races();
	test_ack_and_ring_drain();
	test_ims_worker_dispatch();
	test_retry_and_tx_race();
	test_worker_scenarios();
	test_runtime_errors_and_teardown();
	test_pm_idle_guards();
	test_pm_roundtrip_and_tx();
	test_pm_failures_and_pending();
	test_pm_worker_and_stop();
	test_pm_tty_backpressure();
	test_async_tty_records_and_wrap();
	test_async_tty_retries_and_interleavings();
	test_async_tty_pm_and_stop();
	test_async_tty_reopen_resets_retry_epoch();
	printf("actual CCIF owner/worker/PM: %u cases passed; no hardware accessed\n", cases);
	return 0;
}
