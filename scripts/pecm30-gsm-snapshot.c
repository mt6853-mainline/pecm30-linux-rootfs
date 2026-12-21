#include <linux/module.h>
#include <linux/slab.h>
#include <linux/tty.h>
#include <linux/kfifo.h>
#include <linux/netdevice.h>
#include <linux/uaccess.h>
#include "gsm-layout.h"

static bool execute;
module_param(execute, bool, 0400);
static unsigned long mux_address;
module_param(mux_address, ulong, 0400);
static char snapshot[2048] = "not executed\n";
module_param_string(snapshot, snapshot, sizeof(snapshot), 0400);

static int __init pecm30_gsm_snapshot_init(void)
{
	static const unsigned int channels[] = { 0, 1, 3, 5, 58, 59 };
	struct gsm_mux *live_mux;
	struct gsm_mux *mux;
	struct gsm_dlci *channel;
	char name[16];
	size_t used = 0;
	int result = -EINVAL;
	unsigned int index;

	if (!execute)
		return 0;
	if (!mux_address || !IS_ALIGNED(mux_address, sizeof(void *)))
		return -EINVAL;
	mux = kzalloc(sizeof(*mux), GFP_KERNEL);
	channel = kzalloc(sizeof(*channel), GFP_KERNEL);
	if (!mux || !channel) {
		result = -ENOMEM;
		goto done;
	}
	if (copy_from_kernel_nofault(&live_mux, (void *)mux_address, sizeof(live_mux)) || !live_mux ||
	    copy_from_kernel_nofault(mux, live_mux, sizeof(*mux))) {
		result = -EFAULT;
		goto done;
	}
	if (mux->num || mux->dead || mux->encoding != GSM_BASIC_OPT || mux->adaption != 1 ||
	    mux->initiator != 1 || !mux->tty)
		goto done;
	if (copy_from_kernel_nofault(name, mux->tty->name, sizeof(name))) {
		result = -EFAULT;
		goto done;
	}
	if (memcmp(name, "ttyCCCI0", sizeof("ttyCCCI0")))
		goto done;
	used += scnprintf(snapshot + used, sizeof(snapshot) - used,
			  "mux=%u dead=%u stopped=%u tx_bytes=%u bad_fcs=%lu malformed=%lu io_error=%lu open_error=%lu\n",
			  mux->num, mux->dead, mux->constipated, mux->tx_bytes,
			  mux->bad_fcs, mux->malformed, mux->io_error, mux->open_error);
	for (index = 0; index < ARRAY_SIZE(channels); index++) {
		unsigned int address = channels[index];

		if (!mux->dlci[address])
			goto done;
		if (copy_from_kernel_nofault(channel, mux->dlci[address], sizeof(*channel))) {
			result = -EFAULT;
			goto done;
		}
		if (channel->gsm != live_mux || channel->addr != address || channel->state > DLCI_CLOSING)
			goto done;
		used += scnprintf(snapshot + used, sizeof(snapshot) - used,
				  "dlci=%u state=%d mode=%d dead=%u stopped=%u throttled=%u fifo=%u rx=%u tx=%u retries=%d\n",
				  address, channel->state, channel->mode, channel->dead,
				  channel->constipated, channel->throttled, kfifo_len(&channel->fifo),
				  channel->modem_rx, channel->modem_tx, channel->retries);
	}
	result = 0;
done:
	kfree(channel);
	kfree(mux);
	return result;
}

static void __exit pecm30_gsm_snapshot_exit(void)
{
}

module_init(pecm30_gsm_snapshot_init);
module_exit(pecm30_gsm_snapshot_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Read-only one-shot native GSM channel snapshot; no modem commands");
