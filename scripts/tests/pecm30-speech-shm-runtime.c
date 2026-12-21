#include "pecm30-speech-shm-core.h"

#include <assert.h>
#include <stdio.h>

struct speech_shm_test_memory {
	uint8_t *memory;
	uint32_t operations;
	uint32_t writes;
	uint32_t reads;
	uint32_t barriers;
	uint32_t fail_at;
	bool fail_after_write;
	bool reader_race;
};

static int test_read(void *context, uint32_t offset, void *bytes, uint32_t length)
{
	struct speech_shm_test_memory *memory = context;

	assert(offset <= PECM30_SPEECH_SHM_SIZE && length <= PECM30_SPEECH_SHM_SIZE - offset);
	memory->operations++;
	memory->reads++;
	if (memory->fail_at == memory->operations)
		return -EIO;
	memcpy(bytes, memory->memory + offset, length);
	return 0;
}

static int test_write(void *context, uint32_t offset, const void *bytes, uint32_t length)
{
	struct speech_shm_test_memory *memory = context;

	assert(offset <= PECM30_SPEECH_SHM_SIZE && length <= PECM30_SPEECH_SHM_SIZE - offset);
	memory->operations++;
	memory->writes++;
	if (memory->fail_at == memory->operations && !memory->fail_after_write)
		return -EIO;
	memcpy(memory->memory + offset, bytes, length);
	return memory->fail_at == memory->operations ? -EIO : 0;
}

static void test_barrier(void *context)
{
	struct speech_shm_test_memory *memory = context;

	memory->barriers++;
	if (memory->reader_race && memory->barriers == 1)
		pecm30_shm_put32(memory->memory + 36, 2);
}

static struct pecm30_speech_shm_io test_io(struct speech_shm_test_memory *memory)
{
	struct pecm30_speech_shm_io io = {.context = memory, .read = test_read,
		.write = test_write, .finish_writes = test_barrier};

	return io;
}

int speech_test_format(struct speech_shm_test_memory *memory, struct pecm30_speech_shm_result *result)
{
	struct pecm30_speech_shm_io io = test_io(memory);

	return pecm30_speech_shm_format(&io, result);
}

int speech_test_validate(struct speech_shm_test_memory *memory, struct pecm30_speech_shm_header *header)
{
	struct pecm30_speech_shm_io io = test_io(memory);

	return pecm30_speech_shm_validate(&io, header);
}

int speech_test_params(struct speech_shm_test_memory *memory, const void *parameters, uint32_t length,
		       uint32_t expected_write, struct pecm30_speech_shm_result *result)
{
	struct pecm30_speech_shm_io io = test_io(memory);

	return pecm30_speech_shm_params(&io, parameters, length, expected_write, result);
}

int speech_test_reset(struct speech_shm_test_memory *memory, struct pecm30_speech_shm_result *result)
{
	struct pecm30_speech_shm_io io = test_io(memory);

	return pecm30_speech_shm_reset_indices(&io, result);
}

#ifdef SPEECH_SHM_TEST_MAIN
static void test_reset_failure_matrix(void)
{
	uint8_t guarded[PECM30_SPEECH_SHM_SIZE + 16], baseline[PECM30_SPEECH_SHM_SIZE];
	struct speech_shm_test_memory memory = {.memory = guarded + 8};
	struct pecm30_speech_shm_result result;
	uint32_t operations;

	memset(guarded, 0x5a, sizeof(guarded));
	assert(speech_test_format(&memory, &result) == 0);
	for (unsigned int offset = 48; offset <= 80; offset += 16) {
		pecm30_shm_put32(memory.memory + offset, 8);
		pecm30_shm_put32(memory.memory + offset + 4, 16);
	}
	memcpy(baseline, memory.memory, sizeof(baseline));
	memory = (struct speech_shm_test_memory){.memory = guarded + 8};
	assert(speech_test_reset(&memory, &result) == 0);
	assert(result.touched && !result.published && !result.uncertain);
	operations = memory.operations;
	for (uint32_t failed = 1; failed <= operations; failed++) {
		for (unsigned int after = 0; after < 2; after++) {
			memcpy(guarded + 8, baseline, sizeof(baseline));
			memory = (struct speech_shm_test_memory){.memory = guarded + 8,
				.fail_at = failed, .fail_after_write = after};
			assert(speech_test_reset(&memory, &result) == -EIO);
			assert(!result.published && memory.operations == failed);
			assert(result.touched == (failed >= 3));
			assert(result.uncertain == (failed >= 3));
			for (unsigned int index = 0; index < 8; index++)
				assert(guarded[index] == 0x5a && guarded[sizeof(guarded) - 1 - index] == 0x5a);
		}
	}
}

static void test_full_format_failure_matrix(void)
{
	uint8_t guarded[PECM30_SPEECH_SHM_SIZE + 16];
	struct speech_shm_test_memory memory = {.memory = guarded + 8};
	struct pecm30_speech_shm_result result;
	uint32_t operations;

	memset(guarded, 0x5a, sizeof(guarded));
	assert(speech_test_format(&memory, &result) == 0);
	operations = memory.operations;
	assert(result.published && result.touched && !result.uncertain);
	for (uint32_t failed = 1; failed <= operations; failed++) {
		for (unsigned int after = 0; after < 2; after++) {
			memset(guarded, 0x5a, sizeof(guarded));
			memory = (struct speech_shm_test_memory){.memory = guarded + 8,
				.fail_at = failed, .fail_after_write = after};
			assert(speech_test_format(&memory, &result) == -EIO);
			assert(result.touched && result.uncertain && memory.operations == failed);
			for (unsigned int index = 0; index < 8; index++)
				assert(guarded[index] == 0x5a && guarded[sizeof(guarded) - 1 - index] == 0x5a);
		}
	}
}

static void test_parameter_failure_matrix_and_invalid_layout(void)
{
	uint8_t storage[PECM30_SPEECH_SHM_SIZE], baseline[PECM30_SPEECH_SHM_SIZE], parameters[128];
	struct speech_shm_test_memory memory = {.memory = storage};
	struct pecm30_speech_shm_result result;
	struct pecm30_speech_shm_header header, untouched;
	uint32_t operations;

	memset(storage, 0x5a, sizeof(storage));
	memset(parameters, 0xa6, sizeof(parameters));
	assert(speech_test_format(&memory, &result) == 0);
	pecm30_shm_put32(storage + 48, 12200);
	pecm30_shm_put32(storage + 52, 12200);
	memcpy(baseline, storage, sizeof(storage));
	memory = (struct speech_shm_test_memory){.memory = storage};
	assert(speech_test_params(&memory, parameters, sizeof(parameters), 12200, &result) == 0);
	assert(result.write_index == 12200 && result.next_index == 40 && result.published);
	operations = memory.operations;
	for (uint32_t failed = 1; failed <= operations; failed++) {
		for (unsigned int after = 0; after < 2; after++) {
			memcpy(storage, baseline, sizeof(storage));
			memory = (struct speech_shm_test_memory){.memory = storage,
				.fail_at = failed, .fail_after_write = after};
			assert(speech_test_params(&memory, parameters, sizeof(parameters), 12200, &result) == -EIO);
			assert(memory.operations == failed);
			assert(!result.touched || result.uncertain);
		}
	}
	memcpy(storage, baseline, sizeof(storage));
	memory = (struct speech_shm_test_memory){.memory = storage};
	memset(&untouched, 0x96, sizeof(untouched));
	for (unsigned int offset = 40; offset <= 84; offset += 4) {
		uint32_t saved = pecm30_shm_get32(storage + offset);

		pecm30_shm_put32(storage + offset, 0xffffffff);
		memcpy(&header, &untouched, sizeof(header));
		assert(speech_test_validate(&memory, &header) == -EBADMSG);
		assert(memcmp(&header, &untouched, sizeof(header)) == 0);
		pecm30_shm_put32(storage + offset, saved);
	}
}

static void test_reader_handshake_no_unsigned_free_space_wrap(void)
{
	uint8_t storage[PECM30_SPEECH_SHM_SIZE], parameter = 0x85;
	struct speech_shm_test_memory memory = {.memory = storage};
	struct pecm30_speech_shm_result result;

	memset(storage, 0, sizeof(storage));
	assert(speech_test_format(&memory, &result) == 0);
	for (unsigned int used = 12272; used < 12288; used++) {
		pecm30_shm_put32(storage + 48, 0);
		pecm30_shm_put32(storage + 52, used);
		memory = (struct speech_shm_test_memory){.memory = storage};
		assert(speech_test_params(&memory, &parameter, 1, used, &result) == -EAGAIN);
		assert(!result.touched && memory.writes == 0);
	}
	pecm30_shm_put32(storage + 48, 0);
	pecm30_shm_put32(storage + 52, 0);
	memory = (struct speech_shm_test_memory){.memory = storage, .reader_race = true};
	assert(speech_test_params(&memory, &parameter, 1, 0, &result) == -EBUSY);
	assert(result.touched && !result.published && !result.uncertain);
	assert(pecm30_shm_get32(storage + 32) == 1 && pecm30_shm_get32(storage + 52) == 0);
}

int main(void)
{
	test_reset_failure_matrix();
	test_full_format_failure_matrix();
	test_parameter_failure_matrix_and_invalid_layout();
	test_reader_handshake_no_unsigned_free_space_wrap();
	puts("PASS SHM format/parameter/reset I/O failure matrices, bounds and MD-reader handshake under ASan/UBSan");
	return 0;
}
#endif
