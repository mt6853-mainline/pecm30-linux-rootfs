#include "pecm30-speech-usip-core.h"

#include <assert.h>
#include <stdio.h>

struct speech_usip_test_memory {
	uint8_t *memory;
	uint32_t operations;
	uint32_t writes;
	uint32_t reads;
	uint32_t barriers;
	uint32_t fail_at;
	bool fail_after_write;
};

static int usip_test_read(void *context, uint32_t offset, void *buffer, uint32_t length)
{
	struct speech_usip_test_memory *memory = context;

	assert(offset <= PECM30_SPEECH_USIP_SIZE && length <= PECM30_SPEECH_USIP_SIZE - offset);
	memory->operations++;
	memory->reads++;
	if (memory->operations == memory->fail_at)
		return -EIO;
	memcpy(buffer, memory->memory + offset, length);
	return 0;
}

static int usip_test_write(void *context, uint32_t offset, const void *buffer, uint32_t length)
{
	struct speech_usip_test_memory *memory = context;

	assert(offset <= PECM30_SPEECH_USIP_SIZE && length <= PECM30_SPEECH_USIP_SIZE - offset);
	memory->operations++;
	memory->writes++;
	if (memory->operations == memory->fail_at && !memory->fail_after_write)
		return -EIO;
	memcpy(memory->memory + offset, buffer, length);
	return memory->operations == memory->fail_at ? -EIO : 0;
}

static void usip_test_barrier(void *context)
{
	struct speech_usip_test_memory *memory = context;

	memory->barriers++;
}

static struct pecm30_speech_shm_io usip_test_io(struct speech_usip_test_memory *memory)
{
	struct pecm30_speech_shm_io io = {.context = memory, .read = usip_test_read,
		.write = usip_test_write, .finish_writes = usip_test_barrier};

	return io;
}

int usip_test_format(struct speech_usip_test_memory *memory, struct pecm30_speech_shm_result *result)
{
	struct pecm30_speech_shm_io io = usip_test_io(memory);

	return pecm30_speech_usip_format(&io, result);
}

int usip_test_validate(struct speech_usip_test_memory *memory)
{
	struct pecm30_speech_shm_io io = usip_test_io(memory);

	return pecm30_speech_usip_validate(&io);
}

int usip_test_params(struct speech_usip_test_memory *memory, const void *parameters, uint32_t length,
		     uint32_t cursor, struct pecm30_speech_shm_result *result)
{
	struct pecm30_speech_shm_io io = usip_test_io(memory);

	return pecm30_speech_usip_params(&io, parameters, length, cursor, result);
}

#ifdef SPEECH_USIP_TEST_MAIN
static void usip_test_failure_matrices(void)
{
	static uint8_t guarded[PECM30_SPEECH_USIP_SIZE + 16], baseline[PECM30_SPEECH_USIP_SIZE];
	static uint8_t parameters[PECM30_SPEECH_USIP_BLOB_SIZE];
	struct speech_usip_test_memory memory = {.memory = guarded + 8};
	struct pecm30_speech_shm_result result;
	uint32_t operations;

	memset(guarded, 0x5a, sizeof(guarded));
	memset(parameters, 0x85, sizeof(parameters));
	assert(usip_test_format(&memory, &result) == 0);
	operations = memory.operations;
	assert(result.touched && !result.published && !result.uncertain);
	for (uint32_t failed = 1; failed <= operations; failed++) {
		for (unsigned int after = 0; after < 2; after++) {
			memset(guarded, 0x5a, sizeof(guarded));
			memory = (struct speech_usip_test_memory){.memory = guarded + 8,
				.fail_at = failed, .fail_after_write = after};
			assert(usip_test_format(&memory, &result) == -EIO);
			assert(result.touched && result.uncertain && !result.published);
			assert(memory.operations == failed);
		}
	}
	memory = (struct speech_usip_test_memory){.memory = guarded + 8};
	assert(usip_test_format(&memory, &result) == 0);
	memcpy(baseline, memory.memory, sizeof(baseline));
	memory.operations = 0;
	assert(usip_test_params(&memory, parameters, sizeof(parameters), 147456, &result) == 0);
	operations = memory.operations;
	assert(result.touched && !result.published && !result.uncertain);
	assert(result.write_index == 0 && result.next_index == sizeof(parameters));
	for (uint32_t failed = 1; failed <= operations; failed++) {
		for (unsigned int after = 0; after < 2; after++) {
			memcpy(guarded + 8, baseline, sizeof(baseline));
			memory = (struct speech_usip_test_memory){.memory = guarded + 8,
				.fail_at = failed, .fail_after_write = after};
			assert(usip_test_params(&memory, parameters, sizeof(parameters), 147456, &result) == -EIO);
			assert(memory.operations == failed && !result.published);
			assert(!result.touched || result.uncertain);
			for (unsigned int index = 0; index < 8; index++)
				assert(guarded[index] == 0x5a && guarded[sizeof(guarded) - 1 - index] == 0x5a);
		}
	}
}

int main(void)
{
	usip_test_failure_matrices();
	puts("PASS USIP full format/48 KiB parameter write failure matrices and bounds under ASan/UBSan");
	return 0;
}
#endif
