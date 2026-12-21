#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
#define __iomem
#define __packed __attribute__((packed))
#define BUILD_BUG_ON(condition) _Static_assert(!(condition), #condition)
#define pr_info(...) ((void) 0)
#define wmb() ((void) 0)
#define memcpy_toio memcpy
#define memset_io memset

static u8 md_feature_bytes[64];
static unsigned int runtime_bytes;
static u32 runtime_crc;
static int runtime_map_ret;
static bool ccism_scp_supported;
static unsigned int map_calls, payload_calls[64], ccism_messages;
static bool fail_map;
static u8 memory[4096];
static unsigned int sys_init, ccism_off, control_ack_seen, sys_done_force, ccism_done;
static bool ccism_hs2_seen, ccism_init_sent, ccism_done_sent;
static bool real_fixture;
static u8 real_payload[64][64];
static unsigned int real_lengths[64];

static void *ioremap(unsigned long address, unsigned int length)
{
    assert(length <= sizeof(memory));
    map_calls++;
    return fail_map ? NULL : memory;
}

static void iounmap(void *address) {}

static u32 readl(void *address)
{
    u32 value;

    memcpy(&value, address, sizeof(value));
    return value;
}

static unsigned int runtime_feature_data(u8 id, u32 *data)
{
    payload_calls[id]++;
    if (real_fixture) {
        memcpy(data, real_payload[id], real_lengths[id]);
        return real_lengths[id];
    }
    data[0] = id;
    return id == 14 ? 8 : 4;
}

static int q0_send_msg(void *ccif, u32 message, u32 value)
{
    ccism_messages++;
    return 0;
}

#include "stock-actual.inc"

static void reset(void)
{
    memset(memory, 0xa5, sizeof(memory));
    memset(payload_calls, 0, sizeof(payload_calls));
    memset(md_feature_bytes, CCCI_FEATURE_OPTIONAL, sizeof(md_feature_bytes));
    md_feature_bytes[0] = CCCI_FEATURE_MUST;
    map_calls = 0;
    fail_map = false;
    ccism_scp_supported = false;
}

static void replay_captured_query(const char *query_path, const char *runtime_path)
{
    u8 old_runtime[2048], expected[2048];
    unsigned int old_offset = 0, new_offset = 0;
    FILE *query, *runtime;

    reset();
    query = fopen(query_path, "rb");
    runtime = fopen(runtime_path, "rb");
    assert(query && runtime);
    assert(fread(md_feature_bytes, 1, sizeof(md_feature_bytes), query) == sizeof(md_feature_bytes));
    assert(fread(old_runtime, 1, sizeof(old_runtime), runtime) == sizeof(old_runtime));
    fclose(query);
    fclose(runtime);
    assert(md_feature_bytes[14] == CCCI_FEATURE_OPTIONAL);
    for (unsigned int id = 0; id < 64; id++) {
        struct ccci_runtime_feature_hdr header;

        memcpy(&header, old_runtime + old_offset, sizeof(header));
        assert(header.feature_id == id);
        assert(header.data_len <= sizeof(real_payload[id]));
        assert(old_offset + sizeof(header) + header.data_len <= sizeof(old_runtime));
        real_lengths[id] = header.data_len;
        memcpy(real_payload[id], old_runtime + old_offset + sizeof(header), header.data_len);
        old_offset += sizeof(header) + header.data_len;
        if (id == 14) {
            assert(header.support_info.support_mask == CCCI_FEATURE_NOT_SUPPORT);
            assert(header.data_len == 8);
            header.data_len = 0;
        }
        memcpy(expected + new_offset, &header, sizeof(header));
        new_offset += sizeof(header);
        memcpy(expected + new_offset, real_payload[id], header.data_len);
        new_offset += header.data_len;
    }
    real_fixture = true;
    assert(prepare_runtime_data() == 0);
    assert(!ccism_scp_supported);
    assert(runtime_bytes == new_offset);
    assert(old_offset - new_offset == 8);
    assert(memcmp(memory, expected, new_offset) == 0);
    printf("captured MD query replay: %u -> %u bytes, only unsupported CCISM payload removed\n", old_offset, new_offset);
}

int main(int argc, char **argv)
{
    unsigned int offset = 0;
    u8 support;

    reset();
    assert(prepare_runtime_data() == 0);
    assert(map_calls == 2);
    assert(!ccism_scp_supported);
    for (unsigned int id = 0; id < 64; id++) {
        struct ccci_runtime_feature_hdr header;

        memcpy(&header, memory + offset, sizeof(header));
        assert(header.feature_id == id);
        if (header.support_info.support_mask != CCCI_FEATURE_MUST) {
            assert(header.data_len == 0);
            assert(payload_calls[id] == 0);
        } else {
            assert(header.data_len == 4);
            assert(payload_calls[id] == 1);
        }
        if (id == 14) {
            assert(header.support_info.support_mask == CCCI_FEATURE_NOT_SUPPORT);
            assert(header.data_len == 0);
        }
        offset += sizeof(header) + header.data_len;
    }
    assert(offset == runtime_bytes);
    assert(runtime_bytes < MD_RUNTIME_AP_SIZE);
    assert(runtime_map_ret == 0);
    sys_init = 1;
    ccism_hs2_seen = true;
    control_ack_seen = 1;
    ccism_done = 1;
    ccism_poll(NULL);
    assert(ccism_messages == 0);
    assert(!ccism_init_sent && !ccism_done_sent);
    reset();
    md_feature_bytes[14] = CCCI_FEATURE_MUST;
    assert(prepare_runtime_data() == -EOPNOTSUPP);
    assert(runtime_map_ret == -EOPNOTSUPP);
    assert(map_calls == 0);
    for (unsigned int index = 0; index < sizeof(memory); index++)
        assert(memory[index] == 0xa5);
    reset();
    fail_map = true;
    assert(prepare_runtime_data() == -ENOMEM);
    assert(!ccism_scp_supported);
    for (unsigned int value = 0; value < 256; value++) {
        md_feature_bytes[14] = value;
        if ((value & 15) == CCCI_FEATURE_MUST)
            assert(runtime_feature_support(14, &support) == -EOPNOTSUPP);
        else {
            assert(runtime_feature_support(14, &support) == 0);
            assert((support & 15) != CCCI_FEATURE_MUST);
        }
    }
    puts("stock CCISM: 64 wire entries, 256 feature variants, no unsupported payload/IPI, pre-map rejection passed");
    if (argc == 3)
        replay_captured_query(argv[1], argv[2]);
    return 0;
}
