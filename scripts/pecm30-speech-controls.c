#include "pecm30-speech-controls.h"
#include "pecm30-speech-control-core.h"

int pecm30_speech_control_message(uint16_t identifier, int32_t value,
                                 struct pecm30_speech_message *message)
{
    struct pecm30_speech_message prepared = {.buffer_type = PECM30_SPEECH_MAILBOX,
        .message_id = identifier};
    int kind = pecm30_speech_control_kind(identifier);

    if (!message)
        return -EINVAL;
    if (kind < 0 || kind == 2)
        return -EOPNOTSUPP;
    if (value < INT16_MIN || value > INT16_MAX ||
        !pecm30_speech_control_value_valid(identifier, (uint16_t)value))
        return -ERANGE;
    prepared.param16 = (uint16_t)value;
    *message = prepared;
    return 0;
}

int pecm30_speech_mute_info_update(uint8_t previous, uint16_t identifier, int32_t enabled,
                                  uint8_t *updated)
{
    uint8_t mask;

    if (!updated || (enabled != 0 && enabled != 1))
        return -EINVAL;
    switch (identifier) {
    case 0x2f02:
        mask = 1;
        break;
    case 0x2f03:
        mask = 2;
        break;
    case 0x2f08:
        mask = 8;
        break;
    case 0x2f0a:
        mask = 0x20;
        break;
    default:
        return -EOPNOTSUPP;
    }
    *updated = (uint8_t)((previous & (uint8_t)~mask) | (enabled ? mask : 0));
    return 0;
}
