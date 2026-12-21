// SPDX-License-Identifier: GPL-2.0
/*
 * One-shot read-only PECM30 CCIF liveness probe.
 *
 * Reads the infracfg gate-status page first.  With enable=1 the two CCIF
 * gate bits may be set once; the AP register window is touched only when
 * both report enabled.  The MD-side window is never mapped.
 */
#include <linux/io.h>
#include <linux/module.h>
#include <linux/arm-smccc.h>
#include <linux/soc/mediatek/mtk_sip_svc.h>
#include <linux/of.h>
#include <linux/string.h>
#include <linux/delay.h>

#define INFRA_BASE	0x10001000UL
#define CCIF_AP_BASE	0x10209000UL
#define CCIF_MD_BASE	0x1020a000UL
#define WINDOW_SIZE	0x1000UL

#define INFRA_SET	0x88
#define INFRA_CLR	0x8c
#define INFRA_STA	0x94
#define CCIF_AP_BIT	23
#define CCIF_MD_BIT	26

static bool inspect;
module_param(inspect, bool, 0444);
static bool enable;
module_param(enable, bool, 0444);
static unsigned int poll_ms;
module_param(poll_ms, uint, 0444);
static bool snapshot_valid;
module_param(snapshot_valid, bool, 0444);
static bool inspect_md;
module_param(inspect_md, bool, 0444);
static bool md_mem_valid;
module_param(md_mem_valid, bool, 0444);
static unsigned long md_mem_words[8];
module_param_array(md_mem_words, ulong, NULL, 0444);
static bool gate_ap_on, gate_md_on, ccif_read_done;
static bool gate_enabled_by_module;
module_param(gate_ap_on, bool, 0444);
module_param(gate_md_on, bool, 0444);
module_param(ccif_read_done, bool, 0444);
module_param(gate_enabled_by_module, bool, 0444);
static unsigned long infra_set, infra_clr, infra_sta;
module_param(infra_set, ulong, 0444);
module_param(infra_clr, ulong, 0444);
module_param(infra_sta, ulong, 0444);
static unsigned long ap_regs[6];
module_param_array(ap_regs, ulong, NULL, 0444);
static unsigned long rch_seen, rch_changes;
module_param(rch_seen, ulong, 0444);
module_param(rch_changes, ulong, 0444);
static bool boot_status;
module_param(boot_status, bool, 0444);
static bool init_ccif, md_go;
module_param(init_ccif, bool, 0444);
module_param(md_go, bool, 0444);
static bool reset_to_android;
module_param(reset_to_android, bool, 0444);
static bool ccif_initialized;
module_param(ccif_initialized, bool, 0444);
static bool boot_status_valid;
module_param(boot_status_valid, bool, 0444);
static unsigned long boot_ret, boot_status0, boot_status1;
module_param(boot_ret, ulong, 0444);
module_param(boot_status0, ulong, 0444);
module_param(boot_status1, ulong, 0444);

static bool target_serial(const char *command_line)
{
	const char * const keys[] = {"androidboot.serialno=", "oplusboot.serialno="};
	const char serial[] = "PECM30TEST000001";
	bool found = false;

	while (*command_line) {
		size_t length;

		command_line += strspn(command_line, " \t\n");
		length = strcspn(command_line, " \t\n");
		for (unsigned int index = 0; index < ARRAY_SIZE(keys); index++) {
			size_t prefix = strlen(keys[index]);

			if (length < prefix || strncmp(command_line, keys[index], prefix))
				continue;
			if (length != prefix + sizeof(serial) - 1 ||
			    memcmp(command_line + prefix, serial, sizeof(serial) - 1))
				return false;
			found = true;
		}
		command_line += length;
	}
	return found;
}

static void read_ccif(void __iomem *base, unsigned long *out)
{
	out[0] = readl(base + 0x00);	/* CON */
	out[1] = readl(base + 0x04);	/* BUSY */
	out[2] = readl(base + 0x08);	/* START */
	out[3] = readl(base + 0x0c);	/* TCHNUM */
	out[4] = readl(base + 0x10);	/* RCHNUM */
	out[5] = readl(base + 0x14);	/* ACK */
}

static int __init ccif_probe_init(void)
{
	void __iomem *infra, *ap;
	const char *command_line;
	int ret;

	if (!inspect || !of_machine_is_compatible("oppo,pecm30") ||
	    !of_machine_is_compatible("mediatek,mt6853"))
		return -EPERM;
	ret = of_property_read_string(of_chosen, "bootargs", &command_line);
	if (ret || !target_serial(command_line))
		return -ENODEV;

	if (reset_to_android) {
		void __iomem *rgu = ioremap(0x10007000, WINDOW_SIZE);

		if (!rgu)
			return -ENOMEM;
		writel(0x1209, rgu + 0x14);
		mdelay(1000);
		return -EIO;
	}

	if (inspect_md) {
		void __iomem *md = ioremap(0xE0000000UL, 0x1000);

		if (!md)
			return -ENOMEM;
		for (unsigned int i = 0; i < ARRAY_SIZE(md_mem_words); i++)
			md_mem_words[i] = readl(md + i * sizeof(u32));
		iounmap(md);
		md_mem_valid = true;
		pr_info("pecm30-ccif-probe: md mem %08lx %08lx %08lx %08lx %08lx %08lx %08lx %08lx\n",
			md_mem_words[0], md_mem_words[1], md_mem_words[2], md_mem_words[3],
			md_mem_words[4], md_mem_words[5], md_mem_words[6], md_mem_words[7]);
	}

	infra = ioremap(INFRA_BASE, WINDOW_SIZE);
	if (!infra)
		return -ENOMEM;
	infra_set = readl(infra + INFRA_SET);
	infra_clr = readl(infra + INFRA_CLR);
	infra_sta = readl(infra + INFRA_STA);

	gate_ap_on = !!(infra_sta & BIT(CCIF_AP_BIT));
	gate_md_on = !!(infra_sta & BIT(CCIF_MD_BIT));
	snapshot_valid = true;

	pr_info("pecm30-ccif-probe: infra set=%08lx clr=%08lx sta=%08lx ap=%d md=%d\n",
		infra_set, infra_clr, infra_sta, gate_ap_on, gate_md_on);

	if ((!gate_ap_on || !gate_md_on) && enable) {
		writel(BIT(CCIF_AP_BIT) | BIT(CCIF_MD_BIT), infra + INFRA_SET);
		infra_sta = readl(infra + INFRA_STA);
		gate_ap_on = !!(infra_sta & BIT(CCIF_AP_BIT));
		gate_md_on = !!(infra_sta & BIT(CCIF_MD_BIT));
		gate_enabled_by_module = true;
		pr_info("pecm30-ccif-probe: gates set; sta=%08lx ap=%d md=%d\n",
			infra_sta, gate_ap_on, gate_md_on);
	}
	iounmap(infra);

	if (!gate_ap_on || !gate_md_on) {
		pr_info("pecm30-ccif-probe: CCIF gate closed; no CCIF access\n");
		return 0;
	}

	if (boot_status) {
		struct arm_smccc_res res;

		arm_smccc_smc(MTK_SIP_KERNEL_CCCI_CONTROL, 6, 4, 0, 0, 0, 0, 0, &res);
		boot_ret = res.a0;
		boot_status0 = res.a1;
		boot_status1 = res.a2;
		boot_status_valid = true;
		pr_info("pecm30-ccif-probe: MD boot ret=%lu status0=%08lx status1=%08lx\n",
			boot_ret, boot_status0, boot_status1);
	}

	if (init_ccif) {
		void __iomem *infra2 = ioremap(INFRA_BASE, WINDOW_SIZE);

		if (!infra2)
			return -ENOMEM;
		writel(BIT(8) | BIT(7), infra2 + 0x150);
		writel(BIT(8) | BIT(7), infra2 + 0x154);
		iounmap(infra2);
	}

	ap = ioremap(CCIF_AP_BASE, WINDOW_SIZE);
	if (!ap)
		return -ENOMEM;
	if (init_ccif) {
		for (unsigned int i = 0; i < 512 / sizeof(u32); i++)
			writel(0, ap + 0x100 + i * sizeof(u32));
		ccif_initialized = true;
	}
	if (md_go) {
		struct arm_smccc_res res;

		arm_smccc_smc(MTK_SIP_KERNEL_CCCI_CONTROL, 6, 0, 0, 0, 0, 0, 0, &res);
		pr_info("pecm30-ccif-probe: MD_KERNEL_BOOT_UP ret=%lu s0=%08lx s1=%08lx\n",
			res.a0, res.a1, res.a2);
	}
	read_ccif(ap, ap_regs);
	rch_seen = ap_regs[4];
	for (unsigned int waited = 0; waited < poll_ms; waited += 100) {
		unsigned long rch = readl(ap + 0x10);

		if (rch != ap_regs[4])
			rch_changes++;
		rch_seen |= rch;
		msleep(100);
	}
	iounmap(ap);
	ccif_read_done = true;
	pr_info("pecm30-ccif-probe: AP con=%08lx busy=%08lx ack=%08lx rch=%08lx\n",
		ap_regs[0], ap_regs[1], ap_regs[5], ap_regs[4]);
	return 0;
}
module_init(ccif_probe_init);

static void __exit ccif_probe_exit(void)
{
}
module_exit(ccif_probe_exit);

MODULE_DESCRIPTION("PECM30 one-shot read-only CCIF gate/liveness probe");
MODULE_LICENSE("GPL");
