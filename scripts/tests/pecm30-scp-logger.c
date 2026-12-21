#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef uint32_t u32;
typedef uint8_t u8;
typedef int irqreturn_t;
struct file { int unused; };
#define __user
#define BIT(index) (1U << (index))
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define GFP_KERNEL 0
#define ERESTARTSYS 512
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define IRQ_WAKE_THREAD 2
#define READ_ONCE(value) (value)
#define WRITE_ONCE(target, value) ((target) = (value))
#define min_t(type, left, right) ((type)(left) < (type)(right) ? (type)(left) : (type)(right))
#define wmb() do { } while (0)
#define pr_err(...) do { } while (0)
#define readl_poll_timeout(address, value, condition, delay, timeout) ({ \
    int poll_result = -ETIMEDOUT; \
    for (unsigned int attempt = 0; attempt < 4; attempt++) { \
        (value) = readl(address); \
        if (condition) { poll_result = 0; break; } \
    } \
    poll_result; \
})

static u8 tcm_memory[0xc0000], infra_memory[0x1000], cfg_memory[0x1000], core_memory[0x1000];
static u8 logger_memory[0x180000], mailbox_memory[5][0x200];
static void *tcm = tcm_memory, *infra = infra_memory, *cfg = cfg_memory, *logger = logger_memory;
static void *core = core_memory;
static void *mailboxes[5] = {mailbox_memory[0], mailbox_memory[1], mailbox_memory[2],
                            mailbox_memory[3], mailbox_memory[4]};
static int logger_mutex, last_error;
static int logger_ready;
static bool initialized, init_consumed, resumed, irq_disabled, awake_stuck, tx_stuck, init_stuck;
static bool enable_stuck;
static bool corrupt_control, drop_pointer, allocation_failed, user_copy_failed;
static unsigned int checks, tx_writes, rx_writes, spm_writes, pointer_writes;
static unsigned int irq_events, wakeups, unexpected, disabled_count;
static u32 first_reply[6];

static u32 plain_read(const void *address)
{
    u32 value;
    memcpy(&value, address, sizeof(value));
    return value;
}

static void plain_write(u32 value, void *address) { memcpy(address, &value, sizeof(value)); }

static u32 readl(const void *address)
{
    if (address == mailbox_memory[3] + 0x100 && tx_writes && !tx_stuck) {
        plain_write(0, mailbox_memory[3] + 0x100);
        if (plain_read(mailbox_memory[3] + 24) == 0x4c4f4701 && !init_stuck)
            plain_write(1, tcm_memory + 0xb9c24);
        if (plain_read(mailbox_memory[3] + 24) == 0x4c4f4702 && !enable_stuck)
            plain_write(plain_read(mailbox_memory[3] + 28) == 0x103 ? 3 : 0,
                        tcm_memory + 0xb9c10);
    }
    return plain_read(address);
}

static void writel(u32 value, void *address)
{
    if (address == infra_memory + 0xb14) {
        plain_write(awake_stuck ? value : 0xa0, address);
    } else if (address == infra_memory + 0xb18) {
        plain_write(value, address);
    } else if (address == tcm_memory + 0xb9c08) {
        pointer_writes++;
        if (!drop_pointer)
            plain_write(value, address);
    } else if (address == mailbox_memory[3] + 0x10c) {
        if (value != BIT(12))
            abort();
        rx_writes++;
        plain_write(plain_read(address) & ~value, address);
    } else if (address == mailbox_memory[3] + 0x100) {
        if (value != BIT(3))
            abort();
        tx_writes++;
        if (tx_writes == 1)
            memcpy(first_reply, mailbox_memory[3] + 24, sizeof(first_reply));
        plain_write(value, address);
    } else if (address == cfg_memory + 0x94) {
        if (value != 1)
            abort();
        spm_writes++;
        plain_write(value, address);
    } else if (address == logger_memory + 8 || address == logger_memory + 24) {
        plain_write(value, address);
    } else {
        abort();
    }
}

static void memcpy_toio(void *destination, const void *source, size_t count)
{
    if (!((destination == logger_memory && count == 32) ||
          (destination == mailbox_memory[3] + 24 && count == 24)))
        abort();
    memcpy(destination, source, count);
    if (corrupt_control && destination == logger_memory)
        logger_memory[0] ^= 1;
}

static void memcpy_fromio(void *destination, const void *source, size_t count)
{
    memcpy(destination, source, count);
}

static void udelay(unsigned int delay) { (void)delay; }
static void usleep_range(unsigned int lower, unsigned int upper) { (void)lower; (void)upper; }
static void disable_irq_nosync(int irq) { (void)irq; disabled_count++; }
static void mutex_lock(int *mutex) { (void)mutex; }
static int mutex_lock_interruptible(int *mutex) { (void)mutex; return 0; }
static void mutex_unlock(int *mutex) { (void)mutex; }
static void complete_all(int *completion) { (*completion)++; }
static void *kmalloc(size_t size, int flags) { (void)flags; return allocation_failed ? NULL : malloc(size); }
static void kfree(void *memory) { free(memory); }
static int copy_to_user(void *destination, const void *source, size_t size)
{
    if (user_copy_failed)
        return 1;
    memcpy(destination, source, size);
    return 0;
}

#include "actual-logger.inc"

static void require(bool condition, const char *message)
{
    checks++;
    if (!condition) {
        fprintf(stderr, "FAIL: %s\n", message);
        exit(1);
    }
}

static void reset(void)
{
    u32 metadata[] = {LOGGER_INIT, LOGGER_TCM_POINTER, 0xb9008, 0xb9004, 0xb9000, 0xc00};
    memset(tcm_memory, 0, sizeof(tcm_memory));
    plain_write(0x8f000000, core_memory + 0x44);
    plain_write(0x300000, core_memory + 0x48);
    plain_write(0x9f000000, tcm_memory + 0x7a810);
    plain_write(0x9f300000, tcm_memory + 0x7a814);
    memset(logger_memory, 0, sizeof(logger_memory));
    memset(mailbox_memory, 0, sizeof(mailbox_memory));
    memset(cfg_memory, 0, sizeof(cfg_memory));
    memcpy(mailbox_memory[3] + LOGGER_RX_OFFSET, metadata, sizeof(metadata));
    plain_write(LOGGER_RX_PIN, mailbox_memory[3] + 0x10c);
    initialized = init_consumed = resumed = irq_disabled = awake_stuck = tx_stuck = init_stuck = false;
    enable_stuck = false;
    corrupt_control = drop_pointer = allocation_failed = user_copy_failed = false;
    last_error = 0;
    logger_ready = 0;
    tx_writes = rx_writes = spm_writes = pointer_writes = 0;
    irq_events = wakeups = unexpected = disabled_count = 0;
}

int main(void)
{
    reset();
    plain_write(0xa7d00000, tcm_memory + 0x7a810);
    require(logger_initialize() == -ERANGE && !tx_writes && !rx_writes && !pointer_writes,
            "actual shared MPU mismatch refuses INIT before any protocol writes");
    reset();
    require(logger_initialize() == 0 && initialized && init_consumed, "real INIT transaction succeeds");
    require(tx_writes == 2 && rx_writes == 1 && pointer_writes == 1,
            "one INIT reply, one enable, one own-pin ACK and one pointer update");
    require(plain_read(tcm_memory + LOGGER_TCM_POINTER) == LOGGER_BASE, "bound reserved physical pool");
    require(first_reply[0] == LOGGER_INIT && first_reply[2] == LOGGER_RESERVE_SIZE,
            "reply advertises the real pool size");
    require(plain_read(tcm_memory + LOGGER_TCM_FLAGS) == 3 &&
            plain_read(mailbox_memory[3] + LOGGER_TX_OFFSET + 4) == 0x103,
            "vendor ENABLE activates logging and DRAM use, not only AP header");
    require(plain_read(logger_memory + 8) == 1 && plain_read(logger_memory + 28) == 0,
            "enable is published without fake producer progress");

    reset();
    require(logger_irq(123, NULL) == IRQ_WAKE_THREAD, "initial INIT is received through the real IRQ path");
    logger_irq_thread(123, NULL);
    require(initialized && init_consumed && irq_events == 1 && logger_ready == 1 && !last_error,
            "initial IRQ completion requires the full protocol transaction");

    for (unsigned int index = 0; index < 6; index++) {
        reset();
        mailbox_memory[3][LOGGER_RX_OFFSET + index * 4] ^= 1;
        require(logger_initialize() == -EPROTO && !tx_writes && !rx_writes && !pointer_writes,
                "unknown fixed firmware metadata has no side effects");
    }
    reset();
    plain_write(LOGGER_RX_PIN | BIT(7), mailbox_memory[3] + 0x10c);
    require(logger_initialize() == -EBUSY && !rx_writes && !pointer_writes,
            "mixed pending mailbox state is not bulk acknowledged");
    reset();
    plain_write(BIT(0), mailbox_memory[3] + 0x100);
    require(logger_initialize() == -EBUSY && !pointer_writes, "another transmitter prevents writes");
    reset();
    plain_write(LOGGER_BASE, tcm_memory + LOGGER_TCM_POINTER);
    require(logger_initialize() == -EALREADY && !pointer_writes, "existing logger is never reinitialized");
    reset();
    awake_stuck = true;
    require(logger_initialize() == -ETIMEDOUT && !rx_writes && !pointer_writes,
            "awake timeout cannot publish a buffer");
    reset();
    corrupt_control = true;
    require(logger_initialize() == -EIO && !rx_writes && !pointer_writes,
            "all header words must read back before binding");
    reset();
    drop_pointer = true;
    require(logger_initialize() == -EIO && !rx_writes && !tx_writes,
            "pointer readback failure keeps INIT pending");
    reset();
    tx_stuck = true;
    require(logger_initialize() == -ETIMEDOUT && !initialized && !init_consumed,
            "unconsumed TX is not readiness");
    reset();
    init_stuck = true;
    require(logger_initialize() == -ETIMEDOUT && !initialized,
            "TX consumption alone does not prove firmware configured the logger");
    reset();
    enable_stuck = true;
    require(logger_initialize() == -ETIMEDOUT && !initialized &&
            plain_read(logger_memory + 8) == 0,
            "TX consumption without actual enable flags is not logging readiness");
    reset();
    require(logger_initialize() == 0, "resume fixture initialized");
    plain_write(0, logger_memory + 8);
    plain_write(0, tcm_memory + LOGGER_TCM_FLAGS);
    plain_write(7, logger_memory + 24);
    plain_write(11, logger_memory + 28);
    initialized = init_consumed = false;
    tx_writes = rx_writes = pointer_writes = 0;
    require(logger_resume() == 0 && initialized && resumed && !init_consumed,
            "explicit late resume never pretends to consume another INIT");
    require(tx_writes == 1 && !rx_writes && !pointer_writes &&
            plain_read(logger_memory + 24) == 7 && plain_read(logger_memory + 28) == 11,
            "resume sends only ENABLE and preserves producer and consumer cursors");
    reset();
    require(logger_resume() == -EBUSY && !tx_writes && !pointer_writes,
            "resume cannot attach to an unconfigured or pending producer");
    reset();
    plain_write(BIT(4), mailbox_memory[1] + 0x10c);
    require(logger_initialize() == 0 && !spm_writes &&
            plain_read(mailbox_memory[1] + 0x10c) == BIT(4), "other-mailbox pending prevents global SPM clear");

    reset();
    initialized = true;
    plain_write(LOGGER_WAKEUP, mailbox_memory[3] + LOGGER_RX_OFFSET);
    plain_write(1, mailbox_memory[3] + LOGGER_RX_OFFSET + 4);
    require(logger_irq(123, NULL) == IRQ_WAKE_THREAD && !disabled_count, "own IRQ dispatches to thread");
    logger_irq_thread(123, NULL);
    require(wakeups == 1 && irq_events == 1 && rx_writes == 1 && !last_error,
            "persistent wakeup notification consumed only once");
    reset();
    plain_write(BIT(7), mailbox_memory[3] + 0x10c);
    require(logger_irq(123, NULL) == IRQ_HANDLED && disabled_count == 1 && unexpected == BIT(7),
            "unknown IRQ masks delivery without clearing its evidence");
    require(plain_read(mailbox_memory[3] + 0x10c) == BIT(7) && !rx_writes,
            "foreign IRQ payload stays pending");
    reset();
    initialized = true;
    logger_irq_thread(123, NULL);
    require(last_error == -EPROTO && disabled_count == 1 && !rx_writes,
            "unexpected second INIT is not replayed into a running producer");

    reset();
    require(logger_initialize() == 0, "read fixture initialized");
    char output[32] = {0};
    memcpy(logger_memory + 32, "abcdef", 6);
    plain_write(6, logger_memory + 28);
    require(logger_read(NULL, output, 3, NULL) == 3 && !memcmp(output, "abc", 3) &&
            plain_read(logger_memory + 24) == 3, "read advances only AP-owned cursor");
    user_copy_failed = true;
    require(logger_read(NULL, output, 3, NULL) == -EFAULT && plain_read(logger_memory + 24) == 3,
            "copy fault does not discard producer data");
    user_copy_failed = false;
    allocation_failed = true;
    require(logger_read(NULL, output, 3, NULL) == -ENOMEM && plain_read(logger_memory + 24) == 3,
            "allocation failure does not move the cursor");
    allocation_failed = false;
    plain_write(LOGGER_BUFFER_SIZE - 2, logger_memory + 24);
    plain_write(2, logger_memory + 28);
    memcpy(logger_memory + 32 + LOGGER_BUFFER_SIZE - 2, "xy", 2);
    memcpy(logger_memory + 32, "za", 2);
    require(logger_read(NULL, output, 8, NULL) == 4 && !memcmp(output, "xyza", 4) &&
            plain_read(logger_memory + 24) == 2, "ring wrap is bounded and byte-correct");
    require(logger_read(NULL, output, 8, NULL) == -EAGAIN, "empty ring is not stale log data");
    plain_write(LOGGER_BUFFER_SIZE, logger_memory + 28);
    require(logger_read(NULL, output, 8, NULL) == -EPROTO && plain_read(logger_memory + 24) == 2,
            "out-of-range producer cursor cannot escape the reserved pool");
    require(target_identity("androidboot.serialno=PECM30TEST000001") &&
            !target_identity("androidboot.serialno=PECM30TEST000001 oplusboot.serialno=wrong"),
            "fixed nonconflicting target identity required");
    printf("PASS SCP logger: %u actual-C checks\n", checks);
    return 0;
}
