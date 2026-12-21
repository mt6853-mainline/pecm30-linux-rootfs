#include <linux/capability.h>
#include <linux/compat.h>
#include <linux/io.h>
#include <linux/kfifo.h>
#include <linux/kthread.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/pm_wakeup.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/unaligned.h>
#include <linux/vmalloc.h>
#include "replay-data.inc"

static DEFINE_SPINLOCK(ccif_irq_lock);
static DEFINE_MUTEX(at_tx_lock);
static DECLARE_WAIT_QUEUE_HEAD(svc_event_wq);
static atomic_t svc_events = ATOMIC_INIT(0);
static struct platform_device *at_parent;
static struct wakeup_source *ccif_wakeup;
static struct task_struct *consumer;
static const u32 ccif_rx_queue_size[] = {80}, ccif_tx_queue_size[] = {128};
static void __iomem *at_smem, *svc_ccif;
static bool speech_port = true, svc_irq_active = true, ccism_hs2_seen = true;
static bool svc_pm_preparing, svc_pm_worker_idle, svc_pm_suspended, svc_pm_noirq;
static bool ims_stop_enabled = true;
static int resource_generation = 1;
static int svc_irq_fault, svc_pm_fault, ims_stop_stage, ims_stop_error;
static int md_exceptions, md_src_error, fs_write_inplace;
static int at_tty_tx_fault;
module_param(svc_irq_fault, int, 0400);
module_param(svc_pm_fault, int, 0400);
module_param(at_tty_tx_fault, int, 0400);
module_param(speech_port, bool, 0400);
module_param(ccism_hs2_seen, bool, 0400);
module_param(svc_irq_active, bool, 0400);
module_param(md_exceptions, int, 0400);
module_param(md_src_error, int, 0400);
module_param(fs_write_inplace, int, 0400);
module_param(resource_generation, int, 0400);
module_param(ims_stop_enabled, bool, 0400);
module_param(ims_stop_stage, int, 0400);
module_param(ims_stop_error, int, 0400);

static bool ccif_sram_is_hs1(void __iomem *base)
{
	return false;
}

static u32 ccif_queue_offset(unsigned int queue)
{
	return 0;
}

static int ccif_publish_doorbell(void __iomem *base, unsigned int queue, unsigned int channel)
{
	void __iomem *ring = at_smem + 32 + ccif_rx_queue_size[0] * 1024;

	if (base != svc_ccif || queue || channel != 4 || readl(at_smem + 20) || readl(at_smem + 24) != 32 ||
	    readl(ring) != RINGBUF_HDR_MAGIC || readl(ring + 4) != 16 || readl(ring + 8) != U32_MAX ||
	    readw(ring + 14) != 0x2fa0 || readl(ring + 16) != (BIT(31) | 5) ||
	    readl(ring + 24) != RINGBUF_TAIL_MAGIC || readl(ring + 28) != RINGBUF_TAIL_MAGIC)
		return -EPROTO;
	writel(32, at_smem + 20);
	return 0;
}

#include "pecm30-speech-port.inc"
#undef ioremap
#undef iounmap
#define ioremap(address, length) ((void __iomem *)vzalloc(length))
#define iounmap(address) vfree((void *)(address))
#include "pecm30-speech-shm.inc"
#undef ioremap
#undef iounmap
#include "pecm30-speech-call.inc"
#include "replay-terminal.inc"

static int replay_retired_get(char *buffer, const struct kernel_param *param)
{
	unsigned long flags;
	int result;

	mutex_lock(&at_tx_lock);
	spin_lock_irqsave(&ccif_irq_lock, flags);
	result = ims_speech_retired();
	spin_unlock_irqrestore(&ccif_irq_lock, flags);
	mutex_unlock(&at_tx_lock);
	return sysfs_emit(buffer, "%d\n", result);
}

static const struct kernel_param_ops retired_ops = { .get = replay_retired_get };
module_param_cb(replay_retired, &retired_ops, NULL, 0400);

static int consume(void *unused)
{
	bool progress;

	while (!kthread_should_stop()) {
		wait_event(svc_event_wq, kthread_should_stop() || atomic_read(&svc_events));
		if (kthread_should_stop())
			break;
		atomic_xchg(&svc_events, 0);
		speech_tx_drain(&progress);
		if (!speech_busy_locked() && speech_call_timeout() == MAX_SCHEDULE_TIMEOUT)
			__pm_relax(ccif_wakeup);
	}
	return 0;
}

static void replay_exit(void)
{
	if (!IS_ERR_OR_NULL(consumer))
		kthread_stop(consumer);
	speech_stop();
	speech_unregister();
	if (ccif_wakeup)
		wakeup_source_unregister(ccif_wakeup);
	platform_device_unregister(at_parent);
	vfree((void *)svc_ccif);
	vfree((void *)at_smem);
}

static int __init replay_init(void)
{
	const char *cmdline;
	int result = -ENOMEM;

	if (!of_machine_is_compatible("linux,dummy-virt") || of_machine_is_compatible("mediatek,mt6853") ||
	    of_property_read_string(of_chosen, "bootargs", &cmdline) ||
	    !strstr(cmdline, "console=ttyAMA0 rdinit=/init ") || !strstr(cmdline, " ims_speech_replay=1"))
		return -ENODEV;
	at_parent = platform_device_register_simple("speech-replay", -1, NULL, 0);
	if (IS_ERR(at_parent))
		return PTR_ERR(at_parent);
	ccif_wakeup = wakeup_source_register(&at_parent->dev, "speech-replay");
	at_smem = (void __iomem *)vzalloc(32 + (80 + 128) * 1024);
	svc_ccif = (void __iomem *)vzalloc(PAGE_SIZE);
	if (!at_smem || !svc_ccif || !ccif_wakeup)
		goto failed;
	writel(80 * 1024, at_smem + 16);
	writel(128 * 1024, at_smem + 28);
	speech_prepare();
	result = speech_register();
	if (result)
		goto failed;
	speech_set_online();
	speech_receive_packet(replay_alive, sizeof(replay_alive));
	if (strstr(cmdline, " ims_boot_notice=1")) {
		static const u8 notice[16] = { 0xff, 0xff, 0xff, 0xff, 0, 0, 0x70, 0xaf, 4, 0, 1, 0x80 };

		speech_receive_packet(notice, sizeof(notice));
	}
	consumer = kthread_run(consume, NULL, "speech-replay");
	if (!IS_ERR(consumer))
		return 0;
	result = PTR_ERR(consumer);
failed:
	replay_exit();
	return result;
}

module_init(replay_init);
module_exit(replay_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Isolated virtual PECM30 speech channel replay");
