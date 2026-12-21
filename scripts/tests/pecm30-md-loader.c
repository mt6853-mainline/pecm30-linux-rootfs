// SPDX-License-Identifier: GPL-2.0
/*
 * One-shot PECM30 modem image loader/release probe.
 *
 * The LK fastboot helper skips LK's normal load_modem_image() path, so the
 * modem BROM is released with 0xE0000000 still zeroed.  This module performs
 * the equivalent kernel-side flow: read the md1img container, load md1rom,
 * md1dsp and md1drdi into the same reserved windows as LK, apply the vendor
 * power-on sequence, and issue the kernel CCCI release SMC.
 */
#include <linux/arm-smccc.h>
#include <linux/clk.h>
#include <linux/delay.h>
#include <dt-bindings/clock/mt6853-clk.h>
#include <linux/fs.h>
#include <linux/file.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/regulator/consumer.h>
#include <linux/slab.h>
#include <linux/soc/mediatek/mtk_sip_svc.h>
#include <linux/string.h>
#include <linux/vmalloc.h>

#define MD_ROM_BASE		0xE0000000UL
#define MD_DSP_BASE		0xFC9E0000UL
#define MD_DRDI_BASE		0xE212DE1CUL
#define MD_RESERVED_SIZE	0x2130000UL
#define MD_HEADER_MAGIC		0x58881688U
#define MD_HEADER_SIZE		512U
#define MD_IMAGE_SCAN_LIMIT	0x8000000ULL
#define MD_IMAGE_MAX_SIZE	0x8000000U
#define MD_PARTITION		"/dev/disk/by-partlabel/md1img"
#define MD_PARTITION_FALLBACK	"/dev/sdc32"

#define INFRA_BASE		0x10001000UL
#define TOPCKGEN_BASE		0x10000000UL
#define CCIF_AP_BASE		0x10209000UL
#define CCIF_MD_BASE		0x1020A000UL
#define SPM_BASE		0x10006000UL

#define INFRA_SET		0x088
#define INFRA_STA		0x094
#define INFRA_CCIF_RESET0	0x150
#define INFRA_CCIF_RESET1	0x154
#define INFRA_MD_PROT_SET	0x2A0
#define INFRA_MD_PROT_CLR	0x2A4
#define INFRA_MD_PROT_STA	0x228
#define INFRA_MD_VDNR_SET	0xB84
#define INFRA_MD_VDNR_CLR	0xB88
#define INFRA_MD_VDNR_STA	0xB90
#define INFRA_MD_PROT_MASK	BIT(7)
#define INFRA_MD_VDNR_MASK	(BIT(2) | BIT(12) | BIT(20))
#define INFRA_CCIF_SPI0_MASK	(BIT(12) | BIT(13) | BIT(23) | BIT(26))
#define INFRA_CCIF_SPI6_MASK	(BIT(10) | BIT(16) | BIT(17) | BIT(26) | BIT(29))
#define INFRA_CLDMA_SPI1_MASK	BIT(3)
#define SRC_CLKENA		0x10001F0CUL
#define SPM_MD1_PWR_CON		0x300
#define SPM_MD_EXT_BUCK_ISO	0x398
#define SPM_PWR_STATUS		0x16C

#define CCCI_SECURE_POWER_CONFIG	6
#define CCCI_SECURE_FLIGHT_MODE	7
#define MD_KERNEL_BOOT_UP		0
#define MD_FLIGHT_MODE_OFF		0

#define CCIF_CON		0x00
#define CCIF_BUSY		0x04
#define CCIF_START		0x08
#define CCIF_TCHNUM		0x0C
#define CCIF_RCHNUM		0x10
#define CCIF_ACK		0x14
#define CCIF_CHDATA		0x100
#define CCIF_SRAM_SIZE		512

static bool inspect;
module_param(inspect, bool, 0444);
static unsigned int poll_ms = 30000;
module_param(poll_ms, uint, 0444);
static bool release;
module_param(release, bool, 0444);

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

static bool partition_ok;
static unsigned int image_size;
static unsigned int image_magic;
static unsigned int image_dsize;
static unsigned int dsp_size;
static unsigned int drdi_size;
static unsigned int images_loaded;
static bool image_header_ok;
static bool dsp_loaded;
static bool drdi_loaded;
static bool load_done;
static bool power_ok;
static int vrfdig_ret = -EINVAL;
static int vrfdig_uv_before;
static int vrfdig_uv_after;
static bool vrfdig_enabled;
static unsigned long topckgen_before, topckgen_after;
static unsigned long srcclkena_after;
static unsigned long spm0_after, spm8_after;
static unsigned long md1_pwr_con, md_ext_buck_iso, md_pwr_status;
static unsigned long smc_ret, smc_s0, smc_s1;
static unsigned long flight_ret, flight_s0, flight_s1, flight_s2;
static int md_clks_requested, md_clks_enabled, md_clks_failed;
static int top_axi_ret = -EINVAL, top_dpmaif_ret = -EINVAL;
static unsigned long prot_before, prot_after, vdnr_before, vdnr_after;
static unsigned long spi0_gates_before, spi0_gates_after;
static unsigned long spi1_gates_before, spi1_gates_after;
static unsigned long spi6_gates_before, spi6_gates_after;
static unsigned long rch_seen, rch_changes;
static unsigned long boot_ret, boot_status0, boot_status1;
static unsigned long ccif_con, ccif_busy, ccif_start, ccif_tchnum;
static unsigned long ccif_rchnum, ccif_ack;
static unsigned long md_ccif_con, md_ccif_busy, md_ccif_start, md_ccif_tchnum;
static unsigned long md_ccif_rchnum, md_ccif_ack;
static unsigned long ap_sram[4], md_sram[4];
module_param(partition_ok, bool, 0444);
module_param(image_size, uint, 0444);
module_param(image_magic, uint, 0444);
module_param(image_dsize, uint, 0444);
module_param(dsp_size, uint, 0444);
module_param(drdi_size, uint, 0444);
module_param(images_loaded, uint, 0444);
module_param(image_header_ok, bool, 0444);
module_param(dsp_loaded, bool, 0444);
module_param(drdi_loaded, bool, 0444);
module_param(load_done, bool, 0444);
module_param(power_ok, bool, 0444);
module_param(vrfdig_ret, int, 0444);
module_param(vrfdig_uv_before, int, 0444);
module_param(vrfdig_uv_after, int, 0444);
module_param(vrfdig_enabled, bool, 0444);
module_param(topckgen_before, ulong, 0444);
module_param(topckgen_after, ulong, 0444);
module_param(srcclkena_after, ulong, 0444);
module_param(spm0_after, ulong, 0444);
module_param(spm8_after, ulong, 0444);
module_param(md1_pwr_con, ulong, 0444);
module_param(md_ext_buck_iso, ulong, 0444);
module_param(md_pwr_status, ulong, 0444);
module_param(smc_ret, ulong, 0444);
module_param(smc_s0, ulong, 0444);
module_param(smc_s1, ulong, 0444);
module_param(flight_ret, ulong, 0444);
module_param(flight_s0, ulong, 0444);
module_param(flight_s1, ulong, 0444);
module_param(flight_s2, ulong, 0444);
module_param(md_clks_requested, int, 0444);
module_param(md_clks_enabled, int, 0444);
module_param(md_clks_failed, int, 0444);
module_param(top_axi_ret, int, 0444);
module_param(top_dpmaif_ret, int, 0444);
module_param(prot_before, ulong, 0444);
module_param(prot_after, ulong, 0444);
module_param(vdnr_before, ulong, 0444);
module_param(vdnr_after, ulong, 0444);
module_param(spi0_gates_before, ulong, 0444);
module_param(spi0_gates_after, ulong, 0444);
module_param(spi1_gates_before, ulong, 0444);
module_param(spi1_gates_after, ulong, 0444);
module_param(spi6_gates_before, ulong, 0444);
module_param(spi6_gates_after, ulong, 0444);
module_param(rch_seen, ulong, 0444);
module_param(rch_changes, ulong, 0444);
module_param(boot_ret, ulong, 0444);
module_param(boot_status0, ulong, 0444);
module_param(boot_status1, ulong, 0444);
module_param(ccif_con, ulong, 0444);
module_param(ccif_busy, ulong, 0444);
module_param(ccif_start, ulong, 0444);
module_param(ccif_tchnum, ulong, 0444);
module_param(ccif_rchnum, ulong, 0444);
module_param(ccif_ack, ulong, 0444);
module_param(md_ccif_con, ulong, 0444);
module_param(md_ccif_busy, ulong, 0444);
module_param(md_ccif_start, ulong, 0444);
module_param(md_ccif_tchnum, ulong, 0444);
module_param(md_ccif_rchnum, ulong, 0444);
module_param(md_ccif_ack, ulong, 0444);
module_param_array(ap_sram, ulong, NULL, 0444);
module_param_array(md_sram, ulong, NULL, 0444);

static struct clk *md_clks[10];

static const unsigned int md_clk_ids[] = {
	CLK_INFRA_DPMAIF_MAIN,
	CLK_INFRA_CLDMA_BCLK,
	CLK_INFRA_CCIF_AP,
	CLK_INFRA_CCIF_MD,
	CLK_INFRA_CCIF1_AP,
	CLK_INFRA_CCIF1_MD,
	CLK_INFRA_CCIF2_AP,
	CLK_INFRA_CCIF2_MD,
	CLK_INFRA_CCIF4_MD,
	CLK_INFRA_CCIF5_MD,
};

static const char * const md_clk_names[] = {
	"infra_dpmaif_main",
	"infra_cldma_bclk",
	"infra_ccif_ap",
	"infra_ccif_md",
	"infra_ccif1_ap",
	"infra_ccif1_md",
	"infra_ccif2_ap",
	"infra_ccif2_md",
	"infra_ccif4_md",
	"infra_ccif5_md",
};

static int copy_image(struct file *file, loff_t data_pos, unsigned int size,
		      phys_addr_t dest)
{
	void __iomem *mapped;
	void *image;
	ssize_t got;
	int ret;

	if (!size || size > MD_IMAGE_MAX_SIZE)
		return -EINVAL;

	image = vmalloc(size);
	if (!image)
		return -ENOMEM;

	got = kernel_read(file, image, size, &data_pos);
	if (got != size) {
		ret = got < 0 ? got : -EIO;
		goto out_free;
	}

	mapped = memremap(dest, size, MEMREMAP_WC);
	if (!mapped) {
		ret = -ENOMEM;
		goto out_free;
	}
	memcpy(mapped, image, size);
	wmb();
	mb();
	memunmap(mapped);

	pr_info("pecm30-md-loader: copied %#x bytes to %#llx\n", size, dest);
	ret = 0;
out_free:
	vfree(image);
	return ret;
}

static int load_md_images(void)
{
	const char *paths[] = {MD_PARTITION, MD_PARTITION_FALLBACK};
	struct file *file = NULL;
	u8 header[MD_HEADER_SIZE];
	loff_t pos = 0, header_pos;
	u32 size, magic;
	char name[33];
	int ret = -ENOENT;

	for (unsigned int i = 0; i < ARRAY_SIZE(paths); i++) {
		file = filp_open(paths[i], O_RDONLY, 0);
		if (!IS_ERR(file))
			break;
		file = NULL;
	}
	if (!file)
		return -ENOENT;
	partition_ok = true;

	while (pos + MD_HEADER_SIZE <= MD_IMAGE_SCAN_LIMIT) {
		header_pos = pos;
		ret = kernel_read(file, header, sizeof(header), &pos);
		if (ret != sizeof(header)) {
			ret = ret < 0 ? ret : -EIO;
			goto out;
		}

		magic = *(u32 *)header;
		size = *(u32 *)(header + sizeof(u32));
		if (!image_magic)
			image_magic = magic;
		if (magic != MD_HEADER_MAGIC || !size || size > MD_IMAGE_MAX_SIZE)
			break;

		memcpy(name, header + 8, sizeof(name) - 1);
		name[sizeof(name) - 1] = '\0';

		if (!strcmp(name, "md1rom") && !image_header_ok) {
			ret = copy_image(file, header_pos + MD_HEADER_SIZE, size,
					 MD_ROM_BASE);
			if (ret)
				goto out;
			image_header_ok = true;
			image_dsize = size;
			image_size = size;
			images_loaded++;
		} else if (!strcmp(name, "md1dsp") && !dsp_loaded) {
			ret = copy_image(file, header_pos + MD_HEADER_SIZE, size,
					 MD_DSP_BASE);
			if (ret)
				goto out;
			dsp_loaded = true;
			dsp_size = size;
			images_loaded++;
		} else if (!strcmp(name, "md1drdi") && !drdi_loaded) {
			ret = copy_image(file, header_pos + MD_HEADER_SIZE, size,
					 MD_DRDI_BASE);
			if (ret)
				goto out;
			drdi_loaded = true;
			drdi_size = size;
			images_loaded++;
		}

		if (image_header_ok && dsp_loaded && drdi_loaded) {
			ret = 0;
			goto out;
		}

		pos = header_pos + MD_HEADER_SIZE + ALIGN(size, 16);
	}
	ret = -ENOENT;
out:
	fput(file);
	return ret;
}

static void snapshot_md_gate_status(void __iomem *infra)
{
	spi0_gates_before = readl(infra + 0x94);
	spi1_gates_before = readl(infra + 0xAC);
	spi6_gates_before = readl(infra + 0xC8);
}

static int enable_md_clocks(void)
{
	struct device_node *provider;
	struct of_phandle_args args = { };
	struct clk *clk;
	int ret = 0;

	provider = of_find_compatible_node(NULL, NULL, "mediatek,mt6853-infracfg");
	if (!provider) {
		pr_err("pecm30-md-loader: infracfg clock provider not found\n");
		md_clks_requested = ARRAY_SIZE(md_clk_ids);
		md_clks_failed = ARRAY_SIZE(md_clk_ids);
		return -ENODEV;
	}

	args.np = provider;
	args.args_count = 1;
	md_clks_requested = ARRAY_SIZE(md_clk_ids);
	for (unsigned int i = 0; i < ARRAY_SIZE(md_clk_ids); i++) {
		args.args[0] = md_clk_ids[i];
		clk = of_clk_get_from_provider(&args);
		if (IS_ERR(clk)) {
			pr_err("pecm30-md-loader: %s lookup failed: %ld\n",
			       md_clk_names[i], PTR_ERR(clk));
			md_clks_failed++;
			ret = PTR_ERR(clk);
			continue;
		}

		md_clks[i] = clk;
		ret = clk_prepare_enable(clk);
		if (ret) {
			pr_err("pecm30-md-loader: %s enable failed: %d\n",
			       md_clk_names[i], ret);
			md_clks_failed++;
			continue;
		}
		md_clks_enabled++;
		pr_info("pecm30-md-loader: enabled %s at %lu Hz\n",
			md_clk_names[i], clk_get_rate(clk));
	}
	of_node_put(provider);
	return md_clks_failed ? -EIO : 0;
}

static int enable_top_clock(unsigned int id, const char *name)
{
	struct device_node *provider;
	struct of_phandle_args args = { };
	struct clk *clk;
	int ret;

	provider = of_find_compatible_node(NULL, NULL, "mediatek,mt6853-topckgen");
	if (!provider)
		return -ENODEV;

	args.np = provider;
	args.args_count = 1;
	args.args[0] = id;
	clk = of_clk_get_from_provider(&args);
	of_node_put(provider);
	if (IS_ERR(clk))
		return PTR_ERR(clk);

	ret = clk_prepare_enable(clk);
	if (!ret)
		pr_info("pecm30-md-loader: enabled %s at %lu Hz\n", name, clk_get_rate(clk));
	return ret;
}

static void release_md_bus_protection(void __iomem *infra)
{
	prot_before = readl(infra + INFRA_MD_PROT_STA);
	vdnr_before = readl(infra + INFRA_MD_VDNR_STA);
	writel(INFRA_MD_VDNR_MASK, infra + INFRA_MD_VDNR_CLR);
	writel(INFRA_MD_PROT_MASK, infra + INFRA_MD_PROT_CLR);
	prot_after = readl(infra + INFRA_MD_PROT_STA);
	vdnr_after = readl(infra + INFRA_MD_VDNR_STA);
	pr_info("pecm30-md-loader: bus protect %08lx/%08lx -> %08lx/%08lx\n",
		prot_before, vdnr_before, prot_after, vdnr_after);
}

static void read_ccif_regs(void __iomem *ccif, unsigned long *con,
			   unsigned long *busy, unsigned long *start,
			   unsigned long *tchnum, unsigned long *rchnum,
			   unsigned long *ack)
{
	*con = readl(ccif + CCIF_CON);
	*busy = readl(ccif + CCIF_BUSY);
	*start = readl(ccif + CCIF_START);
	*tchnum = readl(ccif + CCIF_TCHNUM);
	*rchnum = readl(ccif + CCIF_RCHNUM);
	*ack = readl(ccif + CCIF_ACK);
}

static bool poll_mask(void __iomem *reg, unsigned long mask, bool set, int timeout_ms)
{
	for (int waited = 0; waited < timeout_ms; waited++) {
		unsigned int value = readl(reg);

		if (!!(value & mask) == set)
			return true;
		usleep_range(1000, 2000);
	}
	return false;
}

static bool md1_power_off(void __iomem *spm, void __iomem *infra)
{
	unsigned int value;

	/* Block MD bus masters before removing MTCMOS. */
	writel(INFRA_MD_PROT_MASK, infra + INFRA_MD_PROT_SET);
	if (!poll_mask(infra + INFRA_MD_PROT_STA, INFRA_MD_PROT_MASK, true, 1000)) {
		pr_err("pecm30-md-loader: MD bus protect ack timeout\n");
		return false;
	}
	writel(INFRA_MD_VDNR_MASK, infra + INFRA_MD_VDNR_SET);
	if (!poll_mask(infra + INFRA_MD_VDNR_STA, INFRA_MD_VDNR_MASK, true, 1000)) {
		pr_err("pecm30-md-loader: MD VDNR ack timeout\n");
		return false;
	}

	value = readl(spm + SPM_MD1_PWR_CON);
	value &= ~BIT(2);
	writel(value, spm + SPM_MD1_PWR_CON);
	if (!poll_mask(spm + SPM_PWR_STATUS, BIT(0), false, 1000)) {
		pr_err("pecm30-md-loader: MD power-off ack timeout\n");
		return false;
	}

	value = readl(spm + SPM_MD_EXT_BUCK_ISO);
	value |= BIT(0);
	writel(value, spm + SPM_MD_EXT_BUCK_ISO);
	value |= BIT(1);
	writel(value, spm + SPM_MD_EXT_BUCK_ISO);
	value = readl(spm + SPM_MD1_PWR_CON);
	value &= ~BIT(0);
	writel(value, spm + SPM_MD1_PWR_CON);

	pr_info("pecm30-md-loader: MD powered off, pwr_con=%08x status=%08x buck=%08x\n",
		readl(spm + SPM_MD1_PWR_CON), readl(spm + SPM_PWR_STATUS),
		readl(spm + SPM_MD_EXT_BUCK_ISO));
	return true;
}

static bool md1_power_on(void __iomem *spm)
{
	unsigned int value;
	int timeout = 1000;

	/* MD_EXT_BUCK_ISO_CON[1:0] = 0 */
	value = readl(spm + SPM_MD_EXT_BUCK_ISO);
	value &= ~0x3;
	writel(value, spm + SPM_MD_EXT_BUCK_ISO);
	md_ext_buck_iso = readl(spm + SPM_MD_EXT_BUCK_ISO);

	/* PWR_RST_B = 1, then PWR_ON = 1 */
	value = readl(spm + SPM_MD1_PWR_CON);
	value |= BIT(0);
	writel(value, spm + SPM_MD1_PWR_CON);
	value |= BIT(2);
	writel(value, spm + SPM_MD1_PWR_CON);
	md1_pwr_con = readl(spm + SPM_MD1_PWR_CON);

	while (timeout--) {
		md_pwr_status = readl(spm + SPM_PWR_STATUS);
		if (md_pwr_status & BIT(0))
			return true;
		usleep_range(1000, 2000);
	}
	return false;
}

static int enable_vrfdig(void)
{
	struct regulator *reg;
	int ret;

	reg = regulator_get_optional(NULL, "vpu");
	if (IS_ERR(reg)) {
		vrfdig_ret = PTR_ERR(reg);
		pr_err("pecm30-md-loader: vrfdig lookup failed: %d\n", vrfdig_ret);
		return vrfdig_ret;
	}

	vrfdig_uv_before = regulator_get_voltage(reg);
	ret = regulator_set_voltage(reg, 700000, 700000);
	if (!ret)
		ret = regulator_enable(reg);
	vrfdig_ret = ret;
	vrfdig_uv_after = regulator_get_voltage(reg);
	vrfdig_enabled = regulator_is_enabled(reg) > 0;
	regulator_put(reg);
	usleep_range(300, 500);

	pr_info("pecm30-md-loader: vrfdig ret=%d uv=%d->%d enabled=%d\n",
		vrfdig_ret, vrfdig_uv_before, vrfdig_uv_after, vrfdig_enabled);
	return ret;
}

static void set_flight_mode(unsigned int mode)
{
	struct arm_smccc_res res;

	arm_smccc_smc(MTK_SIP_KERNEL_CCCI_CONTROL, CCCI_SECURE_FLIGHT_MODE,
		      mode, 0, 0, 0, 0, 0, &res);
	flight_ret = res.a0;
	flight_s0 = res.a1;
	flight_s1 = res.a2;
	flight_s2 = res.a3;
	pr_info("pecm30-md-loader: flight mode=%u ret=%lu %08lx/%08lx/%08lx\n",
		mode, flight_ret, flight_s0, flight_s1, flight_s2);
}

static int __init md_loader_init(void)
{
	const char *command_line;
	struct arm_smccc_res res;
	void __iomem *infra, *top, *spm, *ccif, *md_ccif;
	unsigned long rch;
	int ret;

	if (!inspect || !of_machine_is_compatible("oppo,pecm30") ||
	    !of_machine_is_compatible("mediatek,mt6853"))
		return -EPERM;
	ret = of_property_read_string(of_chosen, "bootargs", &command_line);
	if (ret || !target_serial(command_line))
		return -ENODEV;

	infra = ioremap(INFRA_BASE, 0x1000);
	top = ioremap(TOPCKGEN_BASE, 0x1000);
	spm = ioremap(SPM_BASE, 0x1000);
	ccif = ioremap(CCIF_AP_BASE, 0x1000);
	md_ccif = ioremap(CCIF_MD_BASE, 0x1000);
	if (!infra || !top || !spm || !ccif || !md_ccif) {
		ret = -ENOMEM;
		goto out_unmap;
	}

	set_flight_mode(1);
	if (!md1_power_off(spm, infra)) {
		ret = -ETIMEDOUT;
		goto out_unmap;
	}

	ret = load_md_images();
	if (ret) {
		pr_err("pecm30-md-loader: image load failed: %d (rom=%d dsp=%d drdi=%d)\n",
		       ret, image_header_ok, dsp_loaded, drdi_loaded);
		goto out_unmap;
	}
	load_done = true;
	pr_info("pecm30-md-loader: md1img magic=%08x rom=%#x dsp=%#x drdi=%#x\n",
		image_magic, image_dsize, dsp_size, drdi_size);

	topckgen_before = readl(top);
	writel(topckgen_before & ~(BIT(8) | BIT(9)), top);
	topckgen_after = readl(top);

	writel((readl(infra + 0xF0C) & ~0xff) | 0x21, infra + 0xF0C);
	srcclkena_after = readl(infra + 0xF0C);
	writel(0x0B160001, spm);
	writel(readl(spm + 8) | BIT(21), spm + 8);
	spm0_after = readl(spm);
	spm8_after = readl(spm + 8);

	snapshot_md_gate_status(infra);
	ret = enable_md_clocks();
	spi0_gates_after = readl(infra + 0x94);
	spi1_gates_after = readl(infra + 0xAC);
	spi6_gates_after = readl(infra + 0xC8);
	pr_info("pecm30-md-loader: clocks requested=%d enabled=%d failed=%d\n",
		md_clks_requested, md_clks_enabled, md_clks_failed);
	top_axi_ret = enable_top_clock(CLK_TOP_AXI, "top_axi");
	top_dpmaif_ret = enable_top_clock(CLK_TOP_DPMAIF_MAIN, "top_dpmaif_main");
	pr_info("pecm30-md-loader: top clocks axi=%d dpmaif=%d\n",
		top_axi_ret, top_dpmaif_ret);
	if (ret) {
		pr_warn("pecm30-md-loader: direct infra gate fallback\n");
		writel(INFRA_CCIF_SPI0_MASK, infra + 0x88);
		writel(INFRA_CLDMA_SPI1_MASK, infra + 0xA4);
		writel(INFRA_CCIF_SPI6_MASK, infra + 0xC0);
		spi0_gates_after = readl(infra + 0x94);
		spi1_gates_after = readl(infra + 0xAC);
		spi6_gates_after = readl(infra + 0xC8);
		ret = 0;
	}
	pr_info("pecm30-md-loader: gates %08lx/%08lx/%08lx -> %08lx/%08lx/%08lx\n",
		spi0_gates_before, spi1_gates_before, spi6_gates_before,
		spi0_gates_after, spi1_gates_after, spi6_gates_after);

	release_md_bus_protection(infra);
	writel(BIT(7) | BIT(8), infra + INFRA_CCIF_RESET0);
	writel(BIT(7) | BIT(8), infra + INFRA_CCIF_RESET1);
	for (unsigned int i = 0; i < CCIF_SRAM_SIZE / sizeof(u32); i++) {
		writel(0, ccif + CCIF_CHDATA + i * sizeof(u32));
		writel(0, md_ccif + CCIF_CHDATA + i * sizeof(u32));
	}
	pr_info("pecm30-md-loader: infra sta=%08x\n", readl(infra + INFRA_STA));

	ret = enable_vrfdig();
	if (ret)
		goto out_unmap;

	set_flight_mode(MD_FLIGHT_MODE_OFF);
	power_ok = md1_power_on(spm);
	pr_info("pecm30-md-loader: power_ok=%d pwr_con=%08lx buck=%08lx status=%08lx\n",
		power_ok, md1_pwr_con, md_ext_buck_iso, md_pwr_status);
	if (!power_ok) {
		ret = -ETIMEDOUT;
		goto out_unmap;
	}

	if (release) {
		read_ccif_regs(ccif, &ccif_con, &ccif_busy, &ccif_start,
			       &ccif_tchnum, &ccif_rchnum, &ccif_ack);
		read_ccif_regs(md_ccif, &md_ccif_con, &md_ccif_busy, &md_ccif_start,
			       &md_ccif_tchnum, &md_ccif_rchnum, &md_ccif_ack);
		arm_smccc_smc(MTK_SIP_KERNEL_CCCI_CONTROL,
			      CCCI_SECURE_POWER_CONFIG, MD_KERNEL_BOOT_UP,
			      0, 0, 0, 0, 0, &res);
		smc_ret = res.a0;
		smc_s0 = res.a1;
		smc_s1 = res.a2;
		pr_info("pecm30-md-loader: release ret=%lu s0=%08lx s1=%08lx\n",
			smc_ret, smc_s0, smc_s1);
	}

	rch_seen = readl(ccif + CCIF_RCHNUM);
	for (unsigned int waited = 0; waited < poll_ms; waited += 100) {
		rch = readl(ccif + CCIF_RCHNUM);
		if (rch != rch_seen)
			rch_changes++;
		rch_seen |= rch;
		rch_seen |= readl(md_ccif + CCIF_RCHNUM);
		msleep(100);
	}
	pr_info("pecm30-md-loader: rch=%08lx changes=%lu\n", rch_seen, rch_changes);
	read_ccif_regs(ccif, &ccif_con, &ccif_busy, &ccif_start,
		       &ccif_tchnum, &ccif_rchnum, &ccif_ack);
	read_ccif_regs(md_ccif, &md_ccif_con, &md_ccif_busy, &md_ccif_start,
		       &md_ccif_tchnum, &md_ccif_rchnum, &md_ccif_ack);
	for (unsigned int i = 0; i < 4; i++) {
		ap_sram[i] = readl(ccif + CCIF_CHDATA + i * sizeof(u32));
		md_sram[i] = readl(md_ccif + CCIF_CHDATA + i * sizeof(u32));
	}
	pr_info("pecm30-md-loader: ap sram %08lx %08lx %08lx %08lx\n",
		ap_sram[0], ap_sram[1], ap_sram[2], ap_sram[3]);
	pr_info("pecm30-md-loader: md sram %08lx %08lx %08lx %08lx\n",
		md_sram[0], md_sram[1], md_sram[2], md_sram[3]);
	pr_info("pecm30-md-loader: ap ccif %08lx/%08lx/%08lx/%08lx/%08lx/%08lx\n",
		ccif_con, ccif_busy, ccif_start, ccif_tchnum, ccif_rchnum, ccif_ack);
	pr_info("pecm30-md-loader: md ccif %08lx/%08lx/%08lx/%08lx/%08lx/%08lx\n",
		md_ccif_con, md_ccif_busy, md_ccif_start, md_ccif_tchnum,
		md_ccif_rchnum, md_ccif_ack);

	arm_smccc_smc(MTK_SIP_KERNEL_CCCI_CONTROL,
		      CCCI_SECURE_POWER_CONFIG, 4, 0, 0, 0, 0, 0, &res);
	boot_ret = res.a0;
	boot_status0 = res.a1;
	boot_status1 = res.a2;
	pr_info("pecm30-md-loader: boot ret=%lu status0=%08lx status1=%08lx\n",
		boot_ret, boot_status0, boot_status1);
	ret = 0;

out_unmap:
	if (infra)
		iounmap(infra);
	if (top)
		iounmap(top);
	if (spm)
		iounmap(spm);
	if (ccif)
		iounmap(ccif);
	if (md_ccif)
		iounmap(md_ccif);
	return ret;
}
module_init(md_loader_init);

static void __exit md_loader_exit(void)
{
}
module_exit(md_loader_exit);

MODULE_DESCRIPTION("PECM30 one-shot md1rom/md1dsp/md1drdi loader and release probe");
MODULE_LICENSE("GPL");
