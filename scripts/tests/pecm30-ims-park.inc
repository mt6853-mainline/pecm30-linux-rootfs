#define SPM_PWR_STATUS 0x16c
#define SPM_MD1_PWR_CON 0x300
#define SPM_MD_EXT_BUCK_ISO 0x398
#define INFRA_MD_PROT_STA 0x228
#define INFRA_MD_PROT_MASK BIT(7)
#define INFRA_MD_VDNR_STA 0xb90
#define INFRA_MD_VDNR_MASK 0x101004
#define CCIF_RCHNUM 0
#define atomic_read(ptr) (*(ptr))
#define kfifo_is_empty(ptr) (!*(ptr))

struct module;
typedef int (*pecm30_park_fn)(struct module *, u32, void *, bool);
struct ccif_irq_owner { bool requested, wake_enabled, masked; };
struct task_struct { int refs; };
static struct ccif_irq_owner ccif_irqs[2];
static struct task_struct worker, *svc_task;
static int at_tx_lock, at_owner_lock;
static bool ccif_irq_lock;
#define spin_lock_irqsave(lock, flags) do { assert(!*(lock)); *(lock) = true; (flags) = 1; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { assert(*(lock) && (flags)); *(lock) = false; } while (0)
static u32 registers[1024], receive_pending;
static void *svc_ccif = &receive_pending;
static bool service_irq = true, at_parent = true, ccism_hs2_seen = true, at_smem = true;
static bool ccism_scp_supported, speech_port, md_exceptions, svc_pm_fault, svc_irq_fault;
static bool md_src_error, at_tty_tx_fault, fs_write_inplace, md_src_lock_en = true;
static bool at_char_active, at_tty_active, at_tty_tx_open, at_tty_tx_pending, at_tty_tx_fifo;
static bool fs_rx_stream_active, svc_pm_preparing, svc_pm_suspended, svc_pm_noirq, md_src_held;
static bool ccif_kick_pending, svc_irq_active, svc_pm_worker_idle, detached, ims_stop_enabled;
static int resource_generation = 1, svc_events, flight_ret;
static unsigned int ims_stop_stage, injected, off_calls, flights, stops;
static struct net *actor;

#ifdef PECM30_TEST_IMS_SPEECH
static bool retired;
static int ims_speech_retired(void)
{
	if (!retired || (injected == 18 && ims_stop_stage == 2) || (injected == 19 && !svc_task))
		return -EBUSY;
	return 0;
}
#endif

static bool speech_busy_locked(void) { return false; }
static bool pecm30_md_owner_source_busy(int generation) { return detached || generation != 1; }
static int ccif_pm_rings_idle(void) { return injected == 3 && !svc_task ? -EBUSY : 0; }
static void get_task_struct(struct task_struct *task) { task->refs++; }
static void put_task_struct(struct task_struct *task) { task->refs--; }

static void ccif_irqs_mask_locked(void)
{
	assert(ccif_irq_lock);
	assert(dpmaif->park_stage == 2 && ims_stop_stage == 2 && !running && !reset_count);
	assert(dpmaif->hardware_touched && dpmaif->pinned && !dpmaif->irq_enabled);
	svc_irq_active = false;
	ccif_irqs[0].masked = ccif_irqs[1].masked = true;
}

static void ccif_irqs_sync(void)
{
	assert(!ccif_irq_lock && worker.refs == 1 && !svc_irq_active);
	if (injected == 17)
		receive_pending = 1;
}

static int kthread_stop(struct task_struct *task)
{
	assert(task == svc_task && task->refs == 1 && !svc_irq_active);
	stops++;
	return injected == 2 ? -EIO : 0;
}

static int pecm30_md_owner_detach(int generation)
{
	assert(!svc_task && !svc_irq_active && !detached && generation == 1 && !reset_count);
	if (injected == 4)
		return -EIO;
	detached = true;
	return 0;
}

static void set_flight_mode(int mode)
{
	assert(mode == 1 && detached && !svc_task && !reset_count && !off_calls);
	flights++;
	flight_ret = injected == 5;
}

static bool md1_power_off(void *spm, void *base)
{
	assert(spm == registers && base == infra && detached && flights == 1 && !flight_ret);
	assert(!running && dpmaif->pinned && !reset_count && ims_stop_stage == 4);
	off_calls++;
	if (injected == 6)
		return false;
	registers[SPM_PWR_STATUS / 4] = injected == 7;
	registers[SPM_MD1_PWR_CON / 4] = injected == 8 ? 4 : 0;
	registers[SPM_MD_EXT_BUCK_ISO / 4] = injected == 9 ? 1 : 3;
	infra[INFRA_MD_PROT_STA / 4] = injected == 10 ? 0 : INFRA_MD_PROT_MASK;
	infra[INFRA_MD_VDNR_STA / 4] = injected == 11 ? 4 : INFRA_MD_VDNR_MASK;
	registers[0x430 / 4] = injected == 12;
	return true;
}

static int park_callback(struct module *parent, u32 generation, void *spm, bool check_only)
{
	int result;

	assert(!ccif_irq_lock);
	if (check_only) {
		assert(!spm && !ims_stop_stage && !dpmaif->park_stage && !stops && !off_calls);
	} else if (spm) {
		assert(ims_stop_stage == 5 && off_calls == 1 && !reset_count && !module_puts);
		if (injected == 13)
			registers[SPM_PWR_STATUS / 4] = 1;
		block_protection = injected == 14;
		lose_protection = injected == 15;
	} else {
		assert(ims_stop_stage == 1 && !stops && !off_calls);
	}
	result = dpmaif_park_locked(dpmaif, generation, actor, spm, check_only);
	if (!check_only && !spm && injected == 16)
		svc_events = 1;
	return result;
}

#include "terminal.inc"

static void check_ims_park(void)
{
	struct net private = { .ns = { .inum = 42 } };
	struct net_device netdev = { .network = &private, .netns_immutable = true,
		.reg_state = NETREG_REGISTERED, .ifindex = 2, .down = true };

	unsigned int failures = 17;
#ifdef PECM30_TEST_IMS_SPEECH
	failures = 19;
	speech_port = true;
#endif
	for (injected = 0; injected <= failures; injected++) {
		struct dpmaif_device device = { .hw = hardware(), .netdev = &netdev, .ims_net = &private,
			.irq_enabled = true, .hardware_touched = true, .pinned = true, .ims_held = true,
			.tx_queue = 3, .mapping_generation = 7, .clocks = {0, 1} };
		int result;
		unsigned int baseline;

		block_protection = lose_protection = false;
		assert(!start_hardware(&device.hw));
		infra_mem[0] = BIT(10) | BIT(2);
		svc_events = receive_pending = clocks_disabled = 0;
		reset_count = module_puts = ims_stop_stage = off_calls = flights = stops = 0;
		actor = &private;
		dpmaif = &device;
		ims_only = running = svc_pm_worker_idle = svc_irq_active = true;
		detached = faulted = lhif_mapping = ims_stop_enabled = false;
		svc_task = &worker;
		ccif_irqs[0] = ccif_irqs[1] = (struct ccif_irq_owner){ .requested = true };
		memset(registers, 0, sizeof(registers));
		registers[SPM_PWR_STATUS / 4] = 1;
		registers[SPM_MD1_PWR_CON / 4] = 5;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EPERM);
		ims_stop_enabled = true;
		at_tty_active = true;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EBUSY);
		at_tty_active = false;
		fs_write_inplace = true;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EPERM);
		fs_write_inplace = false;
		assert(!ims_stop_stage && !device.park_stage && !reset_count);
		baseline = writes;
#ifdef PECM30_TEST_IMS_SPEECH
		retired = false;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EBUSY);
		assert(writes == baseline && !ims_stop_stage && !device.park_stage && !off_calls && !stops);
		retired = true;
#endif
		actor = &init_net;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EPERM);
		actor = &private;
		assert(ims_stop_commit(park_callback, 8, registers, infra) == -EPERM);
		assert(dpmaif_park_locked(&device, 7, actor, registers, false) == -EBUSY);
		assert(dpmaif_park_locked(&device, 7, actor, registers, true) == -EPERM);
		svc_pm_preparing = true;
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EBUSY);
		svc_pm_preparing = false;
		assert(writes == baseline && !ims_stop_stage && !device.park_stage && !clocks_disabled);
		assert(dpmaif_stop_locked(&device) == -EBUSY && !reset_count);
		idle_failure = injected == 1;
		result = ims_stop_commit(park_callback, 7, registers, infra);
		assert(!worker.refs && !running && !device.irq_enabled && !ccif_irq_lock);
		assert(ims_stop_commit(park_callback, 7, registers, infra) == -EPERM);
		assert(dpmaif_stop_locked(&device) == -EBUSY);
		if (injected) {
			assert(result < 0 && ims_stop_stage < 6 && device.park_stage < 4);
			assert(!module_puts && reset_count == (injected == 15) && device.pinned && device.hardware_touched);
			assert(off_calls == (injected >= 6 && injected <= 15));
			assert(stops == (injected != 1 && injected != 16 && injected != 18));
			if (injected >= 18)
				assert(!detached && !flights && ims_stop_stage == 2 && device.park_stage == 2);
			assert(clocks_disabled == (injected == 14 || injected == 15 ? 2 : 0));
		} else {
			assert(!result && ims_stop_stage == 6 && device.park_stage == 4);
			assert(clocks_disabled == 2 && device.clocks_stopped && infra_mem[0] == BIT(2));
			assert(module_puts == 1 && reset_count == 1 && !device.pinned && !device.hardware_touched);
		}
	}
	ims_only = faulted = running = false;
	dpmaif = NULL;
	printf("IMS park: read-only preflight, ordered stop, %u failures, held pin, no reset before off proof passed\n", failures);
}
