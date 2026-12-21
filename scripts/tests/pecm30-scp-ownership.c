#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
#define __iomem
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define GFP_KERNEL 0
#define pr_info(...) do { } while (0)
#define wmb() do { } while (0)

static unsigned char original_memory[0x3000], private_memory[0x3000];
static unsigned char sram_memory[0x100], stage_memory[0x100];
static void *sram = sram_memory, *stage_mem = stage_memory;
static bool sensor_policy_ready, corrupt_private, corrupt_original, drop_pointer;
static unsigned int allocations, fail_allocation, header_writes, checks;

static u32 get_unaligned_le32(const void *address)
{
    u32 value;
    memcpy(&value, address, sizeof(value));
    return value;
}

static void put_unaligned_le32(u32 value, void *address)
{
    memcpy(address, &value, sizeof(value));
}

static void *kmalloc(size_t length, unsigned int flags)
{
    (void)flags;
    return ++allocations == fail_allocation ? NULL : malloc(length);
}

static void kfree(void *memory) { free(memory); }
static void iounmap(void *mapping) { (void)mapping; }

#include "actual-constants.inc"

static void *ioremap(unsigned long address, unsigned int length)
{
    if (length != 0x3000)
        abort();
    if (address == SCP_SENSOR_CONFIG_BASE)
        return original_memory;
    if (address == SCP_AP_SENSOR_CONFIG_BASE)
        return private_memory;
    abort();
}

static void memcpy_fromio(void *destination, const void *source, size_t length)
{
    memcpy(destination, source, length);
}

static void memcpy_toio(void *destination, const void *source, size_t length)
{
    if (destination != private_memory || length != SCP_SENSOR_CONFIG_SIZE)
        abort();
    memcpy(destination, source, length);
    if (corrupt_private)
        private_memory[20] ^= 1;
    if (corrupt_original)
        original_memory[20] ^= 1;
}

static u32 readl(const void *address) { return get_unaligned_le32(address); }

static void writel(u32 value, void *address)
{
    if (address != sram_memory + SCP_SENSOR_INFO_OFFSET && address != stage_memory + SCP_SENSOR_INFO_OFFSET)
        abort();
    header_writes++;
    if (!drop_pointer || address != sram_memory + SCP_SENSOR_INFO_OFFSET)
        put_unaligned_le32(value, address);
}

#include "actual-ownership.inc"

static void require(bool condition, const char *message)
{
    checks++;
    if (!condition) {
        fprintf(stderr, "FAIL %s\n", message);
        exit(1);
    }
}

static void reset(void)
{
    for (unsigned int offset = 0; offset < sizeof(original_memory); offset++)
        original_memory[offset] = offset * 37;
    put_unaligned_le32(0x37847857, original_memory);
    for (unsigned int group = 0; group < SCP_SENSOR_GROUPS; group++)
        put_unaligned_le32(group ? group + 2 : 1, original_memory + 4 + group * SCP_SENSOR_GROUP_SIZE);
    put_unaligned_le32(6, original_memory + 8);
    put_unaligned_le32(4, original_memory + 180);
    put_unaligned_le32(2, original_memory + 352);
    memset(private_memory, 0xA5, sizeof(private_memory));
    put_unaligned_le32(SCP_SENSOR_CONFIG_BASE, sram_memory + SCP_SENSOR_INFO_OFFSET);
    put_unaligned_le32(SCP_SENSOR_CONFIG_BASE, stage_memory + SCP_SENSOR_INFO_OFFSET);
    sensor_policy_ready = corrupt_private = corrupt_original = drop_pointer = false;
    allocations = fail_allocation = header_writes = 0;
}

int main(void)
{
    unsigned char backup[sizeof(original_memory)];
    const char *rejected[] = {"", "xandroidboot.serialno=PECM30TEST000001",
        "androidboot.serialno=PECM30TEST000001x", "androidboot.serialno=PECM30OTHER00002",
        "androidboot.serialno=PECM30TEST000001 oplusboot.serialno=other"};
    for (unsigned int index = 0; index < ARRAY_SIZE(rejected); index++)
        require(!sensor_policy_identity(rejected[index]), "exact nonconflicting serial tokens required");
    require(sensor_policy_identity("\tandroidboot.serialno=PECM30TEST000001\n"), "whitespace-separated exact identity accepted");
    require(sensor_policy_identity("oplusboot.serialno=PECM30TEST000001"), "OPLUS serial accepted");

    reset();
    memcpy(backup, original_memory, sizeof(backup));
    require(scp_apply_ap_imu_policy() == 0 && sensor_policy_ready, "AP IMU policy verified");
    require(!memcmp(original_memory, backup, sizeof(backup)), "original sensor configuration never modified");
    put_unaligned_le32(0, backup + 4);
    require(!memcmp(private_memory, backup, SCP_SENSOR_CONFIG_SIZE), "private copy changes only the absent IMU group ID");
    require(readl(sram_memory + SCP_SENSOR_INFO_OFFSET) == SCP_AP_SENSOR_CONFIG_BASE &&
            readl(stage_memory + SCP_SENSOR_INFO_OFFSET) == SCP_AP_SENSOR_CONFIG_BASE,
            "both runtime headers point to the private copy");
    require(header_writes == 2, "only the two allowed header words written");

    for (unsigned int offset = 0; offset < 5; offset++) {
        reset();
        unsigned int locations[] = {0, 4, 8, 180, 352};
        original_memory[locations[offset]] ^= 1;
        require(scp_apply_ap_imu_policy() == -EINVAL && !sensor_policy_ready && !header_writes,
                "unknown source schema cannot change headers");
    }
    reset();
    put_unaligned_le32(1, original_memory + 4 + SCP_SENSOR_GROUP_SIZE);
    require(scp_apply_ap_imu_policy() == -EINVAL && !header_writes, "duplicate IMU groups refused");

    for (unsigned int failed = 1; failed <= 2; failed++) {
        reset();
        fail_allocation = failed;
        require(scp_apply_ap_imu_policy() == -ENOMEM && !header_writes && !sensor_policy_ready,
                "allocation failure leaves boot pointer unchanged");
    }
    reset();
    corrupt_private = true;
    require(scp_apply_ap_imu_policy() == -EIO && !header_writes && !sensor_policy_ready,
            "private readback must match every word");
    reset();
    corrupt_original = true;
    require(scp_apply_ap_imu_policy() == -EIO && !header_writes && !sensor_policy_ready,
            "concurrent source mutation refuses the handoff");
    reset();
    drop_pointer = true;
    require(scp_apply_ap_imu_policy() == -EIO && !sensor_policy_ready && header_writes == 4,
            "failed pointer readback rolls both headers back");
    require(readl(sram_memory + SCP_SENSOR_INFO_OFFSET) == SCP_SENSOR_CONFIG_BASE &&
            readl(stage_memory + SCP_SENSOR_INFO_OFFSET) == SCP_SENSOR_CONFIG_BASE,
            "rollback keeps original boot configuration");
    printf("PASS SCP AP-IMU ownership: %u actual-C checks\n", checks);
    return 0;
}
