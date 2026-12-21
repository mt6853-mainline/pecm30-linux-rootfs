#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

#define __init
#define __exit
#define __iomem
#define BIT(value) (1u << (value))
#define ARRAY_SIZE(value) (sizeof(value) / sizeof((value)[0]))
#define module_param(...)
#define module_init(...)
#define module_exit(...)
#define MODULE_LICENSE(...)
#define MODULE_DESCRIPTION(...)

struct device_node { int unused; };
static struct device_node chosen_node;
static bool valid_board, missing_chosen, map_failure, owner_busy;
static bool get_missing_held, get_missing_ack, put_still_held, put_still_requested;
static const char *bootargs;
static int property_error, get_error, put_error;
static unsigned int hardware_status, get_calls, put_calls, maps, unmaps, cases;
static unsigned char region[4096];

static bool of_machine_is_compatible(const char *compatible)
{
    assert(!strcmp(compatible, "oppo,pecm30"));
    return valid_board;
}

static struct device_node *of_find_node_by_path(const char *path)
{
    assert(!strcmp(path, "/chosen"));
    return missing_chosen ? NULL : &chosen_node;
}

static int of_property_read_string(struct device_node *node, const char *name, const char **value)
{
    assert(node == &chosen_node && !strcmp(name, "bootargs"));
    *value = bootargs;
    return property_error;
}

static void of_node_put(struct device_node *node)
{
    assert(node == &chosen_node);
}

static void *ioremap(unsigned long address, unsigned int length)
{
    assert(address == 0x10006000 && length == 0x1000);
    maps++;
    return map_failure ? NULL : region;
}

static void iounmap(void *pointer)
{
    assert(pointer == region);
    unmaps++;
}

static unsigned int readl(const void *pointer)
{
    assert(pointer == region + 0x430);
    return hardware_status;
}

static bool pecm30_md_owner_source_busy(int generation)
{
    assert(generation == 2);
    return owner_busy;
}

static int pecm30_md_owner_source(int generation, bool request, unsigned int *held)
{
    assert(generation == 2);
    if (request) {
        get_calls++;
        hardware_status |= BIT(0);
        if (!get_missing_ack && !get_error)
            hardware_status |= BIT(4);
        *held = !get_missing_held;
        return get_error;
    }
    put_calls++;
    if (!put_still_requested && !put_error)
        hardware_status &= ~BIT(0);
    *held = put_still_held || put_error;
    return put_error;
}

#include "probe-actual.inc"

static void reset(void)
{
    execute = inspected = attempted = completed = false;
    generation = 2;
    operation_error = 0;
    held_get = held_final = source_before = source_held = source_after = 0;
    spm = NULL;
    valid_board = true;
    missing_chosen = map_failure = owner_busy = false;
    get_missing_held = get_missing_ack = put_still_held = put_still_requested = false;
    bootargs = "console=tty0 androidboot.serialno=PECM30TEST000001";
    property_error = get_error = put_error = 0;
    hardware_status = 0x40;
    get_calls = put_calls = maps = unmaps = 0;
}

static void finish(void)
{
    unsigned int previous_puts = put_calls;
    source_probe_exit();
    assert(put_calls == previous_puts);
    assert(unmaps == (spm != NULL));
    cases++;
}

int main(void)
{
    reset(); assert(!source_probe_init());
    assert(inspected && !attempted && !completed && !get_calls && !put_calls && hardware_status == 0x40); finish();
    reset(); valid_board = false; execute = true;
    assert(source_probe_init() == -ENODEV && !maps && !get_calls); finish();
    reset(); bootargs = "androidboot.serialno=foreign"; execute = true;
    assert(source_probe_init() == -ENODEV && !maps && !get_calls); finish();
    reset(); bootargs = "androidboot.serialno=PECM30TEST000001 oplusboot.serialno=foreign";
    assert(source_probe_init() == -ENODEV && !maps); finish();
    reset(); generation = 1; execute = true;
    assert(source_probe_init() == -ENODEV && !maps && !get_calls); finish();
    reset(); missing_chosen = true;
    assert(source_probe_init() == -ENODEV && !maps); finish();
    reset(); property_error = -ENOENT;
    assert(source_probe_init() == -ENOENT && !maps); finish();
    reset(); map_failure = true;
    assert(source_probe_init() == -ENOMEM && !inspected && !get_calls); finish();
    reset(); execute = true; hardware_status |= BIT(0);
    assert(!source_probe_init() && operation_error == -EBUSY && !get_calls && !attempted); finish();
    reset(); execute = true; owner_busy = true;
    assert(!source_probe_init() && operation_error == -EBUSY && !get_calls && !attempted); finish();
    reset(); execute = true;
    assert(!source_probe_init() && completed && !operation_error && get_calls == 1 && put_calls == 1);
    assert((source_held & 0x11) == 0x11 && !(source_after & BIT(0)) && !held_final); finish();
    reset(); execute = true; get_error = -ETIMEDOUT;
    assert(!source_probe_init() && !completed && operation_error == -ETIMEDOUT && held_get && !put_calls);
    assert(hardware_status & BIT(0)); finish();
    reset(); execute = true; get_missing_held = true;
    assert(!source_probe_init() && operation_error == -EIO && !put_calls); finish();
    reset(); execute = true; get_missing_ack = true;
    assert(!source_probe_init() && operation_error == -EIO && !put_calls); finish();
    reset(); execute = true; put_error = -EIO;
    assert(!source_probe_init() && operation_error == -EIO && get_calls == 1 && put_calls == 1 && !completed); finish();
    reset(); execute = true; put_still_held = true;
    assert(!source_probe_init() && operation_error == -EIO && !completed && put_calls == 1); finish();
    reset(); execute = true; put_still_requested = true;
    assert(!source_probe_init() && operation_error == -EIO && !completed && put_calls == 1); finish();
    printf("Actual source-probe init/exit: %u cases passed; no hardware SMC or MMIO\n", cases);
    return 0;
}
