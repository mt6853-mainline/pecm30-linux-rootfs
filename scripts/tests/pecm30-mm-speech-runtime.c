#define main lifecycle_fixture_main
#include "pecm30-speech-lifecycle-runtime.c"
#undef main

typedef GObject MMBaseModem;
typedef GObject MMIfaceModemVoice;
typedef GObject MMPort;
typedef GObject MMCallAudioFormat;

#define MM_BASE_MODEM(owner) G_OBJECT (owner)
#define MM_IFACE_MODEM_VOICE(owner) G_OBJECT (owner)

static const gchar *physical_binding = "physical-owner-test";
static guint binding_reads;
static guint parent_disables;
static GTask *pending_parent;

static gchar *
pecm30_ims_control_binding_load (GError **error)
{
    binding_reads++;
    return g_strdup (physical_binding);
}

#include "mm-speech-actual.inc"

static void
disable_with_ims (MMBaseModem *modem, GCancellable *cancellable, GAsyncReadyCallback callback, gpointer user_data)
{
    g_assert_null (pending_parent);
    parent_disables++;
    pending_parent = g_task_new (modem, cancellable, callback, user_data);
    g_task_set_check_cancellable (pending_parent, FALSE);
}

static gboolean
disable_with_ims_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

#include "mm-speech-disable-pecm30.inc"

static GObject *
native_owner (Backend *backend)
{
    GObject *owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechScope scope = {.binding = "physical-owner-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    g_autoptr(GError) error = NULL;

    g_assert_null (pending_parent);
    physical_binding = "physical-owner-test";
    binding_reads = parent_disables = 0;
    backend->valid = TRUE;
    pecm30_mm_speech_setup (owner);
    g_assert_true (pecm30_mm_speech_bind (owner, &scope, &ops, backend, backend_destroy, &error));
    g_assert_no_error (error);
    return owner;
}

static void
native_setup_completed (GObject *owner, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;
    MMPort *port = owner;
    MMCallAudioFormat *format = owner;

    reply->count++;
    reply->success = pecm30_mm_speech_setup_audio_finish (owner, result, &port, &format, &reply->error);
    g_assert_null (port);
    g_assert_null (format);
}

static void
native_cleanup_completed (GObject *owner, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;

    reply->count++;
    reply->success = pecm30_mm_speech_cleanup_audio_finish (owner, result, &reply->error);
}

static void
native_disabled (GObject *owner, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;

    reply->count++;
    reply->success = disable_with_speech_finish (owner, result, &reply->error);
}

static void
finish_parent (gboolean success)
{
    GTask *task = g_steal_pointer (&pending_parent);

    g_assert_nonnull (task);
    if (success)
        g_task_return_boolean (task, TRUE);
    else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_FAILED, "IMS/radio disable fixture failed");
    g_object_unref (task);
    drain (NULL);
}

static void
native_activate (GObject *owner, Backend *backend)
{
    Reply reply = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &reply);
    complete_backend (backend, &proof);
    drain (NULL);
    g_assert_true (reply.success);
    g_assert_cmpuint (reply.count, ==, 1);
}

static void
test_native_default_hooks_and_cached_snapshot_are_passive (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Reply setup = {0}, cleanup = {0};
    guint initial_reads = binding_reads;
    g_autoptr(GVariant) first = NULL;
    g_autoptr(GVariant) second = NULL;

    pecm30_mm_speech_setup (owner);
    first = pecm30_mm_speech_snapshot (owner);
    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &setup);
    pecm30_mm_speech_cleanup_audio (owner, native_cleanup_completed, &cleanup);
    drain (NULL);
    g_assert_error (setup.error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED);
    g_assert_true (cleanup.success);
    second = pecm30_mm_speech_snapshot (owner);
    g_assert_true (g_variant_equal (first, second));
    g_assert_cmpuint (binding_reads, ==, initial_reads);
    g_assert_false (snapshot_flag (owner, "call-quiet-known"));
    reply_clear (&setup);
    pecm30_mm_speech_dispose (owner);
}

static void
test_native_bind_rejects_changed_missing_or_invalid_provider_without_taking_child (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Backend backend = {.valid = TRUE};
    Pecm30SpeechScope scope = {.binding = "physical-owner-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    Pecm30SpeechBackendOps incomplete = ops;
    g_autoptr(GError) error = NULL;

    for (guint scenario = 0; scenario < 3; scenario++) {
        physical_binding = scenario ? NULL : "other-provider";
        incomplete.stop = scenario == 2 ? NULL : ops.stop;
        g_assert_false (pecm30_mm_speech_bind (owner, &scope, &incomplete, &backend, backend_destroy, &error));
        g_assert_nonnull (error);
        g_clear_error (&error);
        g_assert_cmpuint (backend.destroyed, ==, 0);
        g_assert_false (snapshot_flag (owner, "backend-attached"));
    }
    physical_binding = "physical-owner-test";
    g_assert_true (pecm30_mm_speech_bind (owner, &scope, &ops, &backend, backend_destroy, &error));
    g_assert_false (pecm30_mm_speech_bind (owner, &scope, &ops, &backend, backend_destroy, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (backend.destroyed, ==, 0);
    g_clear_object (&owner);
    g_assert_cmpuint (backend.destroyed, ==, 1);
}

static void
test_native_physical_change_before_or_after_start_blocks_ready (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = native_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        if (!scenario)
            physical_binding = "other-provider";
        pecm30_mm_speech_setup_audio (owner, native_setup_completed, &reply);
        if (scenario) {
            physical_binding = "other-provider";
            complete_backend (&backend, &proof);
        }
        drain (NULL);
        g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_FAILED);
        g_assert_cmpuint (backend.starts, ==, scenario);
        g_assert_cmpuint (backend.stop_requests, ==, scenario);
        g_assert_false (snapshot_flag (owner, "audio-ready"));
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        reply_clear (&reply);
    }
    physical_binding = "physical-owner-test";
}

static void
test_native_snapshot_performs_no_binding_or_backend_reads (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    guint initial_reads = binding_reads;

    physical_binding = NULL;
    for (guint iteration = 0; iteration < 5; iteration++) {
        g_autoptr(GVariant) status = pecm30_mm_speech_snapshot (owner);

        g_assert_nonnull (status);
    }
    g_assert_cmpuint (binding_reads, ==, initial_reads);
    g_assert_cmpuint (backend.starts + backend.stops + backend.finishes, ==, 0);
    physical_binding = "physical-owner-test";
}

static void
test_disable_waits_for_actual_stop_and_blocks_setup_until_parent_completion (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    Reply disabled = {0}, retry = {0};
    Pecm30SpeechProof proof = proof_for (FALSE, 1, 2);

    native_activate (owner, &backend);
    disable_with_speech (owner, NULL, native_disabled, &disabled);
    g_assert_cmpuint (backend.stops, ==, 1);
    g_assert_cmpuint (parent_disables, ==, 0);
    g_assert_true (snapshot_flag (owner, "start-inhibited"));
    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &retry);
    drain (NULL);
    g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (backend.starts, ==, 1);
    reply_clear (&retry);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (snapshot_flag (owner, "call-quiet-known"));
    g_assert_cmpuint (parent_disables, ==, 1);
    g_assert_cmpuint (disabled.count, ==, 0);
    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &retry);
    drain (NULL);
    g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (backend.starts, ==, 1);
    reply_clear (&retry);
    finish_parent (TRUE);
    g_assert_true (disabled.success);
    g_assert_false (snapshot_flag (owner, "start-inhibited"));
}

static void
test_disable_during_start_requires_on_then_off_not_just_cancellation (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    Reply setup = {0}, disabled = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &setup);
    disable_with_speech (owner, NULL, native_disabled, &disabled);
    drain (NULL);
    g_assert_error (setup.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (backend.stop_requests, ==, 1);
    g_assert_cmpuint (backend.stops + parent_disables, ==, 0);
    proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED;
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (backend.stops, ==, 1);
    g_assert_cmpuint (parent_disables, ==, 0);
    proof = proof_for (FALSE, 1, 2);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (parent_disables, ==, 1);
    finish_parent (TRUE);
    g_assert_true (disabled.success);
    reply_clear (&setup);
}

static void
test_disable_failure_bad_proof_or_scope_change_never_reaches_parent (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = native_owner (&backend);
        Reply disabled = {0};
        Pecm30SpeechProof proof = proof_for (FALSE, 1, 2);

        native_activate (owner, &backend);
        disable_with_speech (owner, NULL, native_disabled, &disabled);
        if (scenario == 1)
            proof.route_enabled = TRUE;
        if (scenario == 2)
            physical_binding = "other-provider";
        complete_backend (&backend, scenario ? &proof : NULL);
        drain (NULL);
        g_assert_false (disabled.success);
        g_assert_nonnull (disabled.error);
        g_assert_cmpuint (parent_disables, ==, 0);
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        g_assert_false (snapshot_flag (owner, "start-inhibited"));
        reply_clear (&disabled);
    }
    physical_binding = "physical-owner-test";
}

static void
test_disable_deadline_and_late_stop_do_not_disable_radio (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    Reply disabled = {0};
    Pecm30SpeechProof proof = proof_for (FALSE, 1, 2);

    native_activate (owner, &backend);
    disable_with_speech (owner, NULL, native_disabled, &disabled);
    g_source_set_ready_time (speech_get (owner)->operation->deadline, 0);
    drain (NULL);
    g_assert_error (disabled.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_cmpuint (parent_disables, ==, 0);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (parent_disables, ==, 0);
    g_assert_false (snapshot_flag (owner, "call-quiet-known"));
    reply_clear (&disabled);
}

static void
test_disable_cancellation_before_cleanup_has_no_effect (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    Reply disabled = {0};

    native_activate (owner, &backend);
    g_cancellable_cancel (cancellable);
    disable_with_speech (owner, cancellable, native_disabled, &disabled);
    drain (NULL);
    g_assert_error (disabled.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (backend.stops + parent_disables, ==, 0);
    g_assert_true (snapshot_flag (owner, "audio-ready"));
    g_assert_false (snapshot_flag (owner, "start-inhibited"));
    reply_clear (&disabled);
}

static void
test_disable_cancellation_during_cleanup_still_drains_stop (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    Reply disabled = {0};
    Pecm30SpeechProof proof = proof_for (FALSE, 1, 2);

    native_activate (owner, &backend);
    disable_with_speech (owner, cancellable, native_disabled, &disabled);
    g_cancellable_cancel (cancellable);
    drain (NULL);
    g_assert_cmpuint (disabled.count + parent_disables, ==, 0);
    g_assert_true (snapshot_flag (owner, "start-inhibited"));
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_error (disabled.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (parent_disables, ==, 0);
    g_assert_true (snapshot_flag (owner, "call-quiet-known"));
    g_assert_false (snapshot_flag (owner, "start-inhibited"));
    reply_clear (&disabled);
}

static void
test_parent_failure_is_reported_without_faking_speech_fault_or_radio_success (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    Reply disabled = {0};

    disable_with_speech (owner, NULL, native_disabled, &disabled);
    drain (NULL);
    g_assert_cmpuint (parent_disables, ==, 1);
    g_assert_false (snapshot_flag (owner, "call-quiet-known"));
    finish_parent (FALSE);
    g_assert_error (disabled.error, G_IO_ERROR, G_IO_ERROR_FAILED);
    g_assert_false (snapshot_flag (owner, "start-inhibited"));
    assert_mode (owner, "idle");
    reply_clear (&disabled);
}

static void
test_nested_disable_guards_are_balanced_and_do_not_claim_quiet (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    g_autoptr(GError) error = NULL;
    Reply setup = {0};

    g_assert_true (pecm30_speech_lifecycle_inhibit_start (owner, &error));
    g_assert_true (pecm30_speech_lifecycle_inhibit_start (owner, &error));
    pecm30_speech_lifecycle_uninhibit_start (owner);
    pecm30_mm_speech_setup_audio (owner, native_setup_completed, &setup);
    drain (NULL);
    g_assert_error (setup.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (backend.starts, ==, 0);
    g_assert_false (snapshot_flag (owner, "call-quiet-known"));
    pecm30_speech_lifecycle_uninhibit_start (owner);
    g_assert_false (snapshot_flag (owner, "start-inhibited"));
    reply_clear (&setup);
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/mm-speech/default-passive", test_native_default_hooks_and_cached_snapshot_are_passive);
    g_test_add_func ("/mm-speech/bind-ownership", test_native_bind_rejects_changed_missing_or_invalid_provider_without_taking_child);
    g_test_add_func ("/mm-speech/physical-binding", test_native_physical_change_before_or_after_start_blocks_ready);
    g_test_add_func ("/mm-speech/cached-readonly", test_native_snapshot_performs_no_binding_or_backend_reads);
    g_test_add_func ("/mm-speech/disable-start-inhibitor", test_disable_waits_for_actual_stop_and_blocks_setup_until_parent_completion);
    g_test_add_func ("/mm-speech/disable-during-start", test_disable_during_start_requires_on_then_off_not_just_cancellation);
    g_test_add_func ("/mm-speech/disable-stop-failures", test_disable_failure_bad_proof_or_scope_change_never_reaches_parent);
    g_test_add_func ("/mm-speech/disable-deadline-late", test_disable_deadline_and_late_stop_do_not_disable_radio);
    g_test_add_func ("/mm-speech/disable-cancel-before", test_disable_cancellation_before_cleanup_has_no_effect);
    g_test_add_func ("/mm-speech/disable-cancel-during", test_disable_cancellation_during_cleanup_still_drains_stop);
    g_test_add_func ("/mm-speech/disable-parent-error", test_parent_failure_is_reported_without_faking_speech_fault_or_radio_success);
    g_test_add_func ("/mm-speech/nested-guards", test_nested_disable_guards_are_balanced_and_do_not_claim_quiet);
    return g_test_run ();
}
