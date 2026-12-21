#include "pecm30-speech-protocol.h"

#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

static void encode_bounds(void)
{
    uint8_t storage[PECM30_SPEECH_PACKET_MAX + 2];
    uint8_t payload[PECM30_SPEECH_AP_PAYLOAD_MAX];
    struct pecm30_speech_message message = {
        .buffer_type = PECM30_SPEECH_PAYLOAD,
        .message_id = PECM30_SPEECH_ON,
        .payload_type = 25,
        .payload = payload,
    };
    size_t output_size;

    memset(payload, 0x81, sizeof(payload));
    for (unsigned int length = 0; length <= sizeof(payload); length++) {
        memset(storage, 0x73, sizeof(storage));
        message.payload_size = (uint16_t)length;
        assert(pecm30_speech_encode_ap_user(&message, storage + 1, 21U + length, &output_size) == -EMSGSIZE);
        assert(output_size == 0);
        for (size_t index = 0; index < sizeof(storage); index++)
            assert(storage[index] == 0x73);
        assert(pecm30_speech_encode_ap_user(&message, storage + 1, 22U + length, &output_size) == 0);
        assert(output_size == 22U + length);
        assert(storage[0] == 0x73 && storage[output_size + 1] == 0x73);
        assert(memcmp(storage + 23, payload, length) == 0);
    }
    message.payload_size = sizeof(payload) + 1;
    assert(pecm30_speech_encode_ap_user(&message, storage, sizeof(storage), &output_size) == -EINVAL);
    assert(output_size == 0);
    message.payload_size = 128;
    message.payload = storage;
    memset(storage, 0x2a, sizeof(storage));
    assert(pecm30_speech_encode_ap_user(&message, storage, sizeof(storage), &output_size) == 0);
    for (unsigned int index = 22; index < output_size; index++)
        assert(storage[index] == 0x2a);
}

static void argument_errors(void)
{
    uint8_t packet[32] = {0};
    struct pecm30_speech_message message = {0};
    size_t output_size = 100;

    assert(pecm30_speech_encode_ap_user(NULL, packet, sizeof(packet), &output_size) == -EINVAL);
    assert(output_size == 0);
    message.message_id = PECM30_SPEECH_OFF;
    assert(pecm30_speech_encode_ap_user(&message, NULL, 32, &output_size) == -EINVAL);
    assert(pecm30_speech_encode_ap_user(&message, packet, 32, NULL) == -EINVAL);
    message.buffer_type = 99;
    assert(pecm30_speech_encode_ap_user(&message, packet, 32, &output_size) == -EINVAL);
    message.buffer_type = PECM30_SPEECH_PAYLOAD;
    assert(pecm30_speech_encode_ap_user(&message, packet, 32, &output_size) == -EINVAL);
    assert(pecm30_speech_decode_md(NULL, 16, &message) == -EINVAL);
    assert(pecm30_speech_decode_md(packet, 16, NULL) == -EINVAL);
}

static void md_alive_bounds(void)
{
    uint8_t payload[32] = {0x55, 0xaa, 0x00, 0x30};
    struct pecm30_speech_message message = {
        .message_id = PECM30_SPEECH_MD_ALIVE,
        .buffer_type = PECM30_SPEECH_PAYLOAD,
        .payload_type = 26,
        .payload_size = sizeof(payload),
        .payload = payload,
        .payload_index = 1,
        .payload_total_index = 1,
    };
    struct pecm30_speech_modem_version version;

    assert(pecm30_speech_parse_md_alive(NULL, &version) == -EINVAL);
    assert(pecm30_speech_parse_md_alive(&message, NULL) == -EINVAL);
    assert(pecm30_speech_parse_md_alive(&message, &version) == 0);
    assert(version.header_version == 0xaa55 && version.modem_version == 0x3000);
    for (unsigned int length = 0; length < sizeof(payload); length++) {
        message.payload_size = (uint16_t)length;
        assert(pecm30_speech_parse_md_alive(&message, &version) == -EBADMSG);
    }
    message.payload_size = sizeof(payload);
    message.payload = NULL;
    assert(pecm30_speech_parse_md_alive(&message, &version) == -EBADMSG);
}

static void decode_untrusted_buffers(void)
{
    uint8_t storage[PECM30_SPEECH_PACKET_MAX + 2];
    struct pecm30_speech_message message;
    struct pecm30_speech_message unchanged;
    uint32_t random_state = 0x6853;

    memset(&unchanged, 0xc9, sizeof(unchanged));
    for (unsigned int iteration = 0; iteration < 60000; iteration++) {
        size_t length = iteration % (sizeof(storage) + 1);
        int result;

        for (size_t index = 0; index < sizeof(storage); index++) {
            random_state = random_state * 1664525U + 1013904223U;
            storage[index] = (uint8_t)(random_state >> 24);
        }
        memcpy(&message, &unchanged, sizeof(message));
        result = pecm30_speech_decode_md(storage + 1, length, &message);
        if (result)
            assert(memcmp(&message, &unchanged, sizeof(message)) == 0);
        else if (message.buffer_type == PECM30_SPEECH_PAYLOAD) {
            assert(message.payload == storage + 27);
            assert(message.payload_size + 26U == length);
        }
    }
    for (size_t length = 0; length < 16; length++) {
        uint8_t *exact = length ? storage + sizeof(storage) - length : NULL;

        assert(pecm30_speech_decode_md(exact, length, &message) != 0);
    }
}

int main(void)
{
    encode_bounds();
    argument_errors();
    md_alive_bounds();
    decode_untrusted_buffers();
    puts("PASS speech codec bounds, overlap, invalid arguments and 60000 malformed buffers");
    return 0;
}
