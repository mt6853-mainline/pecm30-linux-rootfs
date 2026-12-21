#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
#define BIT(bit) (1U << (bit))
#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))
#define __iomem
#define RTC_PDN1_OFFSET 0x2c
#define RTC_FASTBOOT BIT(13)
#define RTC_BBPU 0
#define RTC_BBPU_CBUSY BIT(6)
#define mb() do { } while (0)
struct regmap { u32 pdn1; };
struct mtk_rtc_data { u32 wrtgr; };
struct mt6397_rtc { struct regmap *regmap; u32 addr_base; struct mtk_rtc_data *data; int lock; };
static struct regmap map;
static struct mtk_rtc_data data = { .wrtgr = 0x3a };
static struct mt6397_rtc rtc = { .regmap = &map, .addr_base = 0x588, .data = &data };
static u32 registers[4][0x1000 / 4];
static unsigned int pdn1_before, pdn1_after, maps, fail_map, writes, rtc_ops, fail_rtc_op;
static unsigned int rtc_writes, checks, unmaps;
static bool scp_stopped, marked, reset_stuck[2], busy_stuck, bad_readback;

static void *ioremap(unsigned long address, size_t size)
{
    static const unsigned long addresses[] = {0x10006000, 0x10001000, 0x10730000, 0x10740000};
    assert(size == 0x1000 && address == addresses[maps]);
    maps++;
    return maps == fail_map ? NULL : registers[maps - 1];
}
static void iounmap(void *address) { (void)address; unmaps++; }
static u32 readl(void *address)
{
    for (unsigned int index = 0; index < 2; index++)
        if (address == (void *)&registers[index + 2][1])
            return reset_stuck[index] ? 1 : 0xff00;
    return *(u32 *)address;
}
static void writel(u32 value, void *address)
{
    assert(value == 1 && (address == &registers[2][1] || address == &registers[3][1]));
    writes++;
}
static void mutex_lock(int *lock) { assert(!*lock); *lock = 1; }
static void mutex_unlock(int *lock) { assert(*lock); *lock = 0; }
static int rtc_access(void) { assert(rtc.lock); return ++rtc_ops == fail_rtc_op ? -EIO : 0; }
static int regmap_read(struct regmap *regmap, u32 offset, u32 *value)
{
    assert(regmap == &map && (offset == 0x5b4 || offset == 0x588));
    int result = rtc_access();
    if (!result)
        *value = offset == 0x588 ? (busy_stuck ? BIT(6) : 1) :
                 map.pdn1 ^ (bad_readback && rtc_writes ? 1 : 0);
    return result;
}
static int regmap_update_bits(struct regmap *regmap, u32 offset, u32 mask, u32 value)
{
    assert(regmap == &map && offset == 0x5b4 && mask == BIT(13) && value == BIT(13));
    int result = rtc_access();
    if (!result) { map.pdn1 |= value; rtc_writes++; }
    return result;
}
static int regmap_write(struct regmap *regmap, u32 offset, u32 value)
{
    assert(regmap == &map && offset == 0x5c2 && value == 1);
    int result = rtc_access();
    if (!result) rtc_writes++;
    return result;
}
#define readl_poll_timeout(address, value, condition, delay, timeout) ({ \
    int result = -ETIMEDOUT; \
    assert((delay) == 1000 && (timeout) == 1000000); \
    for (unsigned int attempt = 0; attempt < 3; attempt++) { \
        value = readl(address); if (condition) { result = 0; break; } \
    } result; })
#define regmap_read_poll_timeout(regmap, offset, value, condition, delay, timeout) ({ \
    int result = -ETIMEDOUT; \
    assert((delay) == 10 && (timeout) == 1000000); \
    for (unsigned int attempt = 0; attempt < 3; attempt++) { \
        result = regmap_read(regmap, offset, &(value)); \
        if (result || (condition)) break; \
        result = -ETIMEDOUT; \
    } result; })

#include "actual-handoff.inc"

static void require(bool condition)
{
    checks++;
    if (!condition) { fprintf(stderr, "failed check %u\n", checks); assert(condition); }
}
static void reset(void)
{
    memset(registers, 0, sizeof(registers));
    registers[0][0x398 / 4] = 3;
    registers[1][0x228 / 4] = BIT(7);
    registers[1][0xb90 / 4] = 0x101004;
    maps = fail_map = writes = rtc_ops = fail_rtc_op = rtc_writes = unmaps = 0;
    scp_stopped = marked = reset_stuck[0] = reset_stuck[1] = busy_stuck = bad_readback = false;
    pdn1_before = pdn1_after = 0;
    map.pdn1 = 0x5a5;
    rtc.lock = 0;
}
int main(void)
{
    reset();
    require(prepare_handoff(&rtc) == 0);
    require(scp_stopped && marked && writes == 2 && rtc_writes == 2 && unmaps == 4 && !rtc.lock);
    require(pdn1_before == 0x5a5 && pdn1_after == 0x25a5 && map.pdn1 == 0x25a5);
    reset(); registers[0][0x170 / 4] = 1;
    require(prepare_handoff(&rtc) == 0 && marked);
    for (unsigned int guard = 0; guard < 7; guard++) {
        reset();
        if (guard == 0) registers[0][0x16c / 4] = 1;
        if (guard == 1) registers[0][0x300 / 4] = BIT(0);
        if (guard == 2) registers[0][0x300 / 4] = BIT(2);
        if (guard == 3) registers[0][0x398 / 4] = 1;
        if (guard == 4) registers[1][0x228 / 4] = 0;
        if (guard == 5) registers[1][0xb90 / 4] &= ~BIT(12);
        if (guard == 6) registers[1][0xb90 / 4] &= ~BIT(20);
        require(prepare_handoff(&rtc) == -EBUSY && !writes && !rtc_ops && !marked && !rtc.lock);
    }
    for (unsigned int failed = 1; failed <= 4; failed++) {
        reset(); fail_map = failed;
        require(prepare_handoff(&rtc) == -ENOMEM && !writes && !rtc_ops && unmaps == 4);
    }
    for (unsigned int core = 0; core < 2; core++) {
        reset(); reset_stuck[core] = true;
        require(prepare_handoff(&rtc) == -ETIMEDOUT && !scp_stopped && !rtc_ops);
    }
    for (unsigned int failed = 1; failed <= 5; failed++) {
        reset(); fail_rtc_op = failed;
        require(prepare_handoff(&rtc) == -EIO && !marked && !rtc.lock && unmaps == 4);
    }
    reset(); busy_stuck = true;
    require(prepare_handoff(&rtc) == -ETIMEDOUT && !marked && !rtc.lock);
    reset(); bad_readback = true;
    require(prepare_handoff(&rtc) == -EIO && !marked && !rtc.lock);
    reset(); map.pdn1 |= BIT(13);
    require(prepare_handoff(&rtc) == -EALREADY && !rtc_writes && !marked);
    require(target_serial("androidboot.serialno=PECM30TEST000001"));
    require(!target_serial("androidboot.serialno=PECM30TEST000001x"));
    require(!target_serial("xandroidboot.serialno=PECM30TEST000001"));
    require(!target_serial("androidboot.serialno=PECM30TEST000001 oplusboot.serialno=wrong"));
    printf("PASS actual handoff/RTC helpers: %u checks\n", checks);
    return 0;
}
