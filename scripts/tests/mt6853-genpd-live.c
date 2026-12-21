// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/*
 * Explicitly loaded, temporary PECM30 MFG domain test. No GPU MMIO/clock access.
 * The voltage pair was observed on this device under Android GPU load.
 * Never built into the production kernel or loaded automatically.
 */
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/pm_domain.h>
#include <linux/pm_runtime.h>
#include <linux/regulator/consumer.h>

#define MFG_MASK (BIT(2) | BIT(3) | BIT(4) | BIT(5) | BIT(7))

static struct platform_device *consumers[3];
static struct regulator *vgpu, *vsram;
static void __iomem *spm;
static int saved_vgpu, saved_vsram;
static bool vgpu_enabled, vsram_enabled, hold_rails;
static int result = -EINPROGRESS;
module_param(result, int, 0444);
static unsigned int cycles;
module_param(cycles, uint, 0444);

static u32 status(void)
{
	u32 first = readl(spm + 0x16c) & MFG_MASK;
	u32 second = readl(spm + 0x170) & MFG_MASK;

	pr_info("mt6853-genpd-live: status %08x/%08x\n", first, second);
	return first | second;
}

static int expect(u32 mask)
{
	u32 first = readl(spm + 0x16c) & MFG_MASK;
	u32 second = readl(spm + 0x170) & MFG_MASK;

	if (first == mask && second == mask)
		return 0;
	pr_err("mt6853-genpd-live: expected %08x, got %08x/%08x\n",
	       mask, first, second);
	return -EIO;
}

static int enable(unsigned int index)
{
	int ret = pm_runtime_resume_and_get(&consumers[index]->dev);

	pr_info("mt6853-genpd-live: resume leaf %u: %d\n", index, ret);
	return ret;
}

static int disable(unsigned int index)
{
	int ret;

	dev_pm_genpd_synced_poweroff(&consumers[index]->dev);
	ret = pm_runtime_put_sync_suspend(&consumers[index]->dev);
	pr_info("mt6853-genpd-live: suspend leaf %u: %d\n", index, ret);
	return ret;
}

static void cleanup(void)
{
	int ret;

	if (hold_rails) {
		pr_err("mt6853-genpd-live: retaining test resources/rails until reboot\n");
		return;
	}
	for (unsigned int i = 0; i < ARRAY_SIZE(consumers); i++) {
		if (!consumers[i])
			continue;
		pm_runtime_disable(&consumers[i]->dev);
		pm_genpd_remove_device(&consumers[i]->dev);
		platform_device_unregister(consumers[i]);
		consumers[i] = NULL;
	}
	if (!IS_ERR_OR_NULL(vgpu)) {
		if (saved_vgpu > 0) {
			ret = regulator_set_voltage(vgpu, saved_vgpu, saved_vgpu);
			if (ret && !result)
				result = ret;
		}
		if (vgpu_enabled) {
			ret = regulator_disable(vgpu);
			if (ret && !result)
				result = ret;
		}
		regulator_put(vgpu);
		vgpu = NULL;
	}
	if (!IS_ERR_OR_NULL(vsram)) {
		if (saved_vsram > 0) {
			ret = regulator_set_voltage(vsram, saved_vsram, saved_vsram);
			if (ret && !result)
				result = ret;
		}
		if (vsram_enabled) {
			ret = regulator_disable(vsram);
			if (ret && !result)
				result = ret;
		}
		regulator_put(vsram);
		vsram = NULL;
	}
	if (spm) {
		iounmap(spm);
		spm = NULL;
	}
}

static int __init test_init(void)
{
	struct device_node *node;
	struct of_phandle_args spec;
	const unsigned int ids[] = {2, 3, 4};
	const u32 leaves[] = {BIT(4), BIT(5), BIT(7)};
	int ret;

	if (!of_machine_is_compatible("oppo,pecm30"))
		return -ENODEV;

	spm = ioremap(0x10006000, 0x1000);
	if (!spm)
		return -ENOMEM;
	if (status()) {
		ret = -EBUSY;
		goto done;
	}
	vgpu = regulator_get(NULL, "vproc1");
	vsram = regulator_get(NULL, "vsram_md");
	if (IS_ERR(vgpu) || IS_ERR(vsram)) {
		ret = -ENODEV;
		goto done;
	}
	saved_vgpu = regulator_get_voltage(vgpu);
	saved_vsram = regulator_get_voltage(vsram);
	pr_info("mt6853-genpd-live: initial rails %d/%d uV, enabled %d/%d\n",
		saved_vgpu, saved_vsram, regulator_is_enabled(vgpu),
		regulator_is_enabled(vsram));
	if (saved_vgpu <= 0 || saved_vsram <= 0) {
		ret = -EINVAL;
		goto done;
	}
	ret = regulator_set_voltage(vsram, 750000, 750000);
	if (ret)
		goto done;
	ret = regulator_enable(vsram);
	if (ret)
		goto done;
	vsram_enabled = true;
	ret = regulator_set_voltage(vgpu, 637500, 637500);
	if (ret)
		goto done;
	ret = regulator_enable(vgpu);
	if (ret)
		goto done;
	vgpu_enabled = true;
	msleep(10);
	if (regulator_get_voltage(vgpu) != 637500 ||
	    regulator_get_voltage(vsram) != 750000) {
		ret = -EIO;
		goto done;
	}
	node = of_find_compatible_node(NULL, NULL, "mediatek,mt6853-power-controller");
	if (!node) {
		ret = -ENODEV;
		goto done;
	}
	spec.np = node;
	spec.args_count = 1;
	for (unsigned int i = 0; i < ARRAY_SIZE(ids); i++) {
		struct platform_device *pdev;

		pdev = platform_device_register_simple("mt6853-genpd-live", i, NULL, 0);
		if (IS_ERR(pdev)) {
			ret = PTR_ERR(pdev);
			goto put_node;
		}
		spec.args[0] = ids[i];
		ret = of_genpd_add_device(&spec, &pdev->dev);
		if (ret) {
			platform_device_unregister(pdev);
			goto put_node;
		}
		consumers[i] = pdev;
		pm_runtime_enable(&pdev->dev);
	}
	/* DISP is ALWAYS_ON. Only the otherwise unused MFG domains may idle. */
	of_genpd_sync_state(node);
	for (unsigned int i = 0; i < ARRAY_SIZE(ids); i++) {
		for (unsigned int repeat = 0; repeat < 3; repeat++) {
			ret = enable(i);
			if (ret < 0)
				goto put_node;
			ret = expect(BIT(2) | BIT(3) | leaves[i]);
			if (ret)
				goto put_node;
			msleep(10);
			ret = disable(i);
			if (ret < 0)
				goto put_node;
			ret = expect(0);
			if (ret)
				goto put_node;
			cycles++;
		}
	}
	for (unsigned int i = 0; i < ARRAY_SIZE(ids); i++) {
		ret = enable(i);
		if (ret < 0)
			goto put_node;
	}
	ret = expect(MFG_MASK);
	if (ret)
		goto put_node;
	for (int i = ARRAY_SIZE(ids) - 1; i >= 0; i--) {
		ret = disable(i);
		if (ret < 0)
			goto put_node;
	}
	ret = expect(0);
	if (!ret)
		cycles++;
put_node:
	of_node_put(node);
done:
	result = ret;
	if (spm && status())
		hold_rails = true;
	cleanup();
	pr_info("mt6853-genpd-live: result=%d completed=%u\n", result, cycles);
	/* Keep result readable even after failure. Reboot instead of unloading then. */
	return 0;
}

static void __exit test_exit(void)
{
	cleanup();
}

module_init(test_init);
module_exit(test_exit);
MODULE_LICENSE("GPL");
MODULE_AUTHOR("Osilvfe <osilvfe@gmail.com>");
MODULE_DESCRIPTION("Temporary PECM30 MFG genpd cycling test");
