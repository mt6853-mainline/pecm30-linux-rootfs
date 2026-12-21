#ifndef PECM30_SPEECH_CONTROLS_H
#define PECM30_SPEECH_CONTROLS_H

#include "pecm30-speech-protocol.h"

int pecm30_speech_control_message(uint16_t identifier, int32_t value,
                                 struct pecm30_speech_message *message);
int pecm30_speech_mute_info_update(uint8_t previous, uint16_t identifier, int32_t enabled,
                                  uint8_t *updated);

#endif
