#include "ims-dbus-fixture.inc"
#include "pecm30-ims-speech-fixture.inc"

static void
ims_audio_wait_for_stop (ImsAudioFixture *audio)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (!audio->stops && g_get_monotonic_time () < deadline) {
        ims_audio_drain ();
        g_usleep (1000);
    }
    g_assert_cmpuint (audio->stops, ==, 1);
}

static void
ims_audio_api_register (ApiFixture *fixture)
{
    ApiResult activation = {0};

    api_configure_pending (fixture, &activation);
    receive (fixture->modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_result_clear (&activation);
}

static void
test_authorized_stop_and_prepare_shutdown_hold_lock_until_audio_then_ims (void)
{
    const gchar *methods[] = {"Stop", "PrepareShutdown"};

    for (guint method = 0; method < G_N_ELEMENTS (methods); method++) {
        ApiFixture fixture = api_fixture ();
        ApiResult stopped = {0}, status = {0};
        ImsAudioFixture audio = {0};
        Pecm30SpeechProof proof = ims_audio_proof (FALSE);
        g_autoptr(GVariant) dictionary = NULL;
        g_autoptr(GVariant) speech = NULL;
        gboolean pending = FALSE;
        guint before;

        ims_audio_api_register (&fixture);
        ims_audio_activate (fixture.modem, &audio);
        before = environment.commands;
        api_call (&fixture, methods[method], NULL, &stopped);
        ims_audio_wait_for_stop (&audio);
        g_assert_true (api_environment.locked);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_false (stopped.done);
        api_call (&fixture, "GetStatus", NULL, &status);
        api_wait (&status);
        g_assert_no_error (status.error);
        g_variant_get (status.response, "(@a{sv})", &dictionary);
        speech = g_variant_lookup_value (dictionary, "speech-audio", G_VARIANT_TYPE_VARDICT);
        g_assert_nonnull (speech);
        g_assert_true (g_variant_lookup (speech, "operation-pending", "b", &pending));
        g_assert_true (pending);
        g_assert_cmpuint (environment.commands, ==, before);
        ims_audio_complete (&audio, &proof);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_true (api_environment.locked);
        control_finish_stop (fixture.modem, TRUE);
        api_wait (&stopped);
        g_assert_no_error (stopped.error);
        g_assert_false (api_environment.locked);
        g_assert_cmpint (ims_audio_flag (fixture.modem, "start-inhibited"), ==, method == 1);
        g_assert_cmpint (ims_audio_flag (fixture.modem, "channel-retired"), ==, method == 1);
        g_assert_cmpuint (audio.retirements, ==, method);
        api_result_clear (&status);
        api_result_clear (&stopped);
        api_fixture_end (&fixture);
        g_assert_cmpuint (audio.destroyed, ==, 1);
    }
}

static void
test_denied_stop_does_not_inhibit_or_touch_audio (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult stopped = {0};
    ImsAudioFixture audio = {0};
    guint before;

    ims_audio_api_register (&fixture);
    ims_audio_activate (fixture.modem, &audio);
    before = environment.commands;
    api_environment.authorize = FALSE;
    api_call (&fixture, "PrepareShutdown", NULL, &stopped);
    api_wait (&stopped);
    g_assert_nonnull (stopped.error);
    g_assert_cmpuint (audio.stops, ==, 0);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (ims_audio_flag (fixture.modem, "start-inhibited"));
    api_result_clear (&stopped);
    api_fixture_end (&fixture);
}

static void
test_network_reject_cleanup_and_shutdown_join_one_audio_stop (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult shutdown = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    ims_audio_api_register (&fixture);
    ims_audio_activate (fixture.modem, &audio);
    before = environment.commands;
    receive (fixture.modem, 2, "+EIMSPDN: \"reject\",38,\"ims\"");
    ims_audio_wait_for_stop (&audio);
    g_assert_true (api_environment.locked);
    g_assert_cmpuint (environment.commands, ==, before);
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_authorizations (2);
    g_assert_cmpuint (audio.stops, ==, 1);
    g_assert_false (shutdown.done);
    ims_audio_complete (&audio, &proof);
    control_finish_stop (fixture.modem, TRUE);
    api_wait (&shutdown);
    g_assert_no_error (shutdown.error);
    g_assert_false (ims_dbus_get (fixture.modem)->cleanup_pending);
    g_assert_cmpuint (audio.retirements, ==, 1);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_failed_audio_stop_errors_all_shutdown_waiters_without_ims_writes (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult first = {0}, second = {0};
    ImsAudioFixture audio = {0};
    guint before;

    ims_audio_api_register (&fixture);
    ims_audio_activate (fixture.modem, &audio);
    before = environment.commands;
    api_call (&fixture, "Stop", NULL, &first);
    ims_audio_wait_for_stop (&audio);
    api_call (&fixture, "PrepareShutdown", NULL, &second);
    api_authorizations (3);
    g_assert_cmpuint (audio.stops, ==, 1);
    ims_audio_complete (&audio, NULL);
    api_wait (&first);
    api_wait (&second);
    g_assert_nonnull (first.error);
    g_assert_nonnull (second.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record && environment.lease_record);
    api_result_clear (&first);
    api_result_clear (&second);
    api_fixture_end (&fixture);
}

static void
test_authorized_recover_does_not_query_or_flush_before_audio_stop (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult recovered = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    api_recreate_orphan (&fixture);
    ims_audio_activate (fixture.modem, &audio);
    before = environment.commands;
    api_call (&fixture, "Recover", NULL, &recovered);
    ims_audio_wait_for_stop (&audio);
    receive (fixture.modem, 5, "+EIMSPDN: \"notify\",18,1,\"ims\",4,1,192.0.2.1,0");
    g_assert_cmpuint (environment.commands, ==, before);
    ims_audio_complete (&audio, &proof);
    g_assert_cmpuint (environment.commands, ==, before + 1);
    reply ("+CIREG: 2,1,5");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, before + 1), ==, "+EIMSPDN=\"confirm\",18,0");
    reply_on (1, "");
    control_finish_stop (fixture.modem, TRUE);
    api_wait (&recovered);
    g_assert_no_error (recovered.error);
    api_result_clear (&recovered);
    api_fixture_end (&fixture);
}

static void
test_terminal_waiters_share_one_attempt_and_cannot_reopen_speech (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        ApiFixture fixture = api_fixture ();
        ApiResult first = {0}, second = {0};
        ImsAudioFixture audio = {.refuse_retirement = failure};
        Pecm30SpeechProof proof = ims_audio_proof (FALSE);
        BearerResult setup = {0};

        ims_audio_api_register (&fixture);
        ims_audio_activate (fixture.modem, &audio);
        api_call (&fixture, "PrepareShutdown", NULL, &first);
        ims_audio_wait_for_stop (&audio);
        api_call (&fixture, "PrepareShutdown", NULL, &second);
        api_authorizations (3);
        g_assert_true (ims_audio_flag (fixture.modem, "shutdown-requested"));
        ims_audio_complete (&audio, &proof);
        g_assert_cmpuint (audio.retirements, ==, 0);
        control_finish_stop (fixture.modem, TRUE);
        api_wait (&first);
        api_wait (&second);
        g_assert_cmpuint (audio.retirements, ==, 1);
        g_assert_cmpint (!!first.error, ==, failure);
        g_assert_cmpint (!!second.error, ==, failure);
        g_assert_cmpint (ims_audio_flag (fixture.modem, "channel-retired"), ==, !failure);
        pecm30_mm_speech_setup_audio (fixture.modem, (GAsyncReadyCallback) ims_audio_done, &setup);
        ims_audio_drain ();
        g_assert_true (setup.done && !setup.success);
        g_assert_error (setup.error, G_IO_ERROR, G_IO_ERROR_BUSY);
        g_clear_error (&setup.error);
        g_assert_cmpuint (audio.starts, ==, 1);
        api_result_clear (&first);
        api_result_clear (&second);
        api_fixture_end (&fixture);
    }
}

int main (int count, char **arguments)
{
    gint result;

    g_test_init (&count, &arguments, NULL);
    private_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (private_bus);
    g_test_add_func ("/ims-speech-api/stop-and-shutdown", test_authorized_stop_and_prepare_shutdown_hold_lock_until_audio_then_ims);
    g_test_add_func ("/ims-speech-api/terminal-waiters", test_terminal_waiters_share_one_attempt_and_cannot_reopen_speech);
    g_test_add_func ("/ims-speech-api/denied-shutdown", test_denied_stop_does_not_inhibit_or_touch_audio);
    g_test_add_func ("/ims-speech-api/network-reject-join", test_network_reject_cleanup_and_shutdown_join_one_audio_stop);
    g_test_add_func ("/ims-speech-api/failed-waiters", test_failed_audio_stop_errors_all_shutdown_waiters_without_ims_writes);
    g_test_add_func ("/ims-speech-api/recover-and-queued-ack", test_authorized_recover_does_not_query_or_flush_before_audio_stop);
    result = g_test_run ();
    g_test_dbus_down (private_bus);
    g_object_unref (private_bus);
    return result;
}
