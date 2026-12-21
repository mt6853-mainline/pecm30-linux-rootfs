#define main inherited_ims_main
#include "pecm30-ims-runtime.c"
#undef main
#include "pecm30-ims-speech-fixture.inc"
#include "mm-speech-disable-pecm30.inc"

static void
test_stop_waits_for_audio_before_all_ims_cleanup (void)
{
    GObject *modem = start ();
    BearerResult registered = {0}, stopped = {0}, retry = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    control_register (modem, &registered);
    ims_audio_activate (modem, &audio);
    before = environment.commands;
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    g_assert_cmpuint (audio.stops, ==, 1);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (ims_audio_flag (modem, "start-inhibited"));
    pecm30_mm_speech_setup_audio (modem, (GAsyncReadyCallback) ims_audio_done, &retry);
    ims_audio_drain ();
    g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&retry.error);
    ims_audio_complete (&audio, &proof);
    g_assert_cmpuint (environment.commands, ==, before + 1);
    g_assert_true (ims_audio_flag (modem, "start-inhibited"));
    control_finish_stop (modem, TRUE);
    g_assert_true (stopped.success);
    g_assert_false (ims_audio_flag (modem, "start-inhibited"));
    g_assert_true (ims_audio_flag (modem, "call-quiet-known"));
    stop (modem);
    g_assert_cmpuint (audio.destroyed, ==, 1);
}

static void
test_audio_error_timeout_and_bad_proof_never_send_ims_off (void)
{
    for (guint fault = 0; fault < 4; fault++) {
        GObject *modem = start ();
        BearerResult registered = {0}, stopped = {0};
        ImsAudioFixture audio = {0};
        Pecm30SpeechProof proof = ims_audio_proof (FALSE);
        guint before;

        control_register (modem, &registered);
        ims_audio_activate (modem, &audio);
        before = environment.commands;
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
        if (fault == 1)
            proof.route_enabled = TRUE;
        if (fault == 2) {
            g_source_set_ready_time (speech_get (modem)->operation->deadline, 0);
            ims_audio_drain ();
            g_assert_error (stopped.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
        }
        if (fault == 3)
            environment.binding = "replacement-physical-provider";
        ims_audio_complete (&audio, fault ? &proof : NULL);
        g_assert_true (stopped.done);
        g_assert_false (stopped.success);
        g_assert_nonnull (stopped.error);
        g_clear_error (&stopped.error);
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (environment.configuration_record && environment.lease_record);
        g_assert_true (ims_audio_flag (modem, "start-inhibited"));
        g_assert_false (ims_audio_flag (modem, "call-quiet-known"));
        stop (modem);
    }
}

static void
test_pending_config_completion_cannot_bypass_audio_stop (void)
{
    GObject *modem = start ();
    BearerResult registration = {0}, stopped = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    control_start_to_config_command (modem, &registration);
    ims_audio_activate (modem, &audio);
    before = environment.commands;
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    g_assert_cmpuint (audio.stops, ==, 1);
    reply ("");
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (stopped.done);
    ims_audio_complete (&audio, &proof);
    control_finish_stop (modem, TRUE);
    g_assert_true (stopped.success);
    g_assert_error (registration.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&registration.error);
    stop (modem);
}

static void
test_internal_registration_timeout_uses_same_audio_barrier (void)
{
    GObject *modem = start ();
    BearerResult registration = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    control_start_to_config_command (modem, &registration);
    reply ("");
    reply ("+CIREG: 2,0,0");
    ims_audio_activate (modem, &audio);
    before = environment.commands;
    control_fire_deadline (modem);
    g_assert_cmpuint (audio.stops, ==, 1);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (registration.done);
    ims_audio_complete (&audio, &proof);
    control_finish_stop (modem, TRUE);
    g_assert_error (registration.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&registration.error);
    stop (modem);
}

static void
test_prelease_failure_does_not_complete_before_audio_quiet (void)
{
    GObject *modem = start ();
    BearerResult registration = {0};
    ImsAudioFixture audio = {0};
    Pecm30ImsConfig profile = control_profile ();
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &registration);
    ims_audio_activate (modem, &audio);
    reject_on (0, MM_MOBILE_EQUIPMENT_ERROR, 100);
    g_assert_false (registration.done);
    g_assert_cmpuint (audio.stops, ==, 1);
    g_assert_cmpuint (environment.commands, ==, 1);
    ims_audio_complete (&audio, &proof);
    g_assert_error (registration.error, MM_MOBILE_EQUIPMENT_ERROR, 100);
    g_clear_error (&registration.error);
    g_assert_false (environment.configuration_record || environment.lease_record);
    g_assert_false (ims_audio_flag (modem, "start-inhibited"));
    stop (modem);
}

static void
test_passive_ims_stop_also_stops_owned_audio_without_faking_engine_off (void)
{
    GObject *modem = start ();
    BearerResult stopped = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);

    ims_audio_activate (modem, &audio);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    g_assert_cmpuint (audio.stops, ==, 1);
    g_assert_false (stopped.done);
    ims_audio_complete (&audio, &proof);
    g_assert_true (stopped.success);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (ims_control_get (modem)->off_proved);
    stop (modem);
}

static void
test_recovery_waits_for_audio_and_never_skips_baseline_after_reject (void)
{
    for (guint reject = 0; reject < 2; reject++) {
        GObject *modem = start ();
        BearerResult recovered = {0};
        ImsAudioFixture audio = {0};
        Pecm30SpeechProof proof = ims_audio_proof (FALSE);
        guint before;

        control_recreate_orphan (modem);
        ims_audio_activate (modem, &audio);
        before = environment.commands;
        pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovered);
        g_assert_cmpuint (audio.stops, ==, 1);
        g_assert_cmpuint (environment.commands, ==, before);
        if (reject) {
            receive (modem, 2, "+EIMSPDN: \"reject\",29,\"ims\"");
            g_assert_true (ims_control_get (modem)->stop_requested);
        }
        ims_audio_complete (&audio, &proof);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, before), ==, "+CIREG?");
        reply ("+CIREG: 2,1,5");
        control_finish_stop (modem, TRUE);
        g_assert_true (recovered.success);
        g_assert_false (ims_audio_flag (modem, "start-inhibited"));
        stop (modem);
    }
}

static void
test_disposed_controller_late_audio_result_does_not_touch_replacement (void)
{
    GObject *modem = start ();
    BearerResult registered = {0}, stopped = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    control_register (modem, &registered);
    ims_audio_activate (modem, &audio);
    before = environment.commands;
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    pecm30_ims_control_dispose (modem);
    pecm30_ims_control_setup (modem);
    ims_audio_drain ();
    g_assert_error (stopped.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&stopped.error);
    ims_audio_complete (&audio, &proof);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_PASSIVE);
    g_assert_true (environment.configuration_record && environment.lease_record);
    stop (modem);
}

static void
test_ims_failure_after_audio_quiet_retains_setup_inhibitor (void)
{
    GObject *modem = start ();
    BearerResult registered = {0}, stopped = {0}, retry = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);

    control_register (modem, &registered);
    ims_audio_activate (modem, &audio);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    ims_audio_complete (&audio, &proof);
    reply ("");
    control_fire_deadline (modem);
    g_assert_error (stopped.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&stopped.error);
    g_assert_true (ims_audio_flag (modem, "call-quiet-known"));
    g_assert_true (ims_audio_flag (modem, "start-inhibited"));
    pecm30_mm_speech_setup_audio (modem, (GAsyncReadyCallback) ims_audio_done, &retry);
    ims_audio_drain ();
    g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&retry.error);
    g_assert_true (environment.configuration_record && environment.lease_record);
    stop (modem);
}

static void
test_recovery_deadline_while_audio_pending_never_resumes_late (void)
{
    GObject *modem = start ();
    BearerResult recovered = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);
    guint before;

    control_recreate_orphan (modem);
    ims_audio_activate (modem, &audio);
    before = environment.commands;
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovered);
    control_fire_deadline (modem);
    g_assert_error (recovered.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&recovered.error);
    ims_audio_complete (&audio, &proof);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (ims_bearer_get (modem)->recovery_suspended);
    g_assert_true (environment.configuration_record && environment.lease_record);
    g_assert_true (ims_audio_flag (modem, "start-inhibited"));
    stop (modem);
}

static void
test_recovery_cannot_replace_passive_ims_audio_stop (void)
{
    GObject *modem = start ();
    BearerResult stopped = {0}, recovered = {0};
    ImsAudioFixture audio = {0};
    Pecm30SpeechProof proof = ims_audio_proof (FALSE);

    ims_audio_activate (modem, &audio);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &stopped);
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovered);
    ims_audio_drain ();
    g_assert_error (recovered.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&recovered.error);
    g_assert_false (stopped.done);
    ims_audio_complete (&audio, &proof);
    g_assert_true (stopped.success);
    g_assert_cmpuint (environment.commands, ==, 0);
    stop (modem);
}

static void
ims_audio_disabled (GObject *modem, GAsyncResult *result, BearerResult *operation)
{
    operation->done = TRUE;
    operation->success = disable_with_speech_finish (modem, result, &operation->error);
}

static void
test_real_base_disable_composes_both_guards_and_the_original_ims_controller (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        GObject *modem = start ();
        BearerResult registered = {0}, disabled = {0};
        ImsAudioFixture audio = {0};
        Pecm30SpeechProof proof = ims_audio_proof (FALSE);
        guint before;

        control_register (modem, &registered);
        ims_audio_activate (modem, &audio);
        before = environment.commands;
        disable_with_speech (modem, NULL, (GAsyncReadyCallback) ims_audio_disabled, &disabled);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_cmpuint (audio.stops, ==, 1);
        ims_audio_complete (&audio, &proof);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_cmpuint (audio.stops, ==, 1);
        g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
        g_assert_true (ims_audio_flag (modem, "start-inhibited"));
        if (failure) {
            reply (NULL);
            g_assert_error (disabled.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_clear_error (&disabled.error);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
            g_assert_true (ims_audio_flag (modem, "start-inhibited"));
        } else {
            control_finish_stop (modem, TRUE);
            g_assert_true (disabled.success);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
            g_assert_false (ims_audio_flag (modem, "start-inhibited"));
        }
        g_assert_true (disabled.done);
        stop (modem);
    }
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/ims-speech/stop-order", test_stop_waits_for_audio_before_all_ims_cleanup);
    g_test_add_func ("/ims-speech/stop-failures", test_audio_error_timeout_and_bad_proof_never_send_ims_off);
    g_test_add_func ("/ims-speech/pending-config", test_pending_config_completion_cannot_bypass_audio_stop);
    g_test_add_func ("/ims-speech/internal-timeout", test_internal_registration_timeout_uses_same_audio_barrier);
    g_test_add_func ("/ims-speech/prelease-failure", test_prelease_failure_does_not_complete_before_audio_quiet);
    g_test_add_func ("/ims-speech/passive-owned-audio", test_passive_ims_stop_also_stops_owned_audio_without_faking_engine_off);
    g_test_add_func ("/ims-speech/recovery-baseline", test_recovery_waits_for_audio_and_never_skips_baseline_after_reject);
    g_test_add_func ("/ims-speech/disposed-late", test_disposed_controller_late_audio_result_does_not_touch_replacement);
    g_test_add_func ("/ims-speech/ims-fault-retains-guard", test_ims_failure_after_audio_quiet_retains_setup_inhibitor);
    g_test_add_func ("/ims-speech/recovery-deadline", test_recovery_deadline_while_audio_pending_never_resumes_late);
    g_test_add_func ("/ims-speech/recovery-cannot-replace-stop", test_recovery_cannot_replace_passive_ims_audio_stop);
    g_test_add_func ("/ims-speech/full-base-disable", test_real_base_disable_composes_both_guards_and_the_original_ims_controller);
    return g_test_run ();
}
