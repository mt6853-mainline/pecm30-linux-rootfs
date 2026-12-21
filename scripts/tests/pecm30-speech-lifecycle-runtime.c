#include <gio/gio.h>
#include "pecm30-speech-lifecycle.c"

typedef struct {
    GTask *pending;
    GAsyncReadyCallback callback;
    gpointer user_data;
    guint starts;
    guint stops;
    guint stop_requests;
    guint finishes;
    guint destroyed;
    gboolean valid;
    GThread *finish_thread;
} Backend;

typedef struct {
    guint count;
    gboolean success;
    GError *error;
} Reply;

static gboolean
backend_validate (gpointer data, const Pecm30SpeechScope *scope, GError **error)
{
    Backend *backend = data;

    g_assert_cmpstr (scope->binding, ==, "physical-owner-test");
    if (!backend->valid)
        return speech_error (error, G_IO_ERROR_FAILED, "Physical scope changed");
    return TRUE;
}

static void
backend_begin (Backend *backend, GAsyncReadyCallback callback, gpointer user_data)
{
    g_assert_null (backend->pending);
    backend->pending = g_task_new (NULL, NULL, NULL, NULL);
    backend->callback = callback;
    backend->user_data = user_data;
}

static void
backend_start (gpointer data, const Pecm30SpeechScope *scope, GAsyncReadyCallback callback, gpointer user_data)
{
    Backend *backend = data;

    backend->starts++;
    backend_begin (backend, callback, user_data);
}

static void
backend_stop (gpointer data, const Pecm30SpeechScope *scope, const Pecm30SpeechProof *active,
              GAsyncReadyCallback callback, gpointer user_data)
{
    Backend *backend = data;

    g_assert_cmpuint (active->call.phase, ==, PECM30_SPEECH_CALL_ACTIVE);
    backend->stops++;
    backend_begin (backend, callback, user_data);
}

static gboolean
backend_finish (gpointer data, GAsyncResult *result, Pecm30SpeechProof *proof, GError **error)
{
    Backend *backend = data;
    g_autofree Pecm30SpeechProof *value = g_task_propagate_pointer (G_TASK (result), error);

    backend->finishes++;
    backend->finish_thread = g_thread_self ();
    if (!value)
        return FALSE;
    *proof = *value;
    return TRUE;
}

static void
backend_request_stop (gpointer data)
{
    Backend *backend = data;

    backend->stop_requests++;
}

static void
backend_destroy (gpointer data)
{
    Backend *backend = data;

    backend->destroyed++;
}

static const Pecm30SpeechBackendOps ops = {
    .validate = backend_validate, .start = backend_start, .start_finish = backend_finish,
    .request_stop = backend_request_stop, .stop = backend_stop, .stop_finish = backend_finish,
};

static void
drain (GMainContext *context)
{
    while (g_main_context_pending (context))
        g_main_context_iteration (context, FALSE);
}

static GObject *
new_owner (Backend *backend)
{
    GObject *owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechScope scope = {.binding = "physical-owner-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    g_autoptr(GError) error = NULL;

    backend->valid = TRUE;
    g_assert_true (pecm30_speech_lifecycle_bind (owner, &scope, &ops, backend, backend_destroy, &error));
    g_assert_no_error (error);
    return owner;
}

static Pecm30SpeechProof
proof_for (gboolean starting, guint64 call_id, guint64 transaction_id)
{
    Pecm30SpeechProof proof = {0};

    proof.call = (struct pecm30_speech_call_request){.version = 1, .epoch = 3, .generation = 9,
        .flags = PECM30_SPEECH_CALL_MANAGED, .phase = starting ? PECM30_SPEECH_CALL_ACTIVE : PECM30_SPEECH_CALL_IDLE,
        .timeout_ms = 300, .call_id = call_id, .transaction_id = transaction_id,
        .last_ack_id = starting ? 0xaf20 : 0xaf21};
    proof.memory = (struct pecm30_speech_shm_request){.version = 1, .epoch = 3, .generation = 9,
        .flags = starting ? 31 : 19, .header_version = 0xaa55, .modem_version = 0x3000};
    proof.playback_open = proof.capture_open = proof.playback_running = proof.capture_running = starting;
    proof.route_enabled = proof.parameters_verified = starting;
    return proof;
}

static void
complete_backend (Backend *backend, const Pecm30SpeechProof *proof)
{
    GTask *task = g_steal_pointer (&backend->pending);
    GAsyncReadyCallback callback = backend->callback;
    gpointer user_data = backend->user_data;

    g_assert_nonnull (task);
    backend->callback = NULL;
    backend->user_data = NULL;
    if (proof)
        g_task_return_pointer (task, g_memdup2 (proof, sizeof (*proof)), g_free);
    else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_FAILED, "Actual backend operation failed");
    callback (NULL, G_ASYNC_RESULT (task), user_data);
    g_object_unref (task);
}

static void
completed (GObject *owner, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;

    reply->count++;
    reply->success = pecm30_speech_lifecycle_finish (owner, result, &reply->error);
}

static void
reply_clear (Reply *reply)
{
    g_clear_error (&reply->error);
    memset (reply, 0, sizeof (*reply));
}

static gboolean
snapshot_flag (GObject *owner, const gchar *key)
{
    g_autoptr(GVariant) status = pecm30_speech_lifecycle_snapshot (owner);
    gboolean value;

    g_assert_true (g_variant_lookup (status, key, "b", &value));
    return value;
}

static void
assert_mode (GObject *owner, const gchar *expected)
{
    g_autoptr(GVariant) status = pecm30_speech_lifecycle_snapshot (owner);
    const gchar *mode;

    g_assert_true (g_variant_lookup (status, "phase", "&s", &mode));
    g_assert_cmpstr (mode, ==, expected);
}

static void
test_default_passive (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Reply start = {0}, stop = {0};

    pecm30_speech_lifecycle_setup (owner);
    pecm30_speech_lifecycle_setup (owner);
    pecm30_speech_lifecycle_start (owner, completed, &start);
    pecm30_speech_lifecycle_stop (owner, completed, &stop);
    drain (NULL);
    g_assert_cmpuint (start.count, ==, 1);
    g_assert_error (start.error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED);
    g_assert_true (stop.success);
    g_assert_false (snapshot_flag (owner, "backend-attached"));
    g_assert_false (snapshot_flag (owner, "attempted"));
    g_assert_false (snapshot_flag (owner, "audio-ready"));
    g_assert_false (snapshot_flag (owner, "call-quiet-known"));
    reply_clear (&start);
}

static void
test_coalesced_start_stop_and_second_call (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = new_owner (&backend);
    Reply start = {0}, second = {0}, stop = {0}, stop_second = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_speech_lifecycle_start (owner, completed, &start);
    pecm30_speech_lifecycle_start (owner, completed, &second);
    g_assert_cmpuint (backend.starts, ==, 1);
    g_assert_false (snapshot_flag (owner, "audio-ready"));
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (start.success && second.success);
    g_assert_true (snapshot_flag (owner, "audio-ready"));
    pecm30_speech_lifecycle_stop (owner, completed, &stop);
    pecm30_speech_lifecycle_stop (owner, completed, &stop_second);
    g_assert_cmpuint (backend.stops, ==, 1);
    proof = proof_for (FALSE, 1, 2);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (stop.success && stop_second.success);
    g_assert_true (snapshot_flag (owner, "call-quiet-known"));
    g_assert_false (snapshot_flag (owner, "normal-channel-release-supported"));
    reply_clear (&start);
    reply_clear (&stop);
    pecm30_speech_lifecycle_start (owner, completed, &start);
    proof = proof_for (TRUE, 2, 3);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (start.success);
    pecm30_speech_lifecycle_stop (owner, completed, &stop);
    proof = proof_for (FALSE, 2, 4);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (stop.success);
    g_clear_object (&owner);
    g_assert_cmpuint (backend.destroyed, ==, 1);
}

static void
test_invalid_start_and_stop_proofs_never_publish_ready_or_quiet (void)
{
    for (guint scenario = 0; scenario < 16; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        pecm30_speech_lifecycle_start (owner, completed, &reply);
        switch (scenario) {
        case 0: proof.call.phase = PECM30_SPEECH_CALL_ON_WAIT; break;
        case 1: proof.call.epoch++; break;
        case 2: proof.call.generation++; break;
        case 3: proof.call.pending_id = 0x2f20; break;
        case 4: proof.call.last_ack_id = 0xaf00; break;
        case 5: proof.call.flags |= 0x8000; break;
        case 6: proof.playback_open = FALSE; break;
        case 7: proof.capture_running = FALSE; break;
        case 8: proof.route_enabled = FALSE; break;
        case 9: proof.parameters_verified = FALSE; break;
        case 10: proof.memory.data = 0x1234; break;
        case 11: proof.memory.flags &= ~PECM30_SPEECH_SHM_VOICE_STARTED; break;
        case 12: proof.call.call_id = 0; break;
        case 13: proof.call.transaction_id = 0; break;
        case 14: proof.call.timeout_ms = 0; break;
        case 15: proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED; break;
        }
        complete_backend (&backend, &proof);
        drain (NULL);
        g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
        assert_mode (owner, "faulted");
        g_assert_false (snapshot_flag (owner, "audio-ready"));
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        g_assert_cmpuint (backend.stop_requests, ==, 1);
        reply_clear (&reply);
    }
    for (guint scenario = 0; scenario < 10; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        pecm30_speech_lifecycle_start (owner, completed, &reply);
        complete_backend (&backend, &proof);
        drain (NULL);
        reply_clear (&reply);
        pecm30_speech_lifecycle_stop (owner, completed, &reply);
        proof = proof_for (FALSE, 1, 2);
        switch (scenario) {
        case 0: proof.call.phase = PECM30_SPEECH_CALL_ACTIVE; break;
        case 1: proof.call.last_ack_id = 0xaf20; break;
        case 2: proof.call.call_id++; break;
        case 3: proof.call.transaction_id = 1; break;
        case 4: proof.playback_open = TRUE; break;
        case 5: proof.capture_running = TRUE; break;
        case 6: proof.route_enabled = TRUE; break;
        case 7: proof.memory.flags |= PECM30_SPEECH_SHM_VOICE_STARTED; break;
        case 8: proof.memory.write_index = 1; break;
        case 9: proof.call.flags |= PECM30_SPEECH_CALL_LAST_ASYNC; break;
        }
        complete_backend (&backend, &proof);
        drain (NULL);
        g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        reply_clear (&reply);
    }
}

static void
test_start_stop_start_race_waits_for_real_stop_and_allocates_new_call (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = new_owner (&backend);
    Reply original = {0}, cleanup = {0}, next = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_speech_lifecycle_start (owner, completed, &original);
    pecm30_speech_lifecycle_stop (owner, completed, &cleanup);
    pecm30_speech_lifecycle_start (owner, completed, &next);
    drain (NULL);
    g_assert_error (original.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (backend.stop_requests, ==, 1);
    g_assert_cmpuint (backend.stops, ==, 0);
    proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED;
    complete_backend (&backend, &proof);
    drain (NULL);
    assert_mode (owner, "stopping");
    g_assert_cmpuint (cleanup.count + next.count, ==, 0);
    proof = proof_for (FALSE, 1, 2);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (cleanup.success);
    g_assert_cmpuint (backend.starts, ==, 2);
    g_assert_cmpuint (next.count, ==, 0);
    proof = proof_for (TRUE, 2, 3);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (next.success);
    g_assert_true (snapshot_flag (owner, "audio-ready"));
    reply_clear (&original);
}

static void
test_deadline_late_completion_and_scope_change_never_clear_fault (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = new_owner (&backend);
    Reply start = {0}, retry = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);
    SpeechLifecycle *lifecycle;

    pecm30_speech_lifecycle_start (owner, completed, &start);
    lifecycle = speech_get (owner);
    g_assert_false (g_source_is_destroyed (lifecycle->operation->deadline));
    g_source_set_ready_time (lifecycle->operation->deadline, 0);
    drain (NULL);
    g_assert_error (start.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    assert_mode (owner, "faulted");
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (backend.finishes, ==, 1);
    g_assert_false (snapshot_flag (owner, "audio-ready"));
    g_assert_false (snapshot_flag (owner, "operation-pending"));
    pecm30_speech_lifecycle_start (owner, completed, &retry);
    drain (NULL);
    g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_FAILED);
    g_assert_cmpuint (backend.starts, ==, 1);
    reply_clear (&start);
    reply_clear (&retry);
    g_clear_object (&owner);
    backend = (Backend){0};
    owner = new_owner (&backend);
    pecm30_speech_lifecycle_start (owner, completed, &start);
    backend.valid = FALSE;
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_error (start.error, G_IO_ERROR, G_IO_ERROR_FAILED);
    g_assert_false (snapshot_flag (owner, "audio-ready"));
    reply_clear (&start);
}

static void
test_dispose_retains_backend_until_late_finish_without_resurrecting_owner (void)
{
    Backend backend = {0};
    GObject *owner = new_owner (&backend);
    Reply reply = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_speech_lifecycle_start (owner, completed, &reply);
    pecm30_speech_lifecycle_dispose (owner);
    drain (NULL);
    g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    assert_mode (owner, "disposed");
    g_assert_false (snapshot_flag (owner, "audio-ready"));
    g_object_unref (owner);
    g_assert_cmpuint (backend.destroyed, ==, 0);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (backend.finishes, ==, 1);
    g_assert_cmpuint (backend.destroyed, ==, 1);
    reply_clear (&reply);
}

typedef struct {
    Backend *backend;
    Pecm30SpeechProof proof;
} WorkerCompletion;

static gpointer
complete_from_worker (gpointer data)
{
    WorkerCompletion *completion = data;

    complete_backend (completion->backend, &completion->proof);
    return NULL;
}

static void
test_private_context_and_worker_completion_stay_on_owner_context (void)
{
    g_autoptr(GMainContext) context = g_main_context_new ();
    Backend backend = {0};
    GObject *owner;
    Reply reply = {0};
    WorkerCompletion completion = {.backend = &backend, .proof = proof_for (TRUE, 1, 1)};
    GThread *worker;

    g_main_context_push_thread_default (context);
    owner = new_owner (&backend);
    pecm30_speech_lifecycle_start (owner, completed, &reply);
    worker = g_thread_new ("speech-completion", complete_from_worker, &completion);
    g_thread_join (worker);
    g_assert_null (backend.finish_thread);
    drain (NULL);
    g_assert_cmpuint (reply.count, ==, 0);
    drain (context);
    g_assert_true (reply.success);
    g_assert_true (backend.finish_thread == g_thread_self ());
    pecm30_speech_lifecycle_dispose (owner);
    g_object_unref (owner);
    drain (context);
    g_main_context_pop_thread_default (context);
}

static void
test_finalize_active_requests_stop_but_idle_does_not (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        Backend backend = {0};
        GObject *owner = new_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        if (scenario) {
            pecm30_speech_lifecycle_start (owner, completed, &reply);
            complete_backend (&backend, &proof);
            drain (NULL);
            g_assert_true (reply.success);
            if (scenario == 2) {
                reply_clear (&reply);
                pecm30_speech_lifecycle_stop (owner, completed, &reply);
                proof = proof_for (FALSE, 1, 2);
                complete_backend (&backend, &proof);
                drain (NULL);
                g_assert_true (reply.success);
            }
        }
        g_object_unref (owner);
        g_assert_cmpuint (backend.destroyed, ==, 1);
        g_assert_cmpuint (backend.stop_requests, ==, scenario == 1 ? 1 : 0);
    }
}

static void
test_backend_start_and_stop_failures_remain_faulted (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        pecm30_speech_lifecycle_start (owner, completed, &reply);
        if (scenario) {
            complete_backend (&backend, &proof);
            drain (NULL);
            reply_clear (&reply);
            pecm30_speech_lifecycle_stop (owner, completed, &reply);
        }
        complete_backend (&backend, NULL);
        drain (NULL);
        g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_FAILED);
        assert_mode (owner, "faulted");
        g_assert_false (snapshot_flag (owner, "audio-ready"));
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        g_assert_cmpuint (backend.stop_requests, ==, 1);
        reply_clear (&reply);
    }
}

static void
test_second_setup_during_stop_can_be_superseded_without_starting (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = new_owner (&backend);
    Reply start = {0}, stop = {0}, next = {0}, second_stop = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    pecm30_speech_lifecycle_start (owner, completed, &start);
    complete_backend (&backend, &proof);
    drain (NULL);
    pecm30_speech_lifecycle_stop (owner, completed, &stop);
    pecm30_speech_lifecycle_start (owner, completed, &next);
    pecm30_speech_lifecycle_stop (owner, completed, &second_stop);
    drain (NULL);
    g_assert_error (next.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (backend.starts, ==, 1);
    g_assert_cmpuint (backend.stops, ==, 1);
    g_assert_cmpuint (stop.count + second_stop.count, ==, 0);
    proof = proof_for (FALSE, 1, 2);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_true (stop.success && second_stop.success);
    g_assert_cmpuint (backend.starts, ==, 1);
    g_assert_true (snapshot_flag (owner, "call-quiet-known"));
    reply_clear (&next);
}

static void
test_cached_active_and_idle_requests_revalidate_scope (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        pecm30_speech_lifecycle_start (owner, completed, &reply);
        complete_backend (&backend, &proof);
        drain (NULL);
        reply_clear (&reply);
        if (scenario) {
            pecm30_speech_lifecycle_stop (owner, completed, &reply);
            proof = proof_for (FALSE, 1, 2);
            complete_backend (&backend, &proof);
            drain (NULL);
            reply_clear (&reply);
        }
        backend.valid = FALSE;
        if (scenario)
            pecm30_speech_lifecycle_stop (owner, completed, &reply);
        else
            pecm30_speech_lifecycle_start (owner, completed, &reply);
        drain (NULL);
        g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_FAILED);
        assert_mode (owner, "faulted");
        g_assert_false (snapshot_flag (owner, "call-quiet-known"));
        g_assert_cmpuint (backend.stop_requests, ==, 1);
        reply_clear (&reply);
    }
}

static void
test_invalid_and_rebound_backends_keep_caller_ownership (void)
{
    Backend backend = {.valid = TRUE};
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechScope scope = {.binding = "physical-owner-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    Pecm30SpeechBackendOps invalid = ops;
    g_autoptr(GError) error = NULL;

    invalid.stop_finish = NULL;
    g_assert_false (pecm30_speech_lifecycle_bind (owner, &scope, &invalid, &backend, backend_destroy, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    g_clear_error (&error);
    scope.timeout_ms = 99;
    g_assert_false (pecm30_speech_lifecycle_bind (owner, &scope, &ops, &backend, backend_destroy, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    g_clear_error (&error);
    scope.timeout_ms = 1000;
    g_assert_true (pecm30_speech_lifecycle_bind (owner, &scope, &ops, &backend, backend_destroy, &error));
    g_assert_false (pecm30_speech_lifecycle_bind (owner, &scope, &ops, &backend, backend_destroy, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (backend.destroyed, ==, 0);
    g_clear_object (&owner);
    g_assert_cmpuint (backend.destroyed, ==, 1);
}

static void
test_guard_retains_lifecycle_without_retaining_owner (void)
{
    for (guint active = 0; active < 2; active++) {
        Backend backend = {0};
        GObject *owner = new_owner (&backend);
        gpointer weak_owner = owner;
        g_autoptr(GError) error = NULL;
        Pecm30SpeechStartGuard *guard;
        Reply reply = {0};
        Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

        if (active) {
            pecm30_speech_lifecycle_start (owner, completed, &reply);
            complete_backend (&backend, &proof);
            drain (NULL);
            g_assert_true (reply.success);
        }
        guard = pecm30_speech_lifecycle_acquire_start_guard (owner, &error);
        g_assert_nonnull (guard);
        g_assert_no_error (error);
        g_object_add_weak_pointer (owner, &weak_owner);
        g_object_unref (owner);
        g_assert_null (weak_owner);
        g_assert_cmpuint (backend.destroyed, ==, 0);
        pecm30_speech_lifecycle_start_guard_free (guard);
        g_assert_cmpuint (backend.destroyed, ==, 1);
        g_assert_cmpuint (backend.stop_requests, ==, active);
    }
}

static void
test_request_results_stay_on_original_context_after_thread_default_changes (void)
{
    g_autoptr(GMainContext) context = g_main_context_new ();
    Backend backend = {0};
    GObject *owner;
    Reply start = {0}, stop = {0};
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    g_main_context_push_thread_default (context);
    owner = new_owner (&backend);
    g_main_context_pop_thread_default (context);
    pecm30_speech_lifecycle_start (owner, completed, &start);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (start.count, ==, 0);
    drain (context);
    g_assert_true (start.success);
    pecm30_speech_lifecycle_stop (owner, completed, &stop);
    proof = proof_for (FALSE, 1, 2);
    complete_backend (&backend, &proof);
    drain (NULL);
    g_assert_cmpuint (stop.count, ==, 0);
    drain (context);
    g_assert_true (stop.success);
    g_object_unref (owner);
    g_assert_cmpuint (backend.destroyed, ==, 1);
}

static void
test_clean_unpublished_cancel_needs_kernel_marker_reset_and_stopped_audio (void)
{
    for (guint variant = 0; variant < 9; variant++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply start = {0}, stop = {0};
        Pecm30SpeechProof proof = proof_for (FALSE, variant == 8 ? 0 : 1, variant == 8 ? 0 : 1);

        proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED | PECM30_SPEECH_CALL_ON_CANCELLED;
        proof.call.last_ack_id = 0;
        pecm30_speech_lifecycle_start (owner, completed, &start);
        if (variant != 1)
            pecm30_speech_lifecycle_stop (owner, completed, &stop);
        if (variant == 2)
            proof.call.flags &= ~PECM30_SPEECH_CALL_ON_CANCELLED;
        if (variant == 3)
            proof.call.phase = PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED;
        if (variant == 4)
            proof.memory.flags |= PECM30_SPEECH_SHM_PARAMS_COPIED;
        if (variant == 5)
            proof.memory.write_index = 49152;
        if (variant == 6)
            proof.playback_open = TRUE;
        if (variant == 7)
            proof.route_enabled = TRUE;
        complete_backend (&backend, &proof);
        drain (NULL);
        if (variant == 0 || variant == 8) {
            g_assert_true (stop.success);
            g_assert_true (snapshot_flag (owner, "call-quiet-known"));
            g_assert_cmpuint (backend.stops, ==, 0);
            assert_mode (owner, "idle");
            reply_clear (&start);
            pecm30_speech_lifecycle_start (owner, completed, &start);
            proof = proof_for (TRUE, 2, 2);
            complete_backend (&backend, &proof);
            drain (NULL);
            g_assert_true (start.success);
        } else {
            g_assert_false (stop.success);
            g_assert_false (snapshot_flag (owner, "call-quiet-known"));
            assert_mode (owner, "faulted");
        }
        reply_clear (&start);
        reply_clear (&stop);
    }
}

static void
test_published_start_can_stop_without_enabling_route_or_forging_unpublished_cancel (void)
{
    for (guint variant = 0; variant < 8; variant++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = new_owner (&backend);
        Reply start = {0}, stop = {0};
        Pecm30SpeechProof proof = proof_for (FALSE, 1, 2);

        proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED;
        pecm30_speech_lifecycle_start (owner, completed, &start);
        if (variant != 1)
            pecm30_speech_lifecycle_stop (owner, completed, &stop);
        if (variant == 2)
            proof.call.last_ack_id = 0;
        if (variant == 3)
            proof.call.call_id = 0;
        if (variant == 4)
            proof.call.transaction_id = 0;
        if (variant == 5)
            proof.memory.flags |= PECM30_SPEECH_SHM_VOICE_STARTED;
        if (variant == 6)
            proof.route_enabled = TRUE;
        if (variant == 7)
            proof.capture_open = TRUE;
        complete_backend (&backend, &proof);
        drain (NULL);
        if (!variant) {
            g_assert_true (stop.success);
            g_assert_true (snapshot_flag (owner, "call-quiet-known"));
            g_assert_cmpuint (backend.stops, ==, 0);
            assert_mode (owner, "idle");
        } else {
            g_assert_false (stop.success);
            assert_mode (owner, "faulted");
        }
        reply_clear (&start);
        reply_clear (&stop);
    }
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech/default-passive", test_default_passive);
    g_test_add_func ("/speech/coalesced-and-second-call", test_coalesced_start_stop_and_second_call);
    g_test_add_func ("/speech/proof-rejections", test_invalid_start_and_stop_proofs_never_publish_ready_or_quiet);
    g_test_add_func ("/speech/start-stop-start", test_start_stop_start_race_waits_for_real_stop_and_allocates_new_call);
    g_test_add_func ("/speech/deadline-scope-late", test_deadline_late_completion_and_scope_change_never_clear_fault);
    g_test_add_func ("/speech/dispose-late", test_dispose_retains_backend_until_late_finish_without_resurrecting_owner);
    g_test_add_func ("/speech/private-context-worker", test_private_context_and_worker_completion_stay_on_owner_context);
    g_test_add_func ("/speech/finalize-active", test_finalize_active_requests_stop_but_idle_does_not);
    g_test_add_func ("/speech/backend-failures", test_backend_start_and_stop_failures_remain_faulted);
    g_test_add_func ("/speech/stop-start-stop", test_second_setup_during_stop_can_be_superseded_without_starting);
    g_test_add_func ("/speech/cached-scope", test_cached_active_and_idle_requests_revalidate_scope);
    g_test_add_func ("/speech/invalid-rebind", test_invalid_and_rebound_backends_keep_caller_ownership);
    g_test_add_func ("/speech/guard-owner-lifetime", test_guard_retains_lifecycle_without_retaining_owner);
    g_test_add_func ("/speech/original-request-context", test_request_results_stay_on_original_context_after_thread_default_changes);
    g_test_add_func ("/speech/unpublished-cancel-proof", test_clean_unpublished_cancel_needs_kernel_marker_reset_and_stopped_audio);
    g_test_add_func ("/speech/published-start-stop-proof", test_published_start_can_stop_without_enabling_route_or_forging_unpublished_cancel);
    return g_test_run ();
}
