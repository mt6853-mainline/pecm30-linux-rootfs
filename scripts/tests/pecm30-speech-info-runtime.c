#include "pecm30-speech-info.h"

#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

_Static_assert(sizeof(struct pecm30_speech_shm_request) == 48, "speech ioctl ABI changed");
_Static_assert(offsetof(struct pecm30_speech_shm_request, data) == 16, "speech ioctl pointer changed");
_Static_assert(sizeof(struct pecm30_speech_info_config) == 20, "speech config ABI changed");

int main(int count, char **arguments)
{
    struct pecm30_speech_info_config config = {.sample_rate = 32000, .output_device = 1};
    struct pecm30_speech_shm_request receipt = {.version = 1, .epoch = 7, .generation = 19,
        .flags = PECM30_SPEECH_SHM_ALIVE | PECM30_SPEECH_SHM_READY |
            PECM30_SPEECH_SHM_PARAMS_COPIED | PECM30_SPEECH_SHM_USIP_READY,
        .length = 49152, .write_index = 49152, .next_index = 98304,
        .header_version = 0xaa55, .modem_version = 0x3000};
    unsigned char parameters[49152], output[144], baseline[144];
    FILE *stream;

    assert(count == 3);
    stream = fopen(arguments[1], "rb");
    assert(stream);
    assert(fread(parameters, 1, sizeof(parameters), stream) == sizeof(parameters));
    assert(fgetc(stream) == EOF && !ferror(stream));
    assert(fclose(stream) == 0);
    memset(output, 0xa5, sizeof(output));
    memcpy(baseline, output, sizeof(baseline));
    for (size_t length = 0; length < sizeof(parameters); length++) {
        assert(pecm30_speech_info_encode(&config, 7, 19, &receipt, parameters,
                                         length, output + 8, 128) == -EMSGSIZE);
        assert(memcmp(output, baseline, sizeof(output)) == 0);
    }
    for (size_t capacity = 0; capacity < 128; capacity++) {
        assert(pecm30_speech_info_encode(&config, 7, 19, &receipt, parameters,
                                         sizeof(parameters), output + 8, capacity) == -EMSGSIZE);
        assert(memcmp(output, baseline, sizeof(output)) == 0);
    }
    receipt.epoch = 6;
    assert(pecm30_speech_info_encode(&config, 7, 19, &receipt, parameters,
                                     sizeof(parameters), output + 8, 128) == -ESTALE);
    assert(memcmp(output, baseline, sizeof(output)) == 0);
    receipt.epoch = 7;
    assert(pecm30_speech_info_encode(&config, 7, 19, &receipt, parameters,
                                     sizeof(parameters), output + 8, 128) == 0);
    assert(memcmp(output, baseline, 8) == 0);
    assert(memcmp(output + 136, baseline + 136, 8) == 0);
    assert(output[8 + 4] == 2 && output[8 + 5] == 1);
    stream = fopen(arguments[2], "wb");
    assert(stream);
    assert(fwrite(output + 8, 1, 128, stream) == 128);
    assert(fclose(stream) == 0);
    puts("speech info: ABI, 49152 truncations, 128 capacities and guard checks passed");
    return 0;
}
