// SPDX-License-Identifier: GPL-2.0-only
/*
 * Runtime DAPM route for the PECM30 speaker path.
 *
 * The stock audio configuration drives the AW87339 from LINEOUT L and uses
 * AIN0 for the main microphone. The in-tree machine driver routes the
 * amplifier from the headphone outputs and swaps AIN0/AIN1, so add the
 * missing live routes until the kernel is rebuilt.
 */

#include <linux/module.h>
#include <sound/soc.h>

static const struct snd_soc_dapm_route pecm30_routes[] = {
	{ "Speaker Amp INL", NULL, "LINEOUT L" },
	{ "Speaker Amp INR", NULL, "LINEOUT L" },
	{ "AIN0", NULL, "Main Mic" },
	{ "AIN1", NULL, "Headset Mic" },
};

static struct snd_soc_card *pecm30_card;

static int __init pecm30_audio_route_init(void)
{
	struct snd_soc_component *component;
	int ret;

	component = snd_soc_lookup_component_by_name("mt6359-sound");
	if (!component)
		return -ENODEV;

	pecm30_card = component->card;
	if (!pecm30_card)
		return -ENODEV;

	ret = snd_soc_dapm_add_routes(pecm30_card->dapm, pecm30_routes,
				      ARRAY_SIZE(pecm30_routes));
	if (ret)
		return ret;

	dev_info(pecm30_card->dev, "PECM30 runtime audio routes added\n");
	return 0;
}

static void __exit pecm30_audio_route_exit(void)
{
	if (!pecm30_card)
		return;

	snd_soc_dapm_del_routes(pecm30_card->dapm, pecm30_routes,
				ARRAY_SIZE(pecm30_routes));
}

module_init(pecm30_audio_route_init);
module_exit(pecm30_audio_route_exit);

MODULE_DESCRIPTION("PECM30 runtime DAPM routes");
MODULE_LICENSE("GPL");
