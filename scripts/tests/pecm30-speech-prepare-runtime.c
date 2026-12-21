#define main transport_fixture_main
#include "pecm30-speech-transport-runtime.c"
#undef main
#include "pecm30-speech-prepare.c"

typedef struct {
    gboolean done;
    gboolean prepared;
    GError *error;
    GBytes *info;
    Pecm30SpeechTransportInfo kernel;
    Pecm30SpeechParameterIdentity identity;
} PrepareResult;

static void
prepare_done (GObject *object, GAsyncResult *result, gpointer data)
{
    PrepareResult *reply = data;

    reply->done = TRUE;
    reply->prepared = pecm30_speech_prepare_finish (PECM30_SPEECH_PREPARE (object), result,
        &reply->info, &reply->kernel, &reply->identity, &reply->error);
}

static void
prepare_result_clear (PrepareResult *result)
{
    g_clear_error (&result->error);
    g_clear_pointer (&result->info, g_bytes_unref);
}

static Pecm30SpeechPrepare *
new_preparer_in (Pecm30SpeechTransport *transport, const gchar *pool_directory)
{
    int directory = open (pool_directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechParameterPool) pool = pecm30_speech_parameter_pool_new_from_fd (
        directory, g_getenv ("PECM30_SPEECH_CATALOG_SHA"), &error);
    Pecm30SpeechScope scope = {.binding = "transport-physical-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    struct pecm30_speech_info_config config = {.sample_rate = 16000, .output_device = 2};
    Pecm30SpeechPrepare *preparer;

    close (directory);
    g_assert_nonnull (pool);
    g_assert_no_error (error);
    preparer = pecm30_speech_prepare_new (transport, pool, &scope, 0, 3000, &config, &error);
    g_assert_nonnull (preparer);
    g_assert_no_error (error);
    fixture.enforce_prepare = TRUE;
    return preparer;
}

static Pecm30SpeechPrepare *
new_preparer (Pecm30SpeechTransport *transport)
{
    return new_preparer_in (transport, g_getenv ("PECM30_SPEECH_POOL"));
}

static void
send_alive (gboolean supported)
{
    guint8 packet[58] = {0};

    packet[4] = 58;
    packet[8] = 4;
    packet[11] = 0x80;
    packet[12] = 42;
    packet[14] = 0xa0;
    packet[15] = 0xaf;
    packet[16] = 0x34;
    packet[17] = 0x12;
    packet[18] = 26;
    packet[20] = 32;
    packet[22] = packet[24] = 1;
    packet[26] = 0x55;
    packet[27] = 0xaa;
    packet[29] = supported ? 0x30 : 0x20;
    g_assert_cmpint (write (fixture.sockets[1], packet, sizeof (packet)), ==, sizeof (packet));
}

static void
drive_preparer (Pecm30SpeechPrepare *self, PrepareResult *result, GMainContext *context)
{
    for (guint iteration = 0; iteration < 100 && !result->done; iteration++) {
        if (self->tick)
            g_source_set_ready_time (self->tick, 0);
        drain_context (context);
    }
}

static void
idle_done (GObject *object, GAsyncResult *result, gpointer data)
{
    PrepareResult *reply = data;

    reply->prepared = pecm30_speech_prepare_claim_idle_finish (PECM30_SPEECH_PREPARE (object), result,
        &reply->kernel, &reply->error);
    reply->done = TRUE;
}

static void
test_boot_mailbox_after_alive (void)
{
    for (guint scenario = 0; scenario < 8; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
        PrepareResult result = {0};
        guint8 notice[16] = {0xff, 0xff, 0xff, 0xff, 0, 0, 0x70, 0xaf, 4, 0, 1, 0x80};

        pecm30_speech_prepare_claim_idle (preparer, idle_done, &result);
        if (scenario != 1)
            send_alive (scenario != 7);
        if (scenario == 2)
            notice[4] = 1;
        if (scenario == 3)
            notice[12] = 1;
        if (scenario == 4)
            notice[10] = 2;
        if (scenario == 5)
            notice[6] = 0x71;
        g_assert_cmpint (write (fixture.sockets[1], notice, sizeof (notice)), ==, sizeof (notice));
        if (scenario == 6)
            g_assert_cmpint (write (fixture.sockets[1], notice, sizeof (notice)), ==, sizeof (notice));
        drive_preparer (preparer, &result, NULL);
        g_assert_true (result.done);
        if (!scenario) {
            g_assert_no_error (result.error);
            g_assert_true (result.prepared);
            g_assert_cmpuint (fixture.writes, ==, 1);
            g_assert_cmpuint (result.kernel.call.flags, ==, PECM30_SPEECH_CALL_MANAGED);
            g_assert_cmpuint (result.kernel.usip.write_index, ==, 0);
        } else {
            g_assert_error (result.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
            g_assert_false (result.prepared);
            g_assert_cmpuint (fixture.mutations + fixture.writes, ==, 0);
        }
        prepare_result_clear (&result);
        g_clear_object (&preparer);
        fixture_finish (transport);
    }
}

static void
test_idle_alive_claim_releases_without_copy_or_voice (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
    PrepareResult result = {0};
    struct pecm30_speech_call_request receipt;
    g_autoptr(GVariant) snapshot = NULL;
    gboolean claimed = FALSE, prepared = TRUE;

    pecm30_speech_prepare_claim_idle (preparer, idle_done, &result);
    send_alive (TRUE);
    drive_preparer (preparer, &result, NULL);
    g_assert_no_error (result.error);
    g_assert_true (result.done && result.prepared);
    g_assert_cmpuint (fixture.writes, ==, 1);
    g_assert_cmpuint (fixture.mutations, ==, 3);
    g_assert_null (preparer->speech_info);
    g_assert_cmpuint (result.kernel.call.flags, ==, PECM30_SPEECH_CALL_MANAGED);
    g_assert_cmpuint (result.kernel.shared.flags, ==, 19);
    g_assert_cmpuint (result.kernel.usip.write_index | result.kernel.call.call_id | result.kernel.call.transaction_id, ==, 0);
    snapshot = pecm30_speech_prepare_snapshot (preparer);
    g_assert_true (g_variant_lookup (snapshot, "claimed-idle", "b", &claimed) && claimed);
    g_assert_true (g_variant_lookup (snapshot, "prepared", "b", &prepared) && !prepared);
    g_assert_true (pecm30_speech_transport_release (transport, 0, 0, &receipt, &result.error));
    g_assert_no_error (result.error);
    g_assert_cmpuint (receipt.flags, ==, PECM30_SPEECH_CALL_MANAGED | PECM30_SPEECH_CALL_RELEASED);
    prepare_result_clear (&result);
    g_clear_object (&preparer);
    fixture_finish (transport);
}

static void
test_explicit_preparation_uses_real_transport_and_pinned_blob_without_voice_enable (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
    PrepareResult result = {0};
    g_autoptr(GVariant) snapshot = pecm30_speech_prepare_snapshot (preparer);
    gboolean ready = TRUE;

    g_assert_cmpuint (fixture.opens + fixture.writes + fixture.mutations, ==, 0);
    g_assert_true (g_variant_lookup (snapshot, "audio-ready", "b", &ready));
    g_assert_false (ready);
    pecm30_speech_prepare_run (preparer, prepare_done, &result);
    send_alive (TRUE);
    drive_preparer (preparer, &result, NULL);
    g_assert_true (result.done && result.prepared);
    g_assert_no_error (result.error);
    g_assert_cmpuint (fixture.writes, ==, 1);
    g_assert_cmpuint (fixture.mutations, ==, 4);
    g_assert_cmpuint (g_bytes_get_size (result.info), ==, 128);
    g_assert_cmpuint (result.kernel.call.flags, ==, PECM30_SPEECH_CALL_MANAGED);
    g_assert_cmpuint (result.kernel.shared.flags, ==, 23);
    g_assert_cmpuint (result.kernel.call.call_id | result.kernel.call.transaction_id, ==, 0);
    g_assert_cmpuint (result.identity.output_device, ==, 2);
    prepare_result_clear (&result);
    g_clear_object (&preparer);
    fixture_finish (transport);
}

static void
test_queued_alive_is_not_publication_and_busy_claim_requires_unclaimed_readback (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
    PrepareResult result = {0};

    fixture.hold_publish = TRUE;
    pecm30_speech_prepare_run (preparer, prepare_done, &result);
    send_alive (TRUE);
    drive_preparer (preparer, &result, NULL);
    g_assert_false (result.done);
    g_assert_cmpuint (fixture.writes, ==, 1);
    g_assert_cmpuint (fixture.call_flags, ==, 0);
    g_assert_cmpuint (fixture.faults, ==, 0);
    fixture.alive_published = TRUE;
    drive_preparer (preparer, &result, NULL);
    g_assert_true (result.prepared);
    g_assert_cmpuint (fixture.writes, ==, 1);
    prepare_result_clear (&result);
    g_clear_object (&preparer);
    fixture_finish (transport);
}

static void
test_missing_unsupported_and_unexpected_alive_never_initialize_or_reply (void)
{
    for (guint fault = 0; fault < 3; fault++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
        PrepareResult result = {0};

        pecm30_speech_prepare_run (preparer, prepare_done, &result);
        if (fault == 0)
            g_source_set_ready_time (preparer->deadline, 0);
        else if (fault == 1)
            send_alive (FALSE);
        else
            peer_packet ();
        drive_preparer (preparer, &result, NULL);
        g_assert_true (result.done);
        g_assert_false (result.prepared);
        g_assert_nonnull (result.error);
        g_assert_cmpuint (fixture.mutations + fixture.writes, ==, 0);
        prepare_result_clear (&result);
        g_clear_object (&preparer);
        fixture_finish (transport);
    }
}

static void
test_existing_or_changed_state_is_not_adopted_and_dispose_does_not_resume (void)
{
    for (guint fault = 0; fault < 3; fault++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
        PrepareResult result = {0};

        if (fault == 0)
            fixture.memory_flags = 19;
        pecm30_speech_prepare_run (preparer, prepare_done, &result);
        if (fault == 1)
            fixture.valid = FALSE;
        if (fault == 2)
            g_object_run_dispose (G_OBJECT (preparer));
        send_alive (TRUE);
        drive_preparer (preparer, &result, NULL);
        drain_context (NULL);
        g_assert_true (result.done);
        g_assert_false (result.prepared);
        g_assert_cmpuint (fixture.mutations + fixture.writes, ==, 0);
        prepare_result_clear (&result);
        g_clear_object (&preparer);
        fixture_finish (transport);
    }
}

static void
test_prepare_uses_transport_context_and_rejects_repeated_attempts (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GMainContext) context = g_main_context_new ();
    Pecm30SpeechTransport *transport;
    g_autoptr(Pecm30SpeechPrepare) preparer = NULL;
    PrepareResult first = {0}, second = {0};

    g_main_context_push_thread_default (context);
    transport = new_transport (owner);
    g_main_context_pop_thread_default (context);
    preparer = new_preparer (transport);
    pecm30_speech_prepare_run (preparer, prepare_done, &first);
    pecm30_speech_prepare_run (preparer, prepare_done, &second);
    send_alive (TRUE);
    drain_context (NULL);
    g_assert_false (first.done || second.done);
    drive_preparer (preparer, &first, context);
    g_assert_true (first.prepared);
    g_assert_error (second.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    prepare_result_clear (&first);
    prepare_result_clear (&second);
    g_clear_object (&preparer);
    fixture_finish (transport);
}

static void
test_prepare_deadline_cancels_unaccepted_alive_reply_and_never_writes_late (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(Pecm30SpeechPrepare) preparer = new_preparer (transport);
    PrepareResult result = {0};
    guint8 filler[1024] = {0};

    while (write (fixture.sockets[0], filler, sizeof (filler)) > 0) {}
    g_assert_cmpint (errno, ==, EAGAIN);
    pecm30_speech_prepare_run (preparer, prepare_done, &result);
    send_alive (TRUE);
    drive_preparer (preparer, &result, NULL);
    g_assert_false (result.done);
    g_assert_cmpuint (preparer->phase, ==, PREPARE_ACK_PENDING);
    g_assert_cmpuint (fixture.mutations, ==, 2);
    g_assert_cmpuint (fixture.writes, ==, 0);
    g_source_set_ready_time (preparer->deadline, 0);
    drain_context (NULL);
    g_assert_error (result.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    while (read (fixture.sockets[1], filler, sizeof (filler)) > 0) {}
    drain_context (NULL);
    g_assert_cmpuint (fixture.writes, ==, 0);
    g_assert_cmpuint (fixture.call_flags, ==, 0);
    prepare_result_clear (&result);
    g_clear_object (&preparer);
    fixture_finish (transport);
}

static void
test_bad_pinned_blob_fails_before_opening_the_speech_device (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(Pecm30SpeechPrepare) preparer = NULL;
    g_autoptr(GError) error = NULL;
    g_autofree gchar *source_directory = g_strdup (g_getenv ("PECM30_SPEECH_POOL"));
    g_autofree gchar *directory = g_dir_make_tmp ("prepare-bad-pool-XXXXXX", &error);
    g_autofree gchar *source_catalog = g_build_filename (source_directory, "catalog.ini", NULL);
    g_autofree gchar *catalog_path = g_build_filename (directory, "catalog.ini", NULL);
    g_autofree gchar *blob_path = g_build_filename (directory, "handsfree-volume0.bin", NULL);
    g_autofree gchar *catalog = NULL;
    gsize length;
    PrepareResult result = {0};

    g_assert_true (g_file_get_contents (source_catalog, &catalog, &length, &error));
    g_assert_true (g_file_set_contents (catalog_path, catalog, (gssize) length, &error));
    g_assert_true (g_file_set_contents (blob_path, "untrusted", 9, &error));
    preparer = new_preparer_in (transport, directory);
    pecm30_speech_prepare_run (preparer, prepare_done, &result);
    drain_context (NULL);
    g_assert_true (result.done);
    g_assert_false (result.prepared);
    g_assert_error (result.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
    g_assert_cmpuint (fixture.opens + fixture.mutations + fixture.writes, ==, 0);
    prepare_result_clear (&result);
    g_clear_object (&preparer);
    fixture_finish (transport);
    g_assert_cmpint (unlink (catalog_path), ==, 0);
    g_assert_cmpint (unlink (blob_path), ==, 0);
    g_assert_cmpint (rmdir (directory), ==, 0);
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_assert_cmpuint (geteuid (), ==, 0);
    g_test_add_func ("/speech-prepare/pinned-explicit-handshake", test_explicit_preparation_uses_real_transport_and_pinned_blob_without_voice_enable);
    g_test_add_func ("/speech-prepare/idle-no-copy-release", test_idle_alive_claim_releases_without_copy_or_voice);
    g_test_add_func ("/speech-prepare/boot-mailbox", test_boot_mailbox_after_alive);
    g_test_add_func ("/speech-prepare/queue-versus-publication", test_queued_alive_is_not_publication_and_busy_claim_requires_unclaimed_readback);
    g_test_add_func ("/speech-prepare/invalid-alive-deadline", test_missing_unsupported_and_unexpected_alive_never_initialize_or_reply);
    g_test_add_func ("/speech-prepare/no-adoption-dispose", test_existing_or_changed_state_is_not_adopted_and_dispose_does_not_resume);
    g_test_add_func ("/speech-prepare/original-context-once", test_prepare_uses_transport_context_and_rejects_repeated_attempts);
    g_test_add_func ("/speech-prepare/no-late-alive-after-deadline", test_prepare_deadline_cancels_unaccepted_alive_reply_and_never_writes_late);
    g_test_add_func ("/speech-prepare/bad-blob-before-hardware", test_bad_pinned_blob_fails_before_opening_the_speech_device);
    return g_test_run ();
}
