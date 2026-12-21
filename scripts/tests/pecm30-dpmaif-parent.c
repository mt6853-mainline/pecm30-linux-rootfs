#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>

#define READ_ONCE(value) (value)
#define MODULE_STATE_LIVE 0
#define MODULE_STATE_COMING 1
struct module { unsigned int users; bool going; unsigned int state; };
struct driver { struct module *owner; };
struct device { struct driver *driver; bool locked; };
struct dpmaif_device { struct device *parent; struct module *parent_owner; };

static struct module parent_module;
static struct driver parent_driver;
static struct device parent_device;
static unsigned int locks, unlocks, attempts, cases;

static void device_lock(struct device *parent)
{
	assert(parent == &parent_device && !parent->locked);
	parent->locked = true;
	locks++;
}

static void device_unlock(struct device *parent)
{
	assert(parent == &parent_device && parent->locked);
	parent->locked = false;
	unlocks++;
}

static bool try_module_get(struct module *module)
{
	assert(parent_device.locked && module == &parent_module);
	attempts++;
	if (module->going)
		return false;
	module->users++;
	return true;
}

#include "parent-pin.inc"

static struct dpmaif_device reset(void)
{
	parent_module = (struct module){};
	parent_driver = (struct driver){ &parent_module };
	parent_device = (struct device){ &parent_driver, false };
	locks = unlocks = attempts = 0;
	return (struct dpmaif_device){ .parent = &parent_device };
}

int main(void)
{
	for (unsigned int mode = 0; mode < 8; mode++) {
		struct dpmaif_device device = reset();

		if (!mode) device.parent = NULL;
		else if (mode == 1 || mode == 5) parent_device.driver = NULL;
		else if (mode == 2) parent_driver.owner = NULL;
		else if (mode == 3) parent_module.going = true;
		else if (mode == 6) parent_module.users = 3;
		else if (mode == 7) parent_module.state = MODULE_STATE_COMING;
		unsigned int before = parent_module.users;
		int result = dpmaif_pin_parent(&device);
		if (mode == 4 || mode == 6) {
			assert(!result && device.parent_owner == &parent_module);
			assert(parent_module.users == before + 1 && attempts == 1);
			device.parent_owner->users--;
			assert(parent_module.users == before);
		} else {
			assert(result == -ENODEV && !device.parent_owner);
			assert(parent_module.users == before);
		}
		assert(locks == unlocks && !parent_device.locked);
		assert(locks == (mode != 0));
		if (mode == 7)
			assert(!attempts);
		cases++;
	}
	printf("DPMAIF locked parent pin: %u actual-C cases passed\n", cases);
	return 0;
}
