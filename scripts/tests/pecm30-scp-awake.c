#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
typedef int64_t ktime_t;
#define WRITE_ONCE(target, value) ((target) = (value))
#define READ_ONCE(target) (target)
#define smp_wmb() do { } while (0)
#define BIT(bit) (1U << (bit))
#define SCP_INFRA_IRQ_SET 0xb14
#define SCP_INFRA_IRQ_CLEAR 0xb18
#define SCP_MBOX1_APCCCI_SEND_OFFSET 0
#define SCP_MBOX1_APCCCI_SEND_PIN 0
#define SCP_MBOX1_APCCCI_RECV_OFFSET 18
#define SCP_MBOX1_APCCCI_RECV_PIN 9
#define SCP_MBOX1_READY_PIN 15
#define SCP_CCCI_OP_SHM_INIT 2
#define SCP_CCCI_OP_MD_STATE 1
#define SCP_CCCI_STATE_RBREADY 2
#define pr_info(...) do { } while (0)
#define wmb() do { } while (0)

static unsigned char infra_memory[0x1000], mailbox_memory[0x200];
static void *scpsys = infra_memory;
static void *mbox1 = mailbox_memory;
static void *mbox1_set = mailbox_memory + 0x100;
static void *mbox1_clr = mailbox_memory + 0x10c;
static bool skip_awake;
static bool shm_init_ok, md_state_ok;
static bool async_shm, shm_init_pending, shm_tx_consumed;
static int shm_init_error;
static unsigned int shm_init_elapsed_ms;
static ktime_t fake_time, reply_time, shm_started, shm_deadline;
static bool send, enable_scp_clk, enable_sram, force_clk_enable, release_core;
static bool assert_reset, reboot_flag, reload_loader, preload_firmware, send_md_state, dump_tbuf;
static int smc_req, reboot_value;
static unsigned int observe_ms;
static bool clear_ccism, ack_reply, clear_mbox_irq;
static unsigned int recv_timeout_ms, send_delay_ms;
static unsigned long ccism_base = 0x8e0bd000;
static unsigned char shared_memory[0x8000];
static void *ccism = shared_memory;
static unsigned int shared_clears, incoming_pending, reply_pins, acknowledged_pins;
static bool shm_mode, race_after_lock;
static unsigned int md_state = 1;
static unsigned int requests[4], clears[4], request_count, clear_count;
static unsigned int request, handshake_reads, delayed_reads, delay_calls;
static bool bad_magic, unlock_bad_magic, missing_ack, mailbox_busy, mailbox_pending;
static bool mailbox_written, transmit_stuck;
static unsigned int mailbox_reads;
static unsigned int transmit_count;
static bool ack_stuck;
static unsigned int checks;

struct work_struct { int unused; };
struct delayed_work { bool queued, disabled; };
static struct delayed_work shm_work;
static ktime_t ktime_get(void) { return fake_time; }
static ktime_t ktime_add_ms(ktime_t start, unsigned int delay) { return start + delay; }
static int64_t ktime_ms_delta(ktime_t end, ktime_t start) { return end - start; }
static int ktime_compare(ktime_t first, ktime_t second) { return (first > second) - (first < second); }
static unsigned int msecs_to_jiffies(unsigned int delay) { return delay; }
static void schedule_delayed_work(struct delayed_work *work, unsigned int delay)
{
    (void)delay;
    work->queued = !work->disabled;
}
static void disable_delayed_work_sync(struct delayed_work *work)
{
    work->disabled = true;
    work->queued = false;
}

struct ccci_ipi_msg {
    uint16_t md_id;
    uint16_t op_id;
    u32 data[1];
} __attribute__((packed));
static struct ccci_ipi_msg shm_request;

static void udelay(unsigned int delay)
{
    (void)delay;
    delay_calls++;
}

static void msleep(unsigned int delay)
{
    fake_time += delay;
}

static void memcpy_toio(void *destination, const void *source, size_t length)
{
    memcpy(destination, source, length);
}

static void memcpy_fromio(void *destination, const void *source, size_t length)
{
    memcpy(destination, source, length);
}

static void memset_io(void *destination, int value, size_t length)
{
    shared_clears++;
    memset(destination, value, length);
}

static void writel_relaxed(u32 value, void *address)
{
    if (address == infra_memory + SCP_INFRA_IRQ_SET) {
        requests[request_count++] = value;
        request = value;
        handshake_reads = 0;
    } else if (address == infra_memory + SCP_INFRA_IRQ_CLEAR) {
        clears[clear_count++] = value;
    } else if (address == mbox1_set) {
        mailbox_written = true;
        transmit_count++;
    } else if (address == mbox1_clr) {
        if (ack_stuck)
            return;
        acknowledged_pins |= value;
        incoming_pending &= ~value;
        reply_pins &= ~value;
    } else {
        abort();
    }
}

static u32 readl_relaxed(void *address)
{
    if (address == infra_memory + SCP_INFRA_IRQ_SET) {
        if (bad_magic || (unlock_bad_magic && request == 0xa2))
            return 0;
        if (missing_ack || handshake_reads++ < delayed_reads)
            return request;
        return 0xa0;
    }
    if (address == mbox1_clr) {
        if (mailbox_pending || (race_after_lock && request_count && !mailbox_written))
            return BIT(9);
        if (shm_mode)
            return incoming_pending | (mailbox_written && fake_time >= reply_time ? reply_pins : 0);
        return 0;
    }
    if (address == mbox1_set) {
        if (mailbox_busy || (mailbox_written && (transmit_stuck || mailbox_reads++ < 2)))
            return 1;
        return 0;
    }
    abort();
}

#include "actual-functions.inc"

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
    memset(infra_memory, 0, sizeof(infra_memory));
    memset(mailbox_memory, 0, sizeof(mailbox_memory));
    memset(requests, 0, sizeof(requests));
    memset(clears, 0, sizeof(clears));
    request_count = clear_count = request = handshake_reads = delayed_reads = delay_calls = 0;
    mailbox_reads = 0;
    transmit_count = 0;
    ack_stuck = false;
    async_shm = shm_init_pending = shm_tx_consumed = false;
    shm_init_error = shm_init_elapsed_ms = 0;
    fake_time = reply_time = shm_started = shm_deadline = 0;
    shm_work.queued = shm_work.disabled = false;
    send = true;
    smc_req = reboot_value = -1;
    enable_scp_clk = enable_sram = force_clk_enable = release_core = false;
    assert_reset = reboot_flag = reload_loader = preload_firmware = send_md_state = dump_tbuf = false;
    observe_ms = 0;
    bad_magic = unlock_bad_magic = missing_ack = mailbox_busy = mailbox_pending = false;
    mailbox_written = transmit_stuck = skip_awake = false;
    shm_init_ok = md_state_ok = shm_mode = race_after_lock = false;
    clear_ccism = ack_reply = clear_mbox_irq = true;
    shared_clears = incoming_pending = acknowledged_pins = send_delay_ms = 0;
    recv_timeout_ms = 40;
    reply_pins = BIT(9);
    memset(shared_memory, 0x5a, sizeof(shared_memory));
}

static void prepare_shm_reply(unsigned int modem, unsigned int operation, u32 value)
{
    struct ccci_ipi_msg reply = {
        .md_id = modem,
        .op_id = operation,
        .data = { value },
    };

    shm_mode = true;
    memcpy(mailbox_memory + 18 * 4, &reply, sizeof(reply));
}

int main(void)
{
    struct ccci_ipi_msg payload;

    reset();
    require(awake_lock() == 0, "lock ACK success");
    require(requests[0] == 0xa1 && clears[0] == 0xa1, "lock token and cleanup");
    require(awake_unlock() == 0, "unlock ACK success");
    require(requests[1] == 0xa2 && clears[1] == 0xa2, "unlock uses A2, not A1");

    reset();
    delayed_reads = 3;
    require(awake_lock() == 0 && delay_calls == 3, "wait for ACK to clear");

    reset();
    bad_magic = true;
    require(awake_lock() == -EPROTO, "invalid status is not ACK");
    require(clear_count == 1 && clears[0] == 0xa1, "invalid status still clears own request");

    reset();
    missing_ack = true;
    require(awake_unlock() == -ETIMEDOUT && delay_calls == 100000, "bounded unlock timeout");
    require(clear_count == 1 && clears[0] == 0xa2, "timeout clears A2 request");

    reset();
    require(send_md_state_msg() == 0, "state transmitted and consumed");
    require(md_state_ok, "MD_STATE exposes verified success");
    memcpy(&payload, mailbox_memory, sizeof(payload));
    require(payload.md_id == 0 && payload.op_id == 1 && payload.data[0] == 1,
            "BOOTING payload, not fabricated READY");
    require(request_count == 2 && requests[0] == 0xa1 && requests[1] == 0xa2,
            "state sender balances awake lock and unlock");

    reset();
    mailbox_pending = true;
    require(send_md_state_msg() == -EBUSY && !mailbox_written && !request_count,
            "does not discard another pending reply");

    reset();
    mailbox_busy = true;
    require(send_md_state_msg() == -EBUSY && !mailbox_written && !request_count,
            "does not overwrite another outgoing request");

    reset();
    bad_magic = true;
    require(send_md_state_msg() == -EPROTO && !mailbox_written,
            "does not send after failed awake acquisition");
    require(!md_state_ok, "failed MD_STATE is not marked successful");

    reset();
    transmit_stuck = true;
    require(send_md_state_msg() == -ETIMEDOUT, "unconsumed transmit is not success");
    require(request_count == 2 && requests[1] == 0xa2, "transmit timeout still unlocks");

    reset();
    unlock_bad_magic = true;
    require(send_md_state_msg() == -EPROTO, "unlock error propagates after consumed transmit");

    reset();
    skip_awake = true;
    require(send_md_state_msg() == 0 && mailbox_written && !request_count,
            "skip-awake path does not secretly acquire another lock");

    reset();
    race_after_lock = true;
    require(send_md_state_msg() == -EBUSY && !mailbox_written && requests[1] == 0xa2,
            "MD_STATE rechecks mailbox ownership after acquiring awake");

    reset();
    prepare_shm_reply(0, 0, 2);
    require(send_shm_init() == 0 && shm_init_ok, "SHM_INIT accepts consumed TX plus real RBREADY");
    memcpy(&payload, mailbox_memory, sizeof(payload));
    require(payload.md_id == 0 && payload.op_id == 2 && payload.data[0] == ccism_base,
            "SHM_INIT payload uses the fixed shared-memory base");
    require(request_count == 2 && requests[0] == 0xa1 && requests[1] == 0xa2,
            "SHM_INIT balances lock and unlock internally");
    require(acknowledged_pins == BIT(9), "SHM_INIT acknowledges only its own reply");
    require(shared_clears == 1 && shared_memory[0] == 0, "SHM_INIT clears requested shared window");

    reset();
    prepare_shm_reply(0, 0, 2);
    incoming_pending = BIT(1);
    require(send_shm_init() == -EBUSY && !mailbox_written && !request_count && !shared_clears,
            "stale incoming message is preserved without touching shared memory");

    reset();
    prepare_shm_reply(0, 0, 2);
    mailbox_busy = true;
    require(send_shm_init() == -EBUSY && !mailbox_written && !shared_clears,
            "SHM_INIT cannot overwrite an outgoing request");

    reset();
    prepare_shm_reply(0, 0, 2);
    bad_magic = true;
    require(send_shm_init() == -EPROTO && !mailbox_written && !shared_clears,
            "failed awake acquisition prevents SHM writes");

    reset();
    prepare_shm_reply(0, 0, 2);
    incoming_pending = BIT(15);
    require(send_shm_init() == 0 && acknowledged_pins == (BIT(15) | BIT(9)),
            "only the known startup-ready pin may be cleared before sending");

    reset();
    prepare_shm_reply(0, 0, 2);
    reply_pins = BIT(2);
    require(send_shm_init() == -ETIMEDOUT && !shm_init_ok && !acknowledged_pins,
            "unrelated reply pin cannot fabricate RBREADY success");
    require(request_count == 2 && requests[1] == 0xa2, "SHM timeout releases awake");

    for (unsigned int field = 0; field < 3; field++) {
        reset();
        prepare_shm_reply(field == 0, field == 1, field == 2 ? 1 : 2);
        require(send_shm_init() == -EPROTO && !shm_init_ok && !acknowledged_pins,
                "RBREADY validates modem, operation and value before acknowledgment");
    }

    reset();
    prepare_shm_reply(0, 0, 2);
    reply_pins |= BIT(2);
    require(send_shm_init() == 0 && acknowledged_pins == BIT(9) && reply_pins == BIT(2),
            "concurrent unrelated notification is not discarded");

    reset();
    prepare_shm_reply(0, 0, 2);
    transmit_stuck = true;
    require(send_shm_init() == -ETIMEDOUT && !shm_init_ok && !acknowledged_pins,
            "RBREADY cannot hide an unconsumed SHM_INIT transmit");

    reset();
    prepare_shm_reply(0, 0, 2);
    reply_pins = 0;
    require(send_shm_init() == -ETIMEDOUT && !shm_init_ok,
            "missing RBREADY has a bounded timeout");

    reset();
    prepare_shm_reply(0, 0, 2);
    unlock_bad_magic = true;
    require(send_shm_init() == -EPROTO && !shm_init_ok,
            "SHM unlock failure is not marked successful");

    reset();
    prepare_shm_reply(0, 0, 2);
    skip_awake = true;
    require(send_shm_init() == 0 && !request_count && !clear_count,
            "SHM skip-awake never secretly takes a lock");

    reset();
    prepare_shm_reply(0, 0, 2);
    clear_ccism = false;
    require(send_shm_init() == 0 && !shared_clears && shared_memory[0] == 0x5a,
            "keep-shared-memory mode really preserves the window");

    for (unsigned int timeout = 0; timeout < 2; timeout++) {
        reset();
        prepare_shm_reply(0, 0, 2);
        recv_timeout_ms = timeout ? 600001 : 0;
        require(send_shm_init() == -EINVAL && !mailbox_written && !request_count,
                "invalid SHM deadline is rejected before I/O");
    }

    reset();
    prepare_shm_reply(0, 0, 2);
    race_after_lock = true;
    require(send_shm_init() == -EBUSY && !mailbox_written && !shared_clears && requests[1] == 0xa2,
            "SHM_INIT rechecks ownership and unlocks without destroying shared memory");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    recv_timeout_ms = 600000;
    reply_time = 300000;
    require(validate_async_shm() == 0 && send_shm_init() == 0, "explicit asynchronous send starts once");
    require(shm_init_pending && !shm_init_ok && shm_init_error == -EINPROGRESS && shm_tx_consumed,
            "consumed TX is pending, never premature success");
    require(request_count == 2 && requests[1] == 0xa2 && !acknowledged_pins,
            "awake released before waiting for delayed reply");
    shm_receive_work(NULL);
    require(shm_work.queued && shm_init_pending, "absent reply reschedules short worker");
    fake_time = 300000;
    reply_pins |= BIT(4);
    shm_receive_work(NULL);
    require(!shm_init_pending && shm_init_ok && shm_init_error == 0 && shm_init_elapsed_ms == 300000,
            "genuine five-minute-late reply completes the original request");
    require(transmit_count == 1 && shared_clears == 1 && request_count == 2,
            "late reception never retransmits, clears shared memory or reacquires awake");
    require(acknowledged_pins == BIT(9) && reply_pins == BIT(4), "late ACK preserves unrelated pin");

    for (unsigned int field = 0; field < 3; field++) {
        reset();
        prepare_shm_reply(field == 0, field == 1, field == 2 ? 1 : 2);
        async_shm = true;
        require(send_shm_init() == 0, "bad asynchronous reply not prematurely accepted by init");
        shm_receive_work(NULL);
        require(!shm_init_pending && !shm_init_ok && shm_init_error == -EPROTO && !acknowledged_pins,
                "invalid delayed payload fails without ACK");
    }

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = transmit_stuck = true;
    recv_timeout_ms = 600000;
    require(send_shm_init() == -ETIMEDOUT && !shm_work.queued && !shm_tx_consumed && !shm_init_ok,
            "unconsumed request fails before async worker starts");
    require(fake_time == 2000 && requests[1] == 0xa2 && transmit_count == 1,
            "TX consumption window and awake hold bounded to two seconds");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    require(send_shm_init() == 0, "start before changed ownership");
    mailbox_memory[4] ^= 1;
    shm_receive_work(NULL);
    require(shm_init_error == -EPROTO && !shm_init_pending && !acknowledged_pins,
            "changed original request cannot match delayed reply");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    require(send_shm_init() == 0, "start before new TX ownership");
    mailbox_busy = true;
    shm_receive_work(NULL);
    require(shm_init_error == -EBUSY && !shm_init_ok && !acknowledged_pins,
            "new TX owner cannot be mistaken for original consumed request");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    require(send_shm_init() == 0, "start before deadline");
    fake_time = 41;
    shm_receive_work(NULL);
    require(shm_init_error == -ETIMEDOUT && !shm_init_pending && !acknowledged_pins,
            "absolute deadline rejects even a late valid reply without ACK");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    require(send_shm_init() == 0, "start before cancellation");
    shm_receive_cancel();
    require(!shm_work.queued && shm_work.disabled && !shm_init_pending &&
            !shm_init_ok && shm_init_error == -ECANCELED && !acknowledged_pins,
            "unload drains and disables receiver without consuming delayed reply");
    schedule_delayed_work(&shm_work, 0);
    require(!shm_work.queued, "disabled work cannot requeue across unmap");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = true;
    require(send_shm_init() == 0, "start before failed ACK");
    ack_stuck = true;
    shm_receive_work(NULL);
    require(shm_init_error == -EIO && !shm_init_ok, "ACK must read back cleared");

    reset();
    prepare_shm_reply(0, 0, 2);
    async_shm = unlock_bad_magic = true;
    require(send_shm_init() == -EPROTO && !shm_work.queued && !shm_init_ok,
            "async unlock failure cannot leave background receiver running");

    bool *conflicts[] = { &skip_awake, &enable_scp_clk, &enable_sram, &force_clk_enable,
        &release_core, &assert_reset, &reboot_flag, &reload_loader, &preload_firmware,
        &send_md_state, &dump_tbuf };
    for (unsigned int index = 0; index < sizeof(conflicts) / sizeof(conflicts[0]); index++) {
        reset();
        async_shm = true;
        *conflicts[index] = true;
        require(validate_async_shm() == -EINVAL && !transmit_count,
                "async mode rejects conflicting effects before I/O");
    }
    reset();
    async_shm = true;
    send = false;
    require(validate_async_shm() == -EINVAL, "async mode requires explicit send");
    send = true;
    ack_reply = false;
    require(validate_async_shm() == -EINVAL, "async mode requires verified ACK");
    ack_reply = true;
    clear_mbox_irq = false;
    require(validate_async_shm() == -EINVAL, "async mode cannot skip ACK clearing");
    clear_mbox_irq = true;
    smc_req = 0;
    require(validate_async_shm() == -EINVAL, "async mode rejects resource SMC");
    smc_req = -1;
    reboot_value = 0;
    require(validate_async_shm() == -EINVAL, "async mode rejects reboot value");
    reboot_value = -1;
    observe_ms = 1;
    require(validate_async_shm() == -EINVAL, "async mode rejects observe-side ACK");
    printf("PASS actual SCP handshake/SHM/state sender: %u checks\n", checks);
    return 0;
}
