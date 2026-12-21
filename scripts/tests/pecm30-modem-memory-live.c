#include <linux/io.h>
#include <linux/ioport.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/string.h>

#define REMAP_BASE 0x10043000
#define REMAP_WORDS 9
#define REMAP_SIZE (REMAP_WORDS * sizeof(u32))

static bool inspect;
module_param(inspect, bool, 0444);
static bool snapshot_valid;
module_param(snapshot_valid, bool, 0444);
static unsigned int remap_words[REMAP_WORDS];
module_param_array(remap_words, uint, NULL, 0444);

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

static int __init memory_inspect_init(void)
{
	u32 before[REMAP_WORDS];
	const char *command_line;
	void __iomem *remap;
	int ret;
	unsigned int index;

	if (!inspect || !of_machine_is_compatible("oppo,pecm30") ||
	    !of_machine_is_compatible("mediatek,mt6853"))
		return -EPERM;
	ret = of_property_read_string(of_chosen, "bootargs", &command_line);
	if (ret || !target_serial(command_line))
		return -ENODEV;
	if (region_intersects(REMAP_BASE, REMAP_SIZE, IORESOURCE_SYSTEM_RAM,
			      IORES_DESC_NONE) != REGION_DISJOINT)
		return -EPERM;
	if (!request_mem_region(REMAP_BASE, REMAP_SIZE, "pecm30-md-remap-inspect"))
		return -EBUSY;
	remap = ioremap(REMAP_BASE, REMAP_SIZE);
	if (!remap) {
		ret = -ENOMEM;
		goto release;
	}
	for (index = 0; index < REMAP_WORDS; index++)
		before[index] = readl(remap + 4 * index);
	for (index = 0; index < REMAP_WORDS; index++)
		remap_words[index] = readl(remap + 4 * index);
	if (memcmp(before, remap_words, sizeof(before))) {
		ret = -EAGAIN;
		goto unmap;
	}
	snapshot_valid = true;
	pr_info("pecm30-modem-memory-live: stable AP remap snapshot; no SMC, writes or MD release\n");
unmap:
	iounmap(remap);
release:
	release_mem_region(REMAP_BASE, REMAP_SIZE);
	return ret;
}
module_init(memory_inspect_init);

static void __exit memory_inspect_exit(void)
{
}
module_exit(memory_inspect_exit);

MODULE_DESCRIPTION("Explicit PECM30 AP remap read-only snapshot without SMC");
MODULE_LICENSE("GPL");
