#include "pecm30-speech-controls.h"
#include "pecm30-speech-control-core.h"

#include <assert.h>
#include <string.h>

int speech_control_test_kind(uint16_t identifier)
{
    return pecm30_speech_control_kind(identifier);
}

#ifdef SPEECH_CONTROLS_TEST_MAIN
int main(void)
{
    const uint16_t gains[] = {0x2f00, 0x2f01, 0x2f05};
    struct pecm30_speech_message message, before;
    uint8_t updated;

    for (unsigned int index = 0; index < sizeof(gains) / sizeof(gains[0]); index++) {
        for (int value = INT16_MIN; value <= INT16_MAX; value++) {
            assert(pecm30_speech_control_message(gains[index], value, &message) == 0);
            assert(message.buffer_type == PECM30_SPEECH_MAILBOX && message.message_id == gains[index]);
            assert(message.param16 == (uint16_t)value && !message.param32 && !message.payload);
        }
        memset(&message, 0xa5, sizeof(message));
        memcpy(&before, &message, sizeof(before));
        assert(pecm30_speech_control_message(gains[index], INT16_MIN - 1, &message) == -ERANGE);
        assert(memcmp(&message, &before, sizeof(message)) == 0);
        assert(pecm30_speech_control_message(gains[index], INT16_MAX + 1, &message) == -ERANGE);
        assert(memcmp(&message, &before, sizeof(message)) == 0);
    }
    for (unsigned int previous = 0; previous <= 255; previous++) {
        assert(pecm30_speech_mute_info_update(previous, 0x2f02, 1, &updated) == 0);
        assert(updated == (previous | 1));
        assert(pecm30_speech_mute_info_update(previous, 0x2f02, 0, &updated) == 0);
        assert(updated == (previous & ~1U));
    }
    return 0;
}
#endif
