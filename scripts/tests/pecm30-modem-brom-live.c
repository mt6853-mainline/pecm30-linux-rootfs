#include <linux/module.h>
#include <linux/of.h>
#include <linux/string.h>

#include "mt6853-md-brom.h"

static bool inspect;
module_param(inspect, bool, 0444);
static bool snapshot_valid, brom_ready;
module_param(snapshot_valid, bool, 0444);
module_param(brom_ready, bool, 0444);
static unsigned long flag_words[4], done_words[4];
module_param_array(flag_words, ulong, NULL, 0444);
module_param_array(done_words, ulong, NULL, 0444);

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

static int __init brom_inspect_init(void)
{
	struct mt6853_md_brom snapshot;
	const char *command_line;
	int ret;

	if (!inspect || !of_machine_is_compatible("oppo,pecm30") ||
	    !of_machine_is_compatible("mediatek,mt6853"))
		return -EPERM;
	ret = of_property_read_string(of_chosen, "bootargs", &command_line);
	if (ret || !target_serial(command_line))
		return -ENODEV;
	ret = mt6853_md_brom_snapshot(&snapshot);
	if (ret)
		return ret;
	flag_words[0] = snapshot.flags.a0;
	flag_words[1] = snapshot.flags.a1;
	flag_words[2] = snapshot.flags.a2;
	flag_words[3] = snapshot.flags.a3;
	done_words[0] = snapshot.done.a0;
	done_words[1] = snapshot.done.a1;
	done_words[2] = snapshot.done.a2;
	done_words[3] = snapshot.done.a3;
	brom_ready = snapshot.ready;
	snapshot_valid = true;
	pr_info("pecm30-modem-brom-live: AP flags sampled; BROM ready=%d; no MD writes\n",
		brom_ready);
	return 0;
}
module_init(brom_inspect_init);

static void __exit brom_inspect_exit(void)
{
}
module_exit(brom_inspect_exit);

MODULE_DESCRIPTION("Explicit PECM30 read-only ATF BROM query; no modem start or power control");
MODULE_LICENSE("GPL");
