#define pecm30_speech_transport_new fake_transport_new
#define pecm30_speech_transport_inspect fake_transport_inspect
#define pecm30_speech_transport_send fake_transport_send
#define pecm30_speech_transport_send_finish fake_transport_send_finish
#define pecm30_speech_transport_copy_parameters fake_copy_parameters
#define pecm30_speech_transport_cancel fake_cancel
#define pecm30_speech_transport_reset fake_reset
#define pecm30_speech_transport_release fake_release
#define pecm30_speech_transport_close fake_transport_close
#define pecm30_speech_transport_snapshot fake_transport_snapshot
#define pecm30_speech_prepare_new fake_prepare_new
#define pecm30_speech_prepare_run fake_prepare_run
#define pecm30_speech_prepare_finish fake_prepare_finish
#define pecm30_speech_prepare_claim_idle fake_claim_idle
#define pecm30_speech_prepare_claim_idle_finish fake_claim_idle_finish
#define pecm30_speech_session_new fake_session_new
#define pecm30_speech_session_resolve fake_session_resolve
#define pecm30_speech_session_finish fake_session_finish
#define pecm30_speech_reservation_new_for_session fake_reservation_new
#define pecm30_speech_reservation_acquire fake_reservation_acquire
#define pecm30_speech_reservation_check fake_reservation_check
#define pecm30_speech_reservation_check_media_gate fake_reservation_check_media_gate
#define pecm30_speech_reservation_release fake_reservation_release
#define pecm30_speech_reservation_finish fake_reservation_finish
#define pecm30_speech_reservation_snapshot fake_reservation_snapshot
#define pecm30_speech_pcm_new fake_pcm_new
#define pecm30_speech_pcm_probe fake_pcm_probe
#define pecm30_speech_pcm_jack_output fake_jack_output
#define pecm30_speech_pcm_media_idle fake_pcm_media_idle
#define pecm30_speech_pcm_prepare fake_pcm_prepare
#define pecm30_speech_pcm_start fake_pcm_start
#define pecm30_speech_pcm_inspect fake_pcm_inspect
#define pecm30_speech_pcm_stop fake_pcm_stop
#define pecm30_speech_pcm_free fake_pcm_free
#define pecm30_speech_media_guard_new fake_guard_new
#define pecm30_speech_media_guard_try_acquire fake_guard_acquire
#define pecm30_speech_media_guard_check fake_guard_check
#define pecm30_speech_media_guard_release fake_guard_release
#define pecm30_speech_media_guard_free fake_guard_free
#define pecm30_speech_route_new fake_route_new
#define pecm30_speech_route_set_checkpoint fake_route_checkpoint
#define pecm30_speech_route_prepare fake_route_prepare
#define pecm30_speech_route_set_muted fake_route_muted
#define pecm30_speech_route_inspect fake_route_inspect
#define pecm30_speech_route_restore fake_route_restore
#define pecm30_speech_route_force_quiet fake_route_quiet
#define pecm30_speech_route_free fake_route_free
#define pecm30_speech_parameter_pool_select fake_pool_select
#include "pecm30-speech-backend.c"
#undef pecm30_speech_transport_new
#undef pecm30_speech_transport_inspect
#undef pecm30_speech_transport_send
#undef pecm30_speech_transport_send_finish
#undef pecm30_speech_transport_copy_parameters
#undef pecm30_speech_transport_cancel
#undef pecm30_speech_transport_reset
#undef pecm30_speech_transport_release
#undef pecm30_speech_transport_close
#undef pecm30_speech_transport_snapshot
#undef pecm30_speech_prepare_new
#undef pecm30_speech_prepare_run
#undef pecm30_speech_prepare_finish
#undef pecm30_speech_prepare_claim_idle
#undef pecm30_speech_prepare_claim_idle_finish
#undef pecm30_speech_session_new
#undef pecm30_speech_session_resolve
#undef pecm30_speech_session_finish
#undef pecm30_speech_reservation_new_for_session
#undef pecm30_speech_reservation_acquire
#undef pecm30_speech_reservation_check
#undef pecm30_speech_reservation_check_media_gate
#undef pecm30_speech_reservation_release
#undef pecm30_speech_reservation_finish
#undef pecm30_speech_reservation_snapshot
#undef pecm30_speech_pcm_new
#undef pecm30_speech_pcm_probe
#undef pecm30_speech_pcm_jack_output
#undef pecm30_speech_pcm_media_idle
#undef pecm30_speech_pcm_prepare
#undef pecm30_speech_pcm_start
#undef pecm30_speech_pcm_inspect
#undef pecm30_speech_pcm_stop
#undef pecm30_speech_pcm_free
#undef pecm30_speech_media_guard_new
#undef pecm30_speech_media_guard_try_acquire
#undef pecm30_speech_media_guard_check
#undef pecm30_speech_media_guard_release
#undef pecm30_speech_media_guard_free
#undef pecm30_speech_route_new
#undef pecm30_speech_route_set_checkpoint
#undef pecm30_speech_route_prepare
#undef pecm30_speech_route_set_muted
#undef pecm30_speech_route_inspect
#undef pecm30_speech_route_restore
#undef pecm30_speech_route_force_quiet
#undef pecm30_speech_route_free
#undef pecm30_speech_parameter_pool_select

extern __typeof__ (fake_transport_new) pecm30_speech_transport_new;
extern __typeof__ (fake_session_new) pecm30_speech_session_new;
extern __typeof__ (fake_reservation_new) pecm30_speech_reservation_new_for_session;
extern __typeof__ (fake_pcm_new) pecm30_speech_pcm_new;
extern __typeof__ (fake_pcm_free) pecm30_speech_pcm_free;
extern __typeof__ (fake_guard_new) pecm30_speech_media_guard_new;
extern __typeof__ (fake_guard_free) pecm30_speech_media_guard_free;
extern __typeof__ (fake_route_new) pecm30_speech_route_new;
extern __typeof__ (fake_route_checkpoint) pecm30_speech_route_set_checkpoint;
extern __typeof__ (fake_route_free) pecm30_speech_route_free;

static struct {
    Pecm30SpeechBackend *backend;
    GMainContext *context;
    GTestDBus *bus;
    GDBusConnection *connection;
    GObject *owner;
    Pecm30SpeechParameterPool *pool;
    Pecm30SpeechTransport *transport;
    Pecm30SpeechTransportInfo kernel;
    GBytes *parameters;
    gchar *directory;
    int directory_fd;
    int media_fd;
    gchar *media_directory;
    GString *events;
    const gchar *fail;
    gboolean valid, held, guard, pcm_open, running, pcm_stopped, route_prepared, muted;
    gboolean hold_on, queued_on, hold_health, hold_claim, retire_busy, gate_verified;
    GTask *held_task;
    guint prepares, ons, offs, unmutes, resets, checks, route_writes, closes;
    guint expected_rate, pcm_rate, output;
    guint jack_reads, jack_change;
    const gchar *profile;
    Pecm30SpeechRouteAuthorize authorize;
    Pecm30SpeechScope route_scope;
    Pecm30SpeechRouteCheckpoint checkpoint;
    gpointer checkpoint_data;
} fixture;

typedef struct {
    gboolean done, success;
    Pecm30SpeechProof proof;
    GError *error;
} BackendReply;

typedef struct {
    gboolean done, success;
    GError *error;
} LifecycleReply;

static gboolean
fails (const gchar *stage, GError **error)
{
    if (g_strcmp0 (fixture.fail, stage))
        return FALSE;
    g_set_error (error, G_IO_ERROR, G_IO_ERROR_FAILED, "Explicit component fixture failure: %s", stage);
    return TRUE;
}

static void
complete_component (GObject *source, const gchar *stage, GAsyncReadyCallback callback, gpointer data)
{
    GTask *task;
    g_autoptr(GError) error = NULL;

    g_main_context_push_thread_default (fixture.context);
    task = g_task_new (source, NULL, callback, data);
    g_main_context_pop_thread_default (fixture.context);
    if ((!g_strcmp0 (stage, "health") && fixture.hold_health) || (!g_strcmp0 (stage, "claim") && fixture.hold_claim)) {
        g_assert_null (fixture.held_task);
        fixture.held_task = task;
        return;
    }
    if (fails (stage, &error))
        g_task_return_error (task, g_steal_pointer (&error));
    else
        g_task_return_boolean (task, TRUE);
    g_object_unref (task);
}

static gboolean
finish_component (GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static gboolean
physical_validate (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    g_assert_true (owner == fixture.owner);
    g_assert_cmpstr (scope->binding, ==, "backend-physical-test");
    return fixture.valid || backend_error (error, G_IO_ERROR_CLOSED, "Fixture physical generation was lost");
}

Pecm30SpeechTransport *fake_transport_new (GObject *owner, const Pecm30SpeechScope *scope, Pecm30SpeechTransportValidate validate, GError **error)
{
    fixture.transport = pecm30_speech_transport_new (owner, scope, validate, error);
    return fixture.transport;
}

gboolean fake_transport_inspect (Pecm30SpeechTransport *self, Pecm30SpeechTransportInfo *info, GError **error)
{
    if (fails ("inspect", error))
        return FALSE;
    *info = fixture.kernel;
    return TRUE;
}

static void
emit_ack (guint16 identifier)
{
    guint8 bytes[16] = {0};
    g_autoptr(GBytes) packet = NULL;
    guint32 marker = GUINT32_TO_LE (0xffffffffU);
    guint16 channel = GUINT16_TO_LE (4), event = GUINT16_TO_LE (identifier);

    memcpy (bytes, &marker, 4);
    memcpy (bytes + 6, &event, 2);
    memcpy (bytes + 8, &channel, 2);
    fixture.kernel.call.last_ack_id = identifier;
    fixture.kernel.call.last_ack_param16 = fixture.kernel.call.last_ack_param32 = 0;
    fixture.kernel.call.pending_id = 0;
    fixture.kernel.call.phase = identifier == 0xaf20 ? PECM30_SPEECH_CALL_ACTIVE : PECM30_SPEECH_CALL_RESET_REQUIRED;
    packet = g_bytes_new (bytes, sizeof (bytes));
    g_signal_emit_by_name (fixture.transport, "packet", packet);
}

void fake_transport_send (Pecm30SpeechTransport *self, const struct pecm30_speech_message *message,
                          GCancellable *cancellable, GAsyncReadyCallback callback, gpointer data)
{
    if (message->message_id == PECM30_SPEECH_ON) {
        g_assert_true (fixture.muted && fixture.running && fixture.guard && fixture.held);
        g_assert_cmpuint (fixture.pcm_rate, ==, fixture.expected_rate);
        g_assert_cmpuint (message->payload_size, ==, 128);
        g_assert_cmpuint (message->payload[2], ==, fixture.expected_rate == 48000 ? 3 : 2);
        g_assert_cmpuint (message->payload[10], ==, fixture.output >= 4 ? 6 : 0);
        fixture.ons++;
        fixture.kernel.call.call_id++;
        fixture.kernel.call.transaction_id++;
        fixture.kernel.call.flags = PECM30_SPEECH_CALL_MANAGED;
        fixture.kernel.call.pending_id = PECM30_SPEECH_ON;
        fixture.kernel.call.phase = fixture.queued_on ? PECM30_SPEECH_CALL_ON_QUEUED : PECM30_SPEECH_CALL_ON_WAIT;
        fixture.kernel.shared.flags = fixture.kernel.usip.flags = fixture.queued_on ? 23 : 31;
        g_string_append (fixture.events, "ON;");
        if (!fixture.hold_on && !fixture.queued_on)
            emit_ack (0xaf20);
    } else {
        g_assert_cmpuint (message->message_id, ==, PECM30_SPEECH_OFF);
        g_assert_true (fixture.muted);
        fixture.offs++;
        fixture.kernel.call.transaction_id++;
        fixture.kernel.call.pending_id = PECM30_SPEECH_OFF;
        fixture.kernel.call.phase = PECM30_SPEECH_CALL_OFF_WAIT;
        g_string_append (fixture.events, "OFF;");
        emit_ack (0xaf21);
    }
    complete_component (G_OBJECT (self), "send", callback, data);
}

gboolean fake_transport_send_finish (Pecm30SpeechTransport *self, GAsyncResult *result, GError **error) { return finish_component (result, error); }
void fake_transport_close (Pecm30SpeechTransport *self) { fixture.closes++; }
GVariant *fake_transport_snapshot (Pecm30SpeechTransport *self) { return g_variant_ref_sink (g_variant_new_parsed ("{'uncertain': <false>}")); }

gboolean fake_pool_select (Pecm30SpeechParameterPool *self, guint32 output, guint volume, GBytes **parameters,
                           Pecm30SpeechParameterIdentity *identity, GError **error)
{
    g_assert_cmpuint (output, ==, fixture.output);
    g_assert_cmpuint (volume, ==, 0);
    *parameters = g_bytes_ref (fixture.parameters);
    *identity = (Pecm30SpeechParameterIdentity) {.input_device = output == 4 ? 0x80000010U : 0x80000004U,
                                                 .output_device = output, .volume = 0};
    g_strlcpy (identity->profile, fixture.profile, sizeof (identity->profile));
    return TRUE;
}

gboolean fake_copy_parameters (Pecm30SpeechTransport *self, GBytes *parameters, guint32 cursor,
                               struct pecm30_speech_shm_request *receipt, GError **error)
{
    gsize length;
    const guint8 *bytes = g_bytes_get_data (parameters, &length);

    g_assert_cmpuint (length, ==, 49152);
    g_assert_cmpuint (cursor, ==, 0);
    *receipt = (struct pecm30_speech_shm_request) {.version = 1, .epoch = 3, .generation = 9,
        .flags = 23, .data = (guint64) (guintptr) bytes, .length = length, .next_index = 49152,
        .header_version = 0xaa55, .modem_version = 0x3000};
    fixture.kernel.shared.flags = fixture.kernel.usip.flags = 23;
    fixture.kernel.usip.write_index = 49152;
    return TRUE;
}

Pecm30SpeechPrepare *fake_prepare_new (Pecm30SpeechTransport *transport, Pecm30SpeechParameterPool *pool,
                                      const Pecm30SpeechScope *scope, guint volume, guint timeout,
                                      const struct pecm30_speech_info_config *config, GError **error)
{
    g_assert_cmpuint (config->sample_rate, ==, fixture.expected_rate);
    g_assert_cmpuint (config->output_device, ==, fixture.output);
    return g_object_new (PECM30_TYPE_SPEECH_PREPARE, NULL);
}

void fake_claim_idle (Pecm30SpeechPrepare *self, GAsyncReadyCallback callback, gpointer data)
{
    g_assert_true (fixture.backend->journal_owned);
    fixture.kernel.call = (struct pecm30_speech_call_request) {.version = 1, .epoch = 3, .generation = 9,
        .flags = PECM30_SPEECH_CALL_MANAGED, .phase = PECM30_SPEECH_CALL_IDLE,
        .timeout_ms = fixture.backend->config.ack_timeout_ms};
    fixture.kernel.shared = fixture.kernel.usip = (struct pecm30_speech_shm_request) {
        .version = 1, .epoch = 3, .generation = 9, .flags = 19, .header_version = 0xaa55, .modem_version = 0x3000};
    g_string_append (fixture.events, "CLAIM;");
    complete_component (G_OBJECT (self), "claim", callback, data);
}

gboolean fake_claim_idle_finish (Pecm30SpeechPrepare *self, GAsyncResult *result,
                                 Pecm30SpeechTransportInfo *kernel, GError **error)
{
    *kernel = fixture.kernel;
    return finish_component (result, error);
}

void fake_prepare_run (Pecm30SpeechPrepare *self, GAsyncReadyCallback callback, gpointer data)
{
    fixture.prepares++;
    fixture.kernel.call = (struct pecm30_speech_call_request) {.version = 1, .epoch = 3, .generation = 9,
        .flags = PECM30_SPEECH_CALL_MANAGED, .phase = PECM30_SPEECH_CALL_IDLE,
        .timeout_ms = fixture.backend->config.ack_timeout_ms};
    fixture.kernel.shared = fixture.kernel.usip = (struct pecm30_speech_shm_request) {
        .version = 1, .epoch = 3, .generation = 9, .flags = 23, .header_version = 0xaa55, .modem_version = 0x3000};
    fixture.kernel.usip.write_index = 49152;
    g_string_append (fixture.events, "PREPARE;");
    complete_component (G_OBJECT (self), "prepare", callback, data);
}

gboolean fake_prepare_finish (Pecm30SpeechPrepare *self, GAsyncResult *result, GBytes **speech_info,
                              Pecm30SpeechTransportInfo *kernel, Pecm30SpeechParameterIdentity *identity, GError **error)
{
    struct pecm30_speech_shm_request receipt;
    guint8 encoded[128];
    gsize length;
    const guint8 *bytes = g_bytes_get_data (fixture.parameters, &length);

    if (!finish_component (result, error))
        return FALSE;
    fake_copy_parameters (fixture.transport, fixture.parameters, 0, &receipt, error);
    g_assert_cmpint (pecm30_speech_info_encode (&fixture.backend->config.speech, 3, 9, &receipt,
        bytes, length, encoded, sizeof (encoded)), ==, 0);
    *speech_info = g_bytes_new (encoded, sizeof (encoded));
    *kernel = fixture.kernel;
    *identity = (Pecm30SpeechParameterIdentity) {.output_device = fixture.output,
        .input_device = fixture.output == 4 ? 0x80000010U : 0x80000004U};
    return TRUE;
}

gboolean fake_cancel (Pecm30SpeechTransport *self, guint64 call, guint64 transaction,
                      struct pecm30_speech_call_request *receipt, GError **error)
{
    g_assert_cmpuint (call, ==, fixture.kernel.call.call_id);
    g_assert_cmpuint (transaction, ==, fixture.kernel.call.transaction_id);
    fixture.kernel.call.flags |= PECM30_SPEECH_CALL_STOP_REQUESTED;
    if (fixture.kernel.call.phase == PECM30_SPEECH_CALL_IDLE || fixture.kernel.call.phase == PECM30_SPEECH_CALL_ON_QUEUED) {
        fixture.kernel.call.flags |= PECM30_SPEECH_CALL_ON_CANCELLED;
        fixture.kernel.call.phase = PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED;
        fixture.kernel.call.pending_id = 0;
    }
    *receipt = fixture.kernel.call;
    return TRUE;
}

gboolean fake_reset (Pecm30SpeechTransport *self, guint64 call, guint64 transaction,
                     struct pecm30_speech_call_request *receipt, GError **error)
{
    g_assert_true (fixture.kernel.call.phase == PECM30_SPEECH_CALL_RESET_REQUIRED ||
                   fixture.kernel.call.phase == PECM30_SPEECH_CALL_CANCEL_RESET_REQUIRED);
    fixture.resets++;
    fixture.kernel.call.phase = PECM30_SPEECH_CALL_IDLE;
    fixture.kernel.shared.flags = fixture.kernel.usip.flags = 19;
    fixture.kernel.shared.write_index = fixture.kernel.usip.write_index = 0;
    *receipt = fixture.kernel.call;
    return !fails ("reset", error);
}

gboolean fake_release (Pecm30SpeechTransport *self, guint64 call, guint64 transaction,
                       struct pecm30_speech_call_request *receipt, GError **error)
{
    if (fixture.retire_busy) {
        fixture.retire_busy = FALSE;
        return backend_error (error, G_IO_ERROR_BUSY, "Fixture real ring not consumed yet");
    }
    g_assert_false (fixture.pcm_open || fixture.guard || fixture.held || fixture.route_prepared);
    fixture.kernel.call.flags |= PECM30_SPEECH_CALL_RELEASED;
    *receipt = fixture.kernel.call;
    return TRUE;
}

Pecm30SpeechSession *fake_session_new (GDBusConnection *bus, guint timeout, GError **error) { return pecm30_speech_session_new (bus, timeout, error); }
void fake_session_resolve (Pecm30SpeechSession *self, GCancellable *cancel, GAsyncReadyCallback callback, gpointer data) { complete_component (G_OBJECT (self), "session", callback, data); }
gboolean fake_session_finish (Pecm30SpeechSession *self, GAsyncResult *result, GError **error) { return finish_component (result, error); }

Pecm30SpeechReservation *fake_reservation_new (GObject *owner, const Pecm30SpeechScope *scope, Pecm30SpeechSession *session,
                                             const gchar *helper, int card, Pecm30SpeechReservationValidate validate, GError **error)
{
    g_assert_cmpint (card, ==, 5);
    return pecm30_speech_reservation_new_for_session (owner, scope, session, helper, card, validate, error);
}
void fake_reservation_acquire (Pecm30SpeechReservation *self, GCancellable *cancel, GAsyncReadyCallback callback, gpointer data) { fixture.held = TRUE; complete_component (G_OBJECT (self), "reserve", callback, data); }
void fake_reservation_check (Pecm30SpeechReservation *self, GCancellable *cancel, GAsyncReadyCallback callback, gpointer data) { fixture.checks++; complete_component (G_OBJECT (self), fixture.backend->step == STEP_ACTIVE ? "health" : "check", callback, data); }
void fake_reservation_check_media_gate (Pecm30SpeechReservation *self, gboolean require_clear, GCancellable *cancel, GAsyncReadyCallback callback, gpointer data) { g_assert_true (require_clear); g_assert_false (pecm30_speech_media_latch_owned (fixture.backend->media_latch)); fixture.gate_verified = g_strcmp0 (fixture.fail, "gate") != 0; fixture.checks++; complete_component (G_OBJECT (self), "gate", callback, data); }
void fake_reservation_release (Pecm30SpeechReservation *self, GCancellable *cancel, GAsyncReadyCallback callback, gpointer data) { g_assert_false (fixture.pcm_open || fixture.route_prepared); g_assert_true (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL)); fixture.held = FALSE; g_string_append (fixture.events, "RELEASE;"); complete_component (G_OBJECT (self), "release", callback, data); }
gboolean fake_reservation_finish (Pecm30SpeechReservation *self, GAsyncResult *result, GError **error) { return finish_component (result, error); }
GVariant *fake_reservation_snapshot (Pecm30SpeechReservation *self) { return g_variant_ref_sink (g_variant_new_parsed ("{'owned-observation': <%b>, 'fault-history': <false>, 'authenticated-user-bus': <true>, 'live-media-gate-verified': <%b>}", fixture.held, fixture.gate_verified)); }

Pecm30SpeechPcm *fake_pcm_new (GObject *owner, const Pecm30SpeechScope *scope, guint rate, Pecm30SpeechPcmValidate validate, GError **error)
{
    fixture.pcm_rate = rate;
    fixture.pcm_stopped = FALSE;
    return pecm30_speech_pcm_new (owner, scope, rate, validate, error);
}
gboolean fake_pcm_probe (Pecm30SpeechPcm *self, int *card, int *device, GError **error) { *card = 5; *device = 37; return !fails ("probe", error); }
gboolean fake_jack_output (Pecm30SpeechPcm *self, guint32 *output, GError **error)
{
    fixture.jack_reads++;
    *output = fixture.jack_reads == fixture.jack_change ? 8 : fixture.output;
    return !fails ("jack", error);
}
gboolean fake_pcm_media_idle (Pecm30SpeechPcm *self, Pecm30SpeechPcmMediaInfo *info, GError **error) { *info = (Pecm30SpeechPcmMediaInfo) {.checked_directions = 44}; return !fails ("media", error); }
gboolean fake_pcm_prepare (Pecm30SpeechPcm *self, GError **error) { fixture.pcm_open = TRUE; return !fails ("pcm-prepare", error); }
gboolean fake_pcm_start (Pecm30SpeechPcm *self, GError **error) { fixture.running = TRUE; return !fails ("pcm-start", error); }
gboolean fake_pcm_inspect (Pecm30SpeechPcm *self, Pecm30SpeechPcmInfo *info, GError **error) { *info = (Pecm30SpeechPcmInfo) {.card = 5, .device = 37, .playback_open = fixture.pcm_open, .capture_open = fixture.pcm_open, .stop_confirmed = fixture.pcm_stopped, .playback_state = fixture.running ? SND_PCM_STATE_RUNNING : SND_PCM_STATE_PREPARED, .capture_state = fixture.running ? SND_PCM_STATE_RUNNING : SND_PCM_STATE_PREPARED}; return TRUE; }
gboolean fake_pcm_stop (Pecm30SpeechPcm *self, GError **error) { fixture.running = fixture.pcm_open = FALSE; fixture.pcm_stopped = TRUE; g_string_append (fixture.events, "PCMSTOP;"); return !fails ("pcm-stop", error); }
void fake_pcm_free (Pecm30SpeechPcm *self) { fixture.running = fixture.pcm_open = FALSE; pecm30_speech_pcm_free (self); }

Pecm30SpeechMediaGuard *fake_guard_new (GObject *owner, const Pecm30SpeechScope *scope, Pecm30SpeechMediaGuardValidate validate, GError **error) { return pecm30_speech_media_guard_new (owner, scope, validate, error); }
gboolean fake_guard_acquire (Pecm30SpeechMediaGuard *self, GError **error) { fixture.guard = TRUE; return !fails ("guard", error); }
gboolean fake_guard_check (Pecm30SpeechMediaGuard *self, GError **error) { return fixture.guard && !fails ("guard-check", error); }
gboolean fake_guard_release (Pecm30SpeechMediaGuard *self, GError **error) { g_assert_false (fixture.pcm_open || fixture.held || fixture.route_prepared); fixture.guard = FALSE; return !fails ("guard-release", error); }
void fake_guard_free (Pecm30SpeechMediaGuard *self) { fixture.guard = FALSE; pecm30_speech_media_guard_free (self); }

Pecm30SpeechRoute *fake_route_new (GObject *owner, const Pecm30SpeechScope *scope, int card, guint32 output,
                                  Pecm30SpeechRouteAuthorize authorize, GError **error)
{
    fixture.authorize = authorize;
    g_assert_cmpuint (output, ==, fixture.output);
    fixture.route_scope = *scope;
    return pecm30_speech_route_new (owner, scope, card, output, authorize, error);
}
gboolean fake_route_checkpoint (Pecm30SpeechRoute *self, Pecm30SpeechRouteCheckpoint checkpoint, gpointer data, GError **error) { fixture.checkpoint = checkpoint; fixture.checkpoint_data = data; return pecm30_speech_route_set_checkpoint (self, checkpoint, data, error); }
gboolean fake_route_prepare (Pecm30SpeechRoute *self, GError **error)
{
    g_autoptr(GVariant) snapshot = g_variant_ref_sink (g_variant_new_parsed (
        "{'binding': <'backend-physical-test'>, 'epoch': <uint32 3>, 'generation': <uint32 9>, "
        "'card': <5>, 'output-device': <%u>, 'controls': <[('Speaker Switch', uint32 1, uint32 1, [int64 0])]>}", fixture.output));

    if (!fixture.authorize (G_OBJECT (fixture.backend), &fixture.route_scope, PECM30_SPEECH_ROUTE_PREPARE, error) ||
        !fixture.checkpoint (snapshot, fixture.checkpoint_data, error) || fails ("route", error))
        return FALSE;
    fixture.route_prepared = fixture.muted = TRUE;
    g_assert_true (fixture.backend->journal_owned);
    g_assert_true (pecm30_speech_media_latch_owned (fixture.backend->media_latch));
    g_assert_false (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL));
    fixture.route_writes++;
    return TRUE;
}
gboolean fake_route_muted (Pecm30SpeechRoute *self, gboolean muted, GError **error) { if (!fixture.authorize (G_OBJECT (fixture.backend), &fixture.route_scope, muted ? PECM30_SPEECH_ROUTE_MUTE : PECM30_SPEECH_ROUTE_UNMUTE, error)) return FALSE; fixture.muted = muted; fixture.unmutes += !muted; g_string_append (fixture.events, muted ? "MUTE;" : "UNMUTE;"); return TRUE; }
gboolean fake_route_inspect (Pecm30SpeechRoute *self, Pecm30SpeechRouteInfo *info, GError **error) { *info = (Pecm30SpeechRouteInfo) {.card = 5, .prepared = fixture.route_prepared, .muted = fixture.muted}; return TRUE; }
gboolean fake_route_restore (Pecm30SpeechRoute *self, GError **error) { if (!fixture.authorize (G_OBJECT (fixture.backend), &fixture.route_scope, PECM30_SPEECH_ROUTE_RESTORE, error) || fails ("restore", error)) return FALSE; fixture.route_prepared = FALSE; g_string_append (fixture.events, "RESTORE;"); return TRUE; }
gboolean fake_route_quiet (Pecm30SpeechRoute *self, GError **error) { fixture.muted = TRUE; return TRUE; }
void fake_route_free (Pecm30SpeechRoute *self) { fixture.route_prepared = FALSE; pecm30_speech_route_free (self); }

static void
start_done (GObject *source, GAsyncResult *result, gpointer data)
{
    BackendReply *reply = data;

    reply->success = pecm30_speech_backend_get_ops ()->start_finish (source, result, &reply->proof, &reply->error);
    reply->done = TRUE;
}

static void
stop_done (GObject *source, GAsyncResult *result, gpointer data)
{
    BackendReply *reply = data;

    reply->success = pecm30_speech_backend_get_ops ()->stop_finish (source, result, &reply->proof, &reply->error);
    reply->done = TRUE;
}

static void
wait_reply (BackendReply *reply)
{
    gint64 deadline = g_get_monotonic_time () + 4000000;

    while (!reply->done && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (fixture.context, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_true (reply->done);
}

static void
wait_step (BackendStep step)
{
    gint64 deadline = g_get_monotonic_time () + 2000000;

    while (fixture.backend->step != step && fixture.backend->mode != BACKEND_FAULTED && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (fixture.context, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpint (fixture.backend->step, ==, step);
}

static void
fixture_begin_profile (guint timeout, guint rate, guint output, const gchar *profile)
{
    Pecm30SpeechBackendConfig config = {0};
    g_autoptr(GError) error = NULL;
    g_autofree gchar *stem = g_ascii_strdown (profile, -1);
    g_autofree gchar *path = g_strdup_printf ("%s/%s-volume0.bin", g_getenv ("PECM30_SPEECH_TEST_PROFILES"), stem);
    gchar *parameters;
    gsize size;

    memset (&fixture, 0, sizeof (fixture));
    fixture.expected_rate = rate;
    fixture.output = output;
    fixture.profile = profile;
    fixture.valid = TRUE;
    fixture.context = g_main_context_new ();
    g_main_context_push_thread_default (fixture.context);
    fixture.events = g_string_new (NULL);
    fixture.bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (fixture.bus);
    fixture.connection = g_dbus_connection_new_for_address_sync (g_test_dbus_get_bus_address (fixture.bus),
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);
    g_assert_no_error (error);
    fixture.owner = g_object_new (G_TYPE_OBJECT, NULL);
    fixture.pool = g_object_new (PECM30_TYPE_SPEECH_PARAMETER_POOL, NULL);
    g_assert_true (g_file_get_contents (path, &parameters, &size, &error));
    fixture.parameters = g_bytes_new_take (parameters, size);
    fixture.directory = g_dir_make_tmp ("backend-journal-XXXXXX", &error);
    g_assert_no_error (error);
    g_assert_cmpint (chmod (fixture.directory, 0700), ==, 0);
    fixture.directory_fd = open (fixture.directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    g_assert_cmpint (fixture.directory_fd, >=, 0);
    config.scope = (Pecm30SpeechScope) {.binding = "backend-physical-test", .epoch = 3, .generation = 9, .timeout_ms = timeout};
    config.system_bus = fixture.connection;
    config.parameters = fixture.pool;
    config.user_bus_helper = "/explicit-fixture-helper";
    config.journal_directory = fixture.directory_fd;
    fixture.media_directory = g_strdup (PECM30_MEDIA_GATE_DIRECTORY);
    g_assert_cmpint (mkdir (fixture.media_directory, 02750), ==, 0);
    g_assert_cmpint (chmod (fixture.media_directory, 02750), ==, 0);
    fixture.media_fd = open (fixture.media_directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    g_assert_cmpint (fixture.media_fd, >=, 0);
    {
        int descriptor = openat (fixture.media_fd, "owner.lock", O_CREAT | O_EXCL | O_RDONLY | O_CLOEXEC, 0640);

        g_assert_cmpint (descriptor, >=, 0);
        g_assert_cmpint (fchmod (descriptor, 0640), ==, 0);
        close (descriptor);
    }
    config.media_directory = fixture.media_fd;
    config.media_directory_path = fixture.media_directory;
    config.media_group = getgid ();
    config.volume = 0;
    config.ack_timeout_ms = 300;
    config.speech = (struct pecm30_speech_info_config) {.sample_rate = rate, .output_device = output};
    fixture.backend = pecm30_speech_backend_new (fixture.owner, &config, physical_validate, &error);
    g_assert_no_error (error);
    g_assert_nonnull (fixture.backend);
}

static void
fixture_begin (guint timeout)
{
    fixture_begin_profile (timeout, 32000, 2, "Handsfree");
}

static void
fixture_end (void)
{
    if (fixture.held_task) {
        g_task_return_new_error (fixture.held_task, G_IO_ERROR, G_IO_ERROR_CANCELLED, "Fixture drains held component");
        g_clear_object (&fixture.held_task);
    }
    if (fixture.backend)
        g_object_run_dispose (G_OBJECT (fixture.backend));
    while (g_main_context_iteration (fixture.context, FALSE)) {}
    g_clear_object (&fixture.backend);
    g_clear_object (&fixture.owner);
    g_clear_object (&fixture.pool);
    g_clear_pointer (&fixture.parameters, g_bytes_unref);
    g_dbus_connection_close_sync (fixture.connection, NULL, NULL);
    g_clear_object (&fixture.connection);
    g_test_dbus_down (fixture.bus);
    g_clear_object (&fixture.bus);
    while (g_main_context_iteration (fixture.context, FALSE)) {}
    close (fixture.directory_fd);
    close (fixture.media_fd);
    {
        const gchar *files[] = {"blocked", "blocked.next", "owner.lock"};

        for (guint index = 0; index < G_N_ELEMENTS (files); index++) {
            g_autofree gchar *path = g_build_filename (fixture.media_directory, files[index], NULL);

            if (unlink (path) < 0)
                g_assert_cmpint (errno, ==, ENOENT);
        }
        g_assert_cmpint (rmdir (fixture.media_directory), ==, 0);
    }
    g_free (fixture.media_directory);
    g_string_free (fixture.events, TRUE);
    g_free (fixture.directory);
    g_main_context_pop_thread_default (fixture.context);
    g_main_context_unref (fixture.context);
}

static void
wait_idle_claim (gboolean wait_for_hold)
{
    gint64 deadline = g_get_monotonic_time () + 3000000;

    while (fixture.backend->mode == BACKEND_CLAIMING && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (fixture.context, FALSE)) {}
        if (wait_for_hold && fixture.held_task)
            return;
        g_usleep (1000);
    }
    g_assert_false (wait_for_hold);
    g_assert_cmpint (fixture.backend->mode, !=, BACKEND_CLAIMING);
}

static void
test_wired_selection (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    g_autoptr(GError) error = NULL;
    const guint outputs[] = {4, 8, 1};
    const gchar *profiles[] = {"4_pole_Headset", "3_pole_Headset", "Normal"};
    BackendReply premature = {0};

    fixture_begin_profile (2000, 48000, 1, "Normal");
    fixture.backend->config.follow_jack = TRUE;
    ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &premature);
    wait_reply (&premature);
    g_assert_error (premature.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&premature.error);
    g_assert_true (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
    wait_idle_claim (FALSE);
    g_assert_cmpuint (fixture.jack_reads, ==, 0);
    for (guint index = 0; index < G_N_ELEMENTS (outputs); index++) {
        g_autofree gchar *stem = g_ascii_strdown (profiles[index], -1);
        g_autofree gchar *path = g_strdup_printf ("%s/%s-volume0.bin", g_getenv ("PECM30_SPEECH_TEST_PROFILES"), stem);
        gchar *parameters;
        gsize size;
        BackendReply start = {0}, stop = {0};

        fixture.output = outputs[index];
        fixture.profile = profiles[index];
        g_assert_true (g_file_get_contents (path, &parameters, &size, &error));
        g_bytes_unref (fixture.parameters);
        fixture.parameters = g_bytes_new_take (parameters, size);
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        g_assert_no_error (start.error);
        g_assert_true (start.success);
        g_assert_cmpuint (fixture.backend->parameter_identity.output_device, ==, outputs[index]);
        g_assert_cmpuint (fixture.jack_reads, ==, (index + 1) * 4);
        ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
        wait_reply (&stop);
        g_assert_no_error (stop.error);
        g_assert_true (stop.success);
    }
    g_assert_true (pecm30_speech_backend_retire (fixture.backend, &error));
    fixture_end ();
}

static void
test_wired_interruption (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();

    for (guint point = 1; point <= 5; point++) {
        g_autoptr(GError) error = NULL;
        BackendReply start = {0};

        fixture_begin_profile (2000, 48000, 1, "Normal");
        fixture.backend->config.follow_jack = TRUE;
        g_assert_true (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
        wait_idle_claim (FALSE);
        fixture.jack_change = point;
        if (point == 1)
            fixture.fail = "jack";
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        if (point == 5) {
            g_assert_true (start.success);
            g_source_set_ready_time (fixture.backend->tick, 0);
            while (g_main_context_iteration (fixture.context, FALSE)) {}
        } else {
            g_assert_false (start.success);
            g_assert_nonnull (start.error);
            g_clear_error (&start.error);
        }
        g_assert_cmpint (fixture.backend->mode, ==, BACKEND_FAULTED);
        g_assert_cmpuint (fixture.ons, ==, point >= 4);
        g_assert_cmpuint (fixture.unmutes, ==, point == 5);
        if (point >= 3)
            g_assert_true (fixture.muted && fixture.pcm_stopped && !fixture.running);
        g_assert_true (fixture.backend->journal_owned);
        fixture_end ();
    }
}

static void
test_cold_claim_then_release_or_first_setup (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    g_autoptr(GError) error = NULL;

    const gchar *profiles[] = {"Normal", "Handsfree", "4_pole_Headset", "3_pole_Headset"};
    for (guint index = 0; index <= G_N_ELEMENTS (profiles); index++) {
        gboolean setup = index > 0;

        if (setup)
            fixture_begin_profile (2000, 48000, 1U << (index - 1), profiles[index - 1]);
        else
            fixture_begin (2000);
        g_assert_true (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
        g_assert_false (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
        g_clear_error (&error);
        wait_idle_claim (FALSE);
        g_assert_cmpint (fixture.backend->mode, ==, BACKEND_IDLE);
        g_assert_true (fixture.backend->channel_ready && fixture.backend->journal_owned);
        g_assert_nonnull (strstr (fixture.backend->record, "channel-idle"));
        g_assert_null (fixture.backend->pcm);
        g_assert_null (fixture.backend->session);
        g_assert_null (fixture.backend->speech_info);
        g_assert_false (fixture.held || fixture.guard || fixture.route_prepared);
        g_assert_cmpstr (fixture.events->str, ==, "CLAIM;");
        g_assert_true (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL));
        if (setup) {
            BackendReply start = {0}, stop = {0};
            ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
            wait_reply (&start);
            g_assert_no_error (start.error);
            g_assert_true (start.success);
            g_assert_cmpuint (fixture.prepares, ==, 0);
            ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
            wait_reply (&stop);
            g_assert_no_error (stop.error);
            g_assert_true (stop.success);
        }
        g_assert_true (pecm30_speech_backend_retire (fixture.backend, &error));
        g_assert_no_error (error);
        g_assert_cmpuint (fixture.ons, ==, setup);
        g_assert_false (fixture.backend->journal_owned);
        fixture_end ();
    }
}

static void
test_cold_claim_faults_preserve_intent_and_ignore_late_reply (void)
{
    for (guint failure = 0; failure < 3; failure++) {
        g_autoptr(GError) error = NULL;

        fixture_begin (2000);
        fixture.hold_claim = TRUE;
        g_assert_true (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
        wait_idle_claim (TRUE);
        if (failure == 0) {
            g_source_set_ready_time (fixture.backend->deadline, 0);
            wait_idle_claim (FALSE);
        } else if (failure == 1)
            fixture.kernel.usip.write_index = 49152;
        else
            fixture.valid = FALSE;
        g_task_return_boolean (fixture.held_task, TRUE);
        g_clear_object (&fixture.held_task);
        while (g_main_context_iteration (fixture.context, FALSE)) {}
        g_assert_cmpint (fixture.backend->mode, ==, BACKEND_FAULTED);
        g_assert_true (fixture.backend->journal_owned);
        g_assert_false (fixture.backend->channel_ready);
        g_assert_false (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
        g_assert_cmpuint (fixture.prepares + fixture.ons + fixture.route_writes, ==, 0);
        fixture_end ();
    }
}

static void
test_real_ops_repeat_calls_one_channel_and_explicit_retirement (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    g_autoptr(GError) error = NULL;

    fixture_begin (2000);
    g_assert_cmpuint (fixture.prepares + fixture.ons + fixture.route_writes, ==, 0);
    for (guint call = 1; call <= 2; call++) {
        BackendReply start = {0}, stop = {0};

        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        g_assert_no_error (start.error);
        g_assert_true (start.success);
        g_assert_false (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL));
        g_assert_cmpuint (start.proof.call.call_id, ==, call);
        g_assert_cmpuint (start.proof.call.transaction_id, ==, 2 * call - 1);
        g_assert_cmpuint (start.proof.call.reserved[0], ==, 0);
        g_assert_true (start.proof.route_enabled && start.proof.playback_running && start.proof.capture_running);
        {
            g_autofree gchar *path = g_build_filename (fixture.directory, BACKEND_INTENT, NULL);
            g_autofree gchar *bytes = NULL;
            g_autoptr(GVariant) record = NULL;
            g_autoptr(GVariant) route = NULL;
            guint32 generation = 0;

            g_assert_true (g_file_get_contents (path, &bytes, NULL, &error));
            g_assert_cmpstr (bytes, ==, fixture.backend->record);
            record = g_variant_parse (G_VARIANT_TYPE_VARDICT, bytes, NULL, NULL, &error);
            g_assert_no_error (error);
            g_assert_true (g_variant_lookup (record, "generation", "u", &generation));
            g_assert_cmpuint (generation, ==, 9);
            route = g_variant_lookup_value (record, "route-before-write", G_VARIANT_TYPE_VARDICT);
            g_assert_nonnull (route);
        }
        ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
        wait_reply (&stop);
        g_assert_no_error (stop.error);
        g_assert_true (stop.success);
        g_assert_cmpuint (stop.proof.call.last_ack_id, ==, 0xaf21);
        g_assert_false (stop.proof.route_enabled || stop.proof.playback_open || stop.proof.capture_open);
        g_assert_true (fixture.backend->journal_owned);
        g_assert_true (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL));
    }
    g_assert_cmpuint (fixture.prepares, ==, 1);
    g_assert_cmpuint (fixture.ons, ==, 2);
    g_assert_cmpuint (fixture.offs, ==, 2);
    fixture.retire_busy = TRUE;
    g_assert_false (pecm30_speech_backend_retire (fixture.backend, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&error);
    g_assert_true (fixture.backend->journal_owned);
    g_assert_true (pecm30_speech_backend_retire (fixture.backend, &error));
    g_assert_no_error (error);
    g_assert_false (fixture.backend->journal_owned);
    g_assert_cmpint (fixture.backend->mode, ==, BACKEND_RETIRED);
    fixture_end ();
}

static void
test_stop_during_queued_or_published_on_never_unmutes (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();

    for (guint queued = 0; queued < 2; queued++) {
        BackendReply start = {0};

        fixture_begin (2000);
        fixture.hold_on = TRUE;
        fixture.queued_on = queued;
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_step (STEP_WAIT_ON);
        ops->request_stop (fixture.backend);
        if (!queued)
            emit_ack (0xaf20);
        wait_reply (&start);
        g_assert_no_error (start.error);
        g_assert_true (start.success);
        g_assert_false (start.proof.route_enabled || start.proof.playback_open);
        g_assert_cmpuint (fixture.unmutes, ==, 0);
        g_assert_cmpuint (fixture.offs, ==, queued ? 0 : 1);
        g_assert_cmpint (fixture.backend->mode, ==, BACKEND_IDLE);
        fixture_end ();
    }
}

static void
test_failures_preserve_intent_and_never_report_audio_ready (void)
{
    const gchar *stages[] = {"prepare", "reserve", "gate", "media", "route", "pcm-start", "send"};
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();

    for (guint index = 0; index < G_N_ELEMENTS (stages); index++) {
        BackendReply reply = {0};
        struct stat metadata;

        fixture_begin (2000);
        fixture.fail = stages[index];
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &reply);
        wait_reply (&reply);
        g_assert_false (reply.success);
        g_assert_nonnull (reply.error);
        g_clear_error (&reply.error);
        g_assert_cmpint (fixture.backend->mode, ==, BACKEND_FAULTED);
        g_assert_cmpuint (fixture.unmutes, ==, 0);
        g_assert_cmpint (fstatat (fixture.directory_fd, BACKEND_INTENT, &metadata, AT_SYMLINK_NOFOLLOW), ==, 0);
        g_assert_cmpuint (metadata.st_mode & 0777, ==, 0600);
        fixture_end ();
    }
}

static void
test_active_health_check_is_drained_before_stop_changes_operation (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    BackendReply start = {0}, stop = {0};
    gint64 deadline;

    fixture_begin (2000);
    ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
    wait_reply (&start);
    g_assert_true (start.success);
    fixture.hold_health = TRUE;
    g_source_set_ready_time (fixture.backend->tick, 0);
    deadline = g_get_monotonic_time () + 1000000;
    while (!fixture.held_task && g_get_monotonic_time () < deadline)
        g_main_context_iteration (fixture.context, TRUE);
    g_assert_nonnull (fixture.held_task);
    ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
    fixture.hold_health = FALSE;
    g_task_return_boolean (fixture.held_task, TRUE);
    g_clear_object (&fixture.held_task);
    wait_reply (&stop);
    g_assert_no_error (stop.error);
    g_assert_true (stop.success);
    g_assert_cmpuint (fixture.offs, ==, 1);
    fixture_end ();
}

static void
test_missing_ack_times_out_without_replaying_or_deleting_intent (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    BackendReply start = {0};

    fixture_begin (250);
    fixture.hold_on = TRUE;
    ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
    wait_reply (&start);
    g_assert_false (start.success);
    g_assert_error (start.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&start.error);
    g_assert_cmpuint (fixture.ons, ==, 1);
    g_assert_cmpuint (fixture.offs, ==, 0);
    g_assert_true (fixture.backend->journal_owned && fixture.backend->reservation_held && fixture.backend->guard_held);
    fixture_end ();
}

static void
lifecycle_done (GObject *owner, GAsyncResult *result, gpointer data)
{
    LifecycleReply *reply = data;

    reply->success = pecm30_speech_lifecycle_finish (owner, result, &reply->error);
    reply->done = TRUE;
}

static void
wait_lifecycle (LifecycleReply *reply)
{
    gint64 expires = g_get_monotonic_time () + 4000000;

    while (!reply->done && g_get_monotonic_time () < expires) {
        while (g_main_context_iteration (fixture.context, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_true (reply->done);
}

static void
bind_real_lifecycle (void)
{
    g_autoptr(GError) error = NULL;

    g_assert_true (pecm30_speech_lifecycle_bind (fixture.owner, &fixture.backend->config.scope,
        pecm30_speech_backend_get_ops (), g_object_ref (fixture.backend), g_object_unref, &error));
    g_assert_no_error (error);
}

static void
test_real_lifecycle_completes_and_async_provider_fault_invalidates_ready_immediately (void)
{
    LifecycleReply start = {0};
    g_autoptr(GVariant) status = NULL;
    g_autoptr(GError) failure = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_CLOSED, "Fixture transport provider fault");
    const gchar *phase;
    gboolean ready = TRUE;

    fixture_begin (2000);
    bind_real_lifecycle ();
    pecm30_speech_lifecycle_start (fixture.owner, lifecycle_done, &start);
    wait_lifecycle (&start);
    g_assert_no_error (start.error);
    g_assert_true (start.success);
    g_signal_emit_by_name (fixture.transport, "fault", failure);
    status = pecm30_speech_lifecycle_snapshot (fixture.owner);
    g_assert_true (g_variant_lookup (status, "phase", "&s", &phase));
    g_assert_cmpstr (phase, ==, "faulted");
    g_assert_true (g_variant_lookup (status, "audio-ready", "b", &ready));
    g_assert_false (ready);
    g_assert_true (fixture.backend->journal_owned);
    fixture_end ();
}

static void
test_real_lifecycle_cancel_receipts_cover_published_queued_and_before_on_without_sound (void)
{
    for (guint variant = 0; variant < 3; variant++) {
        LifecycleReply start = {0}, stop = {0};
        g_autoptr(GVariant) status = NULL;
        gboolean quiet = FALSE;

        fixture_begin (2000);
        bind_real_lifecycle ();
        fixture.hold_on = TRUE;
        fixture.queued_on = variant == 1;
        pecm30_speech_lifecycle_start (fixture.owner, lifecycle_done, &start);
        if (variant != 2)
            wait_step (STEP_WAIT_ON);
        pecm30_speech_lifecycle_stop (fixture.owner, lifecycle_done, &stop);
        if (!variant)
            emit_ack (0xaf20);
        wait_lifecycle (&stop);
        wait_lifecycle (&start);
        g_assert_no_error (stop.error);
        g_assert_true (stop.success);
        g_assert_error (start.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_clear_error (&start.error);
        g_assert_cmpuint (fixture.unmutes, ==, 0);
        g_assert_cmpuint (fixture.ons, ==, variant == 2 ? 0 : 1);
        g_assert_cmpuint (fixture.offs, ==, !variant ? 1 : 0);
        status = pecm30_speech_lifecycle_snapshot (fixture.owner);
        g_assert_true (g_variant_lookup (status, "call-quiet-known", "b", &quiet));
        g_assert_true (quiet);
        fixture_end ();
    }
}

static void
test_existing_interrupted_or_untrusted_journals_prevent_channel_attempts (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();

    for (guint variant = 0; variant < 5; variant++) {
        BackendReply start = {0};
        int descriptor;

        fixture_begin (2000);
        if (!variant || variant == 1) {
            descriptor = openat (fixture.directory_fd, variant ? BACKEND_NEXT : BACKEND_INTENT,
                O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            g_assert_cmpint (descriptor, >=, 0);
            g_assert_cmpint (write (descriptor, "preserved", 9), ==, 9);
            close (descriptor);
        } else if (variant == 2) {
            g_assert_cmpint (symlinkat ("/dev/null", fixture.directory_fd, BACKEND_LOCK), ==, 0);
        } else if (variant == 3) {
            g_assert_cmpint (mkfifoat (fixture.directory_fd, BACKEND_LOCK, 0600), ==, 0);
        } else
            g_assert_cmpint (chmod (fixture.directory, 0755), ==, 0);
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        g_assert_false (start.success);
        g_assert_nonnull (start.error);
        g_clear_error (&start.error);
        g_assert_cmpuint (fixture.prepares + fixture.ons + fixture.offs + fixture.route_writes, ==, 0);
        fixture_end ();
    }
}

static void
test_private_completion_context_survives_ambient_thread_default_change (void)
{
    LifecycleReply start = {0}, stop = {0};
    GMainContext *ambient = g_main_context_new ();
    g_autoptr(GError) error = NULL;

    fixture_begin (2000);
    bind_real_lifecycle ();
    g_main_context_push_thread_default (ambient);
    pecm30_speech_lifecycle_start (fixture.owner, lifecycle_done, &start);
    wait_lifecycle (&start);
    g_assert_no_error (start.error);
    g_assert_true (start.success);
    pecm30_speech_lifecycle_stop (fixture.owner, lifecycle_done, &stop);
    wait_lifecycle (&stop);
    g_assert_no_error (stop.error);
    g_assert_true (stop.success);
    g_assert_true (pecm30_speech_backend_retire (fixture.backend, &error));
    g_assert_no_error (error);
    g_main_context_pop_thread_default (ambient);
    g_main_context_unref (ambient);
    fixture_end ();
}

static void
test_fault_or_disposal_keeps_public_media_block_after_locks_and_reservation_vanish (void)
{
    const gchar *stages[] = {"route", "pcm-start", "send", "restore"};
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();

    for (guint index = 0; index < G_N_ELEMENTS (stages); index++) {
        BackendReply start = {0}, stop = {0};
        g_autoptr(Pecm30SpeechMediaLatch) replacement = NULL;

        fixture_begin (2000);
        if (index < 3)
            fixture.fail = stages[index];
        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        if (index == 3) {
            g_assert_true (start.success);
            fixture.fail = stages[index];
            ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
            wait_reply (&stop);
            g_assert_false (stop.success);
        } else
            g_assert_false (start.success);
        g_clear_error (&start.error);
        g_clear_error (&stop.error);
        g_assert_true (pecm30_speech_media_latch_owned (fixture.backend->media_latch));
        g_object_run_dispose (G_OBJECT (fixture.backend));
        g_assert_null (fixture.backend->reservation);
        g_assert_null (fixture.backend->guard);
        g_clear_object (&fixture.backend);
        fixture.held = FALSE;
        g_assert_false (fixture.guard);
        {
            int descriptor = openat (fixture.media_fd, "owner.lock", O_RDONLY | O_CLOEXEC);

            g_assert_cmpint (descriptor, >=, 0);
            g_assert_cmpint (flock (descriptor, LOCK_EX | LOCK_NB), ==, 0);
            close (descriptor);
        }
        g_assert_false (pecm30_speech_media_latch_allowed (fixture.media_fd, getgid (), NULL));
        replacement = pecm30_speech_media_latch_new (fixture.media_fd, fixture.media_directory, getgid (),
            "66b67970-fdad-4546-b363-342ffbb16c17", NULL);
        g_assert_null (replacement);
        fixture_end ();
    }
}

static void
test_missing_attestation_or_wrong_public_path_prevents_first_route_write (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    Pecm30SpeechBackendConfig config;
    g_autoptr(Pecm30SpeechBackend) rejected = NULL;
    g_autoptr(GError) error = NULL;
    BackendReply start = {0};

    fixture_begin (2000);
    config = fixture.backend->config;
    config.media_directory_path = fixture.directory;
    rejected = pecm30_speech_backend_new (fixture.owner, &config, physical_validate, &error);
    g_assert_null (rejected);
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    g_clear_error (&error);
    fixture.fail = "gate";
    ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
    wait_reply (&start);
    g_assert_false (start.success);
    g_clear_error (&start.error);
    g_assert_cmpuint (fixture.route_writes + fixture.unmutes + fixture.ons, ==, 0);
    g_assert_false (pecm30_speech_media_latch_owned (fixture.backend->media_latch));
    fixture_end ();
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech-backend/repeat-real-ops-retire", test_real_ops_repeat_calls_one_channel_and_explicit_retirement);
    g_test_add_func ("/speech-backend/cold-claim-release-or-reuse", test_cold_claim_then_release_or_first_setup);
    g_test_add_func ("/speech-backend/wired-selection", test_wired_selection);
    g_test_add_func ("/speech-backend/wired-interruption", test_wired_interruption);
    g_test_add_func ("/speech-backend/cold-claim-faults", test_cold_claim_faults_preserve_intent_and_ignore_late_reply);
    g_test_add_func ("/speech-backend/cancel-no-unmute", test_stop_during_queued_or_published_on_never_unmutes);
    g_test_add_func ("/speech-backend/partial-failure-intent", test_failures_preserve_intent_and_never_report_audio_ready);
    g_test_add_func ("/speech-backend/health-stop-race", test_active_health_check_is_drained_before_stop_changes_operation);
    g_test_add_func ("/speech-backend/ack-timeout", test_missing_ack_times_out_without_replaying_or_deleting_intent);
    g_test_add_func ("/speech-backend/real-lifecycle-live-fault", test_real_lifecycle_completes_and_async_provider_fault_invalidates_ready_immediately);
    g_test_add_func ("/speech-backend/real-lifecycle-cancel", test_real_lifecycle_cancel_receipts_cover_published_queued_and_before_on_without_sound);
    g_test_add_func ("/speech-backend/journal-gates", test_existing_interrupted_or_untrusted_journals_prevent_channel_attempts);
    g_test_add_func ("/speech-backend/original-context", test_private_completion_context_survives_ambient_thread_default_change);
    g_test_add_func ("/speech-backend/fault-public-media-block", test_fault_or_disposal_keeps_public_media_block_after_locks_and_reservation_vanish);
    g_test_add_func ("/speech-backend/attestation-and-fixed-public-path", test_missing_attestation_or_wrong_public_path_prevents_first_route_write);
    return g_test_run ();
}
