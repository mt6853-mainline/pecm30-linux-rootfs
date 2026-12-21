#include "mt6853-md-resources.h"

static int __maybe_unused
pecm30_md_resources_compile(struct device *dev, struct mt6853_md_resources *resources,
			   struct mt6853_md_power *power)
{
	int ret;

	ret = mt6853_md_resources_get(dev, resources);
	if (ret)
		return ret;
	ret = mt6853_md_resources_prepare(resources);
	if (ret)
		return ret;
	ret = mt6853_md_power_on(power, resources->spm, resources->infra);
	if (ret)
		return ret;
	ret = mt6853_md_power_off(power, resources->spm, resources->infra);
	if (ret)
		return ret;
	ret = mt6853_md_resources_unprepare(resources);
	if (ret)
		return ret;
	return mt6853_md_resources_put(resources);
}
