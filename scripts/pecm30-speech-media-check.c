#include "pecm30-speech-media-latch.h"

int
main (int count, char **arguments)
{
    if (count != 1)
        return 64;
    return pecm30_speech_media_latch_system_allowed (NULL) ? 0 : 75;
}
