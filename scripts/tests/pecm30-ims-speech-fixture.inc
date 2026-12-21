typedef struct {
    GTask *pending;
    GAsyncReadyCallback callback;
    gpointer user_data;
    guint starts;
    guint stops;
    guint finishes;
    guint stop_requests;
    guint destroyed;
    guint retirements;
    gboolean refuse_retirement;
} ImsAudioFixture;

static gboolean
ims_audio_validate (gpointer data, const Pecm30SpeechScope *scope, GError **error)
{
    if (g_strcmp0 (scope->binding, environment.binding) || scope->epoch != 3 || scope->generation != 9) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "Audio fixture physical scope changed");
        return FALSE;
    }
    return TRUE;
}

static void
ims_audio_start (gpointer data, const Pecm30SpeechScope *scope, GAsyncReadyCallback callback, gpointer user_data)
{
    ImsAudioFixture *audio = data;

    g_assert_null (audio->pending);
    audio->starts++;
    audio->pending = g_task_new (NULL, NULL, NULL, NULL);
    audio->callback = callback;
    audio->user_data = user_data;
}

static void
ims_audio_stop (gpointer data, const Pecm30SpeechScope *scope, const Pecm30SpeechProof *active,
                GAsyncReadyCallback callback, gpointer user_data)
{
    ImsAudioFixture *audio = data;

    g_assert_null (audio->pending);
    g_assert_cmpuint (active->call.call_id, ==, 1);
    audio->stops++;
    audio->pending = g_task_new (NULL, NULL, NULL, NULL);
    audio->callback = callback;
    audio->user_data = user_data;
}

static gboolean
ims_audio_finish (gpointer data, GAsyncResult *result, Pecm30SpeechProof *proof, GError **error)
{
    ImsAudioFixture *audio = data;
    g_autofree Pecm30SpeechProof *value = g_task_propagate_pointer (G_TASK (result), error);

    audio->finishes++;
    if (!value)
        return FALSE;
    *proof = *value;
    return TRUE;
}

static void
ims_audio_request_stop (gpointer data)
{
    ImsAudioFixture *audio = data;

    audio->stop_requests++;
}

static void
ims_audio_destroy (gpointer data)
{
    ImsAudioFixture *audio = data;

    audio->destroyed++;
}

static gboolean
ims_audio_retire (gpointer data, GError **error)
{
    ImsAudioFixture *audio = data;

    g_assert_null (audio->pending);
    audio->retirements++;
    if (audio->refuse_retirement) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_BUSY, "Synthetic release still draining");
        return FALSE;
    }
    return TRUE;
}

static void
ims_audio_drain (void)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static Pecm30SpeechProof
ims_audio_proof (gboolean active)
{
    Pecm30SpeechProof proof = {0};

    proof.call = (struct pecm30_speech_call_request){.version = 1, .epoch = 3, .generation = 9,
        .flags = PECM30_SPEECH_CALL_MANAGED, .phase = active ? PECM30_SPEECH_CALL_ACTIVE : PECM30_SPEECH_CALL_IDLE,
        .timeout_ms = 300, .call_id = 1, .transaction_id = active ? 1 : 2, .last_ack_id = active ? 0xaf20 : 0xaf21};
    proof.memory = (struct pecm30_speech_shm_request){.version = 1, .epoch = 3, .generation = 9,
        .flags = active ? 31 : 19, .header_version = 0xaa55, .modem_version = 0x3000};
    proof.playback_open = proof.capture_open = proof.playback_running = proof.capture_running = active;
    proof.route_enabled = proof.parameters_verified = active;
    return proof;
}

static void
ims_audio_complete (ImsAudioFixture *audio, const Pecm30SpeechProof *proof)
{
    GTask *task = g_steal_pointer (&audio->pending);
    GAsyncReadyCallback callback = audio->callback;
    gpointer user_data = audio->user_data;

    g_assert_nonnull (task);
    audio->callback = NULL;
    audio->user_data = NULL;
    if (proof)
        g_task_return_pointer (task, g_memdup2 (proof, sizeof (*proof)), g_free);
    else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_FAILED, "Audio fixture stop failed");
    callback (NULL, G_ASYNC_RESULT (task), user_data);
    g_object_unref (task);
    ims_audio_drain ();
}

static void
ims_audio_done (GObject *modem, GAsyncResult *result, BearerResult *operation)
{
    operation->done = TRUE;
    operation->success = pecm30_speech_lifecycle_finish (modem, result, &operation->error);
}

static void
ims_audio_activate (GObject *modem, ImsAudioFixture *audio)
{
    static const Pecm30SpeechBackendOps audio_ops = {
        .validate = ims_audio_validate, .start = ims_audio_start, .start_finish = ims_audio_finish,
        .request_stop = ims_audio_request_stop, .stop = ims_audio_stop, .stop_finish = ims_audio_finish, .retire = ims_audio_retire,
    };
    Pecm30SpeechScope scope = {.binding = environment.binding, .epoch = 3, .generation = 9, .timeout_ms = 1000};
    g_autoptr(GError) error = NULL;
    BearerResult operation = {0};
    Pecm30SpeechProof proof = ims_audio_proof (TRUE);

    g_assert_true (pecm30_mm_speech_bind (modem, &scope, &audio_ops, audio, ims_audio_destroy, &error));
    g_assert_no_error (error);
    pecm30_mm_speech_setup_audio (modem, (GAsyncReadyCallback) ims_audio_done, &operation);
    ims_audio_complete (audio, &proof);
    g_assert_true (operation.success);
    g_assert_no_error (operation.error);
}

static gboolean
ims_audio_flag (GObject *modem, const gchar *name)
{
    g_autoptr(GVariant) status = pecm30_mm_speech_snapshot (modem);
    gboolean flag = FALSE;

    g_assert_true (g_variant_lookup (status, name, "b", &flag));
    return flag;
}
