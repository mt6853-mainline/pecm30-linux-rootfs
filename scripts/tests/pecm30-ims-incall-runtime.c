#include "mm-speech-fixture.inc"

typedef GObject MMCallList;
typedef enum {
    MM_CALL_STATE_UNKNOWN, MM_CALL_STATE_DIALING, MM_CALL_STATE_RINGING_IN,
    MM_CALL_STATE_RINGING_OUT, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_HELD,
    MM_CALL_STATE_WAITING, MM_CALL_STATE_TERMINATED
} MMBaseCall;
typedef void (*MMCallListForeachFunc) (MMBaseCall *, gpointer);
static MMBaseCall calls[2];
static GQuark in_call_event_context_quark;
static struct {
    __typeof__ (pecm30_mm_speech_setup_audio) *setup_in_call_audio_channel;
    __typeof__ (pecm30_mm_speech_setup_audio_finish) *setup_in_call_audio_channel_finish;
    __typeof__ (pecm30_mm_speech_cleanup_audio) *cleanup_in_call_audio_channel;
    __typeof__ (pecm30_mm_speech_cleanup_audio_finish) *cleanup_in_call_audio_channel_finish;
    __typeof__ (pecm30_mm_speech_setup_audio) *setup_in_call_unsolicited_events;
    __typeof__ (pecm30_mm_speech_cleanup_audio_finish) *setup_in_call_unsolicited_events_finish;
    __typeof__ (pecm30_mm_speech_cleanup_audio) *cleanup_in_call_unsolicited_events;
    __typeof__ (pecm30_mm_speech_cleanup_audio_finish) *cleanup_in_call_unsolicited_events_finish;
} voice = {
    pecm30_mm_speech_setup_audio, pecm30_mm_speech_setup_audio_finish,
    pecm30_mm_speech_cleanup_audio, pecm30_mm_speech_cleanup_audio_finish,
    NULL, NULL, NULL, NULL
};

static void
mm_call_list_foreach (MMCallList *list, MMCallListForeachFunc function, gpointer data)
{
    for (guint index = 0; index < G_N_ELEMENTS (calls); index++)
        function (&calls[index], data);
}

#define IN_CALL_EVENT_CONTEXT_TAG "voice-in-call-event-context-tag"
#define MM_IFACE_MODEM_VOICE_GET_IFACE(owner) (&voice)
#define g_object_get(owner, key, target, end) (*(target) = g_object_ref (owner))
#define mm_obj_dbg(owner, ...) ((void) 0)
#define mm_obj_warn(owner, ...) g_test_message (__VA_ARGS__)
#define mm_base_call_get_state(call) (*(call))
#define mm_base_call_change_audio_settings(call, port, format) ((void) (port), (void) (format))
#define setup_call_list_polling(...) ((void) 0)
#include "incall-actual.inc"
#undef g_object_get

static void
update (GObject *owner, MMBaseCall first, MMBaseCall second)
{
    calls[0] = first;
    calls[1] = second;
    call_state_changed (owner);
    drain (NULL);
}

static void
acknowledge (Backend *backend, gboolean setup)
{
    Pecm30SpeechProof proof = proof_for (setup, backend->starts, backend->starts + backend->stops);

    complete_backend (backend, &proof);
    drain (NULL);
}

static void
idle_after (GObject *owner, Backend *backend, guint requests, guint cancelled)
{
    InCallEventContext *ctx = get_in_call_event_context (owner);

    g_assert_null (backend->pending);
    g_assert_null (ctx->setup_cancellable);
    g_assert_null (ctx->cleanup_cancellable);
    g_assert_false (ctx->in_call_state);
    g_assert_cmpuint (ctx->check_id, ==, 0);
    g_assert_cmpuint (backend->stop_requests, ==, requests);
    g_assert_cmpuint (backend->starts, ==, backend->stops + cancelled);
    g_assert_cmpint (speech_get (owner)->mode, ==, SPEECH_IDLE);
}

static void
ended_during_setup (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);

    update (owner, MM_CALL_STATE_DIALING, MM_CALL_STATE_UNKNOWN);
    g_assert_cmpuint (backend.starts, ==, 1);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_RINGING_IN);
    g_assert_cmpuint (backend.stops, ==, 0);
    acknowledge (&backend, TRUE);
    g_assert_cmpuint (backend.stops, ==, 1);
    acknowledge (&backend, FALSE);
    idle_after (owner, &backend, 1, 0);
}

static void
active_during_cleanup (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);

    update (owner, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_WAITING);
    acknowledge (&backend, TRUE);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_RINGING_IN);
    g_assert_cmpuint (backend.stops, ==, 1);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_ACTIVE);
    g_assert_cmpuint (backend.starts, ==, 1);
    acknowledge (&backend, FALSE);
    g_assert_cmpuint (backend.starts, ==, 2);
    acknowledge (&backend, TRUE);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_TERMINATED);
    acknowledge (&backend, FALSE);
    idle_after (owner, &backend, 0, 0);
}

static void
only_latest_list_matters (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);

    update (owner, MM_CALL_STATE_RINGING_IN, MM_CALL_STATE_WAITING);
    g_assert_cmpuint (backend.starts, ==, 0);
    update (owner, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_WAITING);
    calls[0] = MM_CALL_STATE_TERMINATED;
    call_state_changed (owner);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_HELD);
    acknowledge (&backend, TRUE);
    g_assert_cmpuint (backend.stops, ==, 0);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_TERMINATED);
    update (owner, MM_CALL_STATE_RINGING_OUT, MM_CALL_STATE_TERMINATED);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_TERMINATED);
    acknowledge (&backend, FALSE);
    g_assert_cmpuint (backend.starts, ==, 1);
    idle_after (owner, &backend, 0, 0);
}

static void
withdraw_before_ack (void)
{
    for (guint published = 0; published <= 1; published++) {
        Backend backend = {0};
        g_autoptr(GObject) owner = native_owner (&backend);
        InCallEventContext *ctx = get_in_call_event_context (owner);
        Pecm30SpeechProof proof = proof_for (FALSE, 1, 1);

        update (owner, MM_CALL_STATE_RINGING_OUT, MM_CALL_STATE_WAITING);
        update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_WAITING);
        update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_TERMINATED);
        g_assert_cmpuint (backend.stop_requests, ==, 1);
        g_assert_cmpuint (backend.stops, ==, 0);
        g_assert_nonnull (ctx->cleanup_cancellable);
        g_assert_false (ctx->in_call_state);
        g_assert_cmpint (speech_get (owner)->mode, ==, SPEECH_STARTING);
        proof.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED;
        if (!published) {
            proof.call.flags |= PECM30_SPEECH_CALL_ON_CANCELLED;
            proof.call.last_ack_id = 0;
        }
        complete_backend (&backend, &proof);
        drain (NULL);
        idle_after (owner, &backend, 1, 1);
    }
}

static void
withdraw_on_ready_tick (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    Pecm30SpeechProof proof = proof_for (TRUE, 1, 1);

    update (owner, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_WAITING);
    complete_backend (&backend, &proof);
    calls[0] = MM_CALL_STATE_TERMINATED;
    call_state_changed (owner);
    g_assert_true (g_main_context_iteration (NULL, FALSE));
    g_assert_cmpuint (backend.stop_requests, ==, 1);
    drain (NULL);
    g_assert_cmpuint (backend.stops, ==, 1);
    acknowledge (&backend, FALSE);
    idle_after (owner, &backend, 1, 0);
}

static void
new_call_after_withdrawal (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);

    update (owner, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_WAITING);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_WAITING);
    g_assert_cmpuint (backend.stop_requests, ==, 1);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_ACTIVE);
    acknowledge (&backend, TRUE);
    g_assert_cmpuint (backend.starts, ==, 1);
    g_assert_cmpuint (backend.stops, ==, 1);
    acknowledge (&backend, FALSE);
    g_assert_cmpuint (backend.starts, ==, 2);
    acknowledge (&backend, TRUE);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_TERMINATED);
    acknowledge (&backend, FALSE);
    idle_after (owner, &backend, 1, 0);
}

static GTask *pending_events;
static guint event_cleanup_count;

static void
defer_events (MMIfaceModemVoice *owner, GAsyncReadyCallback callback, gpointer data)
{
    g_assert_null (pending_events);
    pending_events = g_task_new (owner, NULL, callback, data);
}

static void
cleanup_events (MMIfaceModemVoice *owner, GAsyncReadyCallback callback, gpointer data)
{
    g_autoptr(GTask) task = g_task_new (owner, NULL, callback, data);

    g_assert_null (pending_events);
    event_cleanup_count++;
    g_task_return_boolean (task, TRUE);
}

static gboolean
finish_events (MMIfaceModemVoice *owner, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static void
ended_during_events (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);
    g_autoptr(GTask) events = NULL;

    event_cleanup_count = 0;
    voice.setup_in_call_unsolicited_events = defer_events;
    voice.setup_in_call_unsolicited_events_finish = finish_events;
    voice.cleanup_in_call_unsolicited_events = cleanup_events;
    voice.cleanup_in_call_unsolicited_events_finish = finish_events;
    update (owner, MM_CALL_STATE_DIALING, MM_CALL_STATE_WAITING);
    g_assert_nonnull (pending_events);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_WAITING);
    g_assert_cmpuint (event_cleanup_count, ==, 0);
    events = g_steal_pointer (&pending_events);
    g_task_return_boolean (events, TRUE);
    drain (NULL);
    g_assert_cmpuint (event_cleanup_count, ==, 1);
    g_assert_cmpuint (backend.starts, ==, 0);
    idle_after (owner, &backend, 0, 0);
    voice.setup_in_call_unsolicited_events = NULL;
    voice.setup_in_call_unsolicited_events_finish = NULL;
    voice.cleanup_in_call_unsolicited_events = NULL;
    voice.cleanup_in_call_unsolicited_events_finish = NULL;
}

static void
legacy_waits_for_completion (void)
{
    Backend backend = {0};
    g_autoptr(GObject) owner = native_owner (&backend);

    g_object_set_data (owner, "mm-voice-early-cleanup-v1", NULL);
    update (owner, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_WAITING);
    update (owner, MM_CALL_STATE_TERMINATED, MM_CALL_STATE_WAITING);
    g_assert_cmpuint (backend.stop_requests, ==, 0);
    acknowledge (&backend, TRUE);
    acknowledge (&backend, FALSE);
    idle_after (owner, &backend, 0, 0);
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/incall/withdraw-before-ack", withdraw_before_ack);
    g_test_add_func ("/incall/withdraw-replaced", new_call_after_withdrawal);
    g_test_add_func ("/incall/withdraw-ready-tick", withdraw_on_ready_tick);
    g_test_add_func ("/incall/legacy", legacy_waits_for_completion);
    g_test_add_func ("/incall/ended-before-audio", ended_during_events);
    g_test_add_func ("/incall/ended-during-setup", ended_during_setup);
    g_test_add_func ("/incall/active-during-cleanup", active_during_cleanup);
    g_test_add_func ("/incall/latest-list", only_latest_list_matters);
    return g_test_run ();
}
