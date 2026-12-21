#include <sys/stat.h>
#define PECM30_IMS_REQUIRE_PREFIX 1
#define main inherited_runtime_main
#include "pecm30-ims-runtime.c"
#undef main

static void
check_services (GObject *modem, guint reported, guint requested, guint active)
{
    g_autoptr(GVariant) status = pecm30_ims_snapshot (modem);
    g_autoptr(GVariant) configuration = g_variant_lookup_value (status, "configuration-control", G_VARIANT_TYPE_VARDICT);
    guint mask;

    g_assert_nonnull (configuration);
    g_assert_true (g_variant_lookup (status, "capabilities", "u", &mask));
    g_assert_cmpuint (mask, ==, reported);
    g_assert_true (g_variant_lookup (configuration, "requested-services", "u", &mask));
    g_assert_cmpuint (mask, ==, requested);
    g_assert_true (g_variant_lookup (configuration, "active-services", "u", &mask));
    g_assert_cmpuint (mask, ==, active);
}

static void
network_detach (GObject *modem, ImsControl *control, gboolean query_pending)
{
    const gchar *batch = "\r\n+CIEV: 3, 0\r\n\r\n+CGEV: NW DETACH\r\n";
    g_autoptr(GMatchInfo) match = NULL;
    guint before = environment.commands;

    g_assert_true (g_regex_match (environment.regex[1], batch, 0, &match));
    environment.handlers[1] (environment.ports[1], match, modem);
    g_assert_false (g_match_info_next (match, NULL));
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
    if (query_pending)
        reply ("+CIREG: 2,1,5");
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 1, "+CGEV: NW DETACH");
    receive (modem, 1, "+CIREGU: 1,5");
    check_services (modem, 0, 5, 0);
    g_assert_false (control->registration.registered);
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_false (status_boolean (modem, "voice-available"));
    g_assert_false (status_boolean (modem, "sms-available"));
    g_assert_false (pecm30_ims_submit_allowed (modem));
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
    g_assert_cmpuint (control->net->active, ==, 100);
    g_assert_cmpuint (control->registration_recheck, ==, 0);
    g_assert_false (control->registration_recheck_due);
    g_assert_cmpuint (control->net->prefix_timer, ==, 0);
    g_assert_true (environment.configuration_record && environment.lease_record);
    g_assert_false (control->off_seen || control->off_proved || control->stop_requested);
    g_assert_cmpuint (environment.commands, ==, before);
}

static void
await_interface (ImsControl *control, gboolean wait_command)
{
    gint64 limit = g_get_monotonic_time () + 5 * G_USEC_PER_SEC;

    while (control->mode != IMS_CONTROL_FAULTED &&
           (wait_command ? !environment.command[2] : ims_private_busy (control))) {
        g_assert_cmpint (g_get_monotonic_time (), <, limit);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
queue_interface_replies (GObject *modem)
{
    receive (modem, 5, "+EIMSPDN: \"notify\",12,1,\"ims\",2,0,0");
    receive (modem, 5, "+EIMSPDN: \"notify\",12,1,\"ims\",2,0,0");
    receive (modem, 5, "+EIMSPDIS: 18,0,2,\"ccmni0\"");
    g_assert_false (pecm30_ims_bearer_drained (modem));
}

static void
drain_interface_replies (GObject *modem, gboolean disabling)
{
    g_assert_false (environment.configuration_busy);
    g_assert_true (environment.notification_busy);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"confirm\",12,0");
    reply_on (1, "");
    g_assert_true (environment.notification_busy);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDIS=18,2,0");
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
    reply_on (1, "");
    if (disabling)
        g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_DISABLING);
    else {
        g_assert_false (environment.notification_busy);
        await_interface (ims_control_get (modem), FALSE);
        g_assert_true (pecm30_ims_bearer_drained (modem));
    }
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 2);
}

static void
check_vops_voice_gate (GObject *modem, ImsControl *control, const gchar *scenario)
{
    guint64 epoch = pecm30_ims_control_voice_epoch (modem, NULL);
    guint before = environment.commands;
    gboolean queued = g_str_equal (scenario, "boundary-vops-queued");
    gboolean active = queued || g_str_equal (scenario, "boundary-vops-active");

    if (active) {
        g_assert_cmpuint (epoch, >, 0);
        receive (modem, 1, "+CIREPI: 0,2");
        g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, epoch);
        receive (modem, 1, "+CIREPI: 0,1");
    }
    check_services (modem, 5, 5, 4);
    g_assert_true (status_boolean (modem, "registered"));
    g_assert_true (status_boolean (modem, "sms-available"));
    g_assert_true (pecm30_ims_submit_allowed (modem));
    g_assert_false (status_boolean (modem, "voice-available"));
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
    g_assert_false (control->off_seen || control->stop_requested || control->failure);
    if (!g_str_equal (scenario, "boundary-vops-stale")) {
        receive (modem, 2, "+CIREGU: 1,5");
        check_services (modem, 5, 5, 4);
        receive (modem, 5, "+CIREPI: 1,0");
        check_services (modem, 5, 5, 4);
    }
    if (queued)
        queue_interface_replies (modem);
    receive (modem, 2, "+CIREGU: 1,5");
    if (queued) {
        check_services (modem, 5, 5, 4);
        drain_interface_replies (modem, FALSE);
    }
    check_services (modem, 5, 5, 5);
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), >, epoch);
    g_assert_cmpuint (environment.commands, ==, before + (queued ? 2 : 0));
}

static void
check_service_regrant (GObject *modem, ImsControl *control, const gchar *scenario, guint64 epoch)
{
    guint before = environment.commands;
    gboolean voice = g_str_equal (scenario, "boundary-regrant-voice-stays");
    gboolean sms = g_str_equal (scenario, "boundary-regrant-sms-stays");
    gboolean withdrawn = g_str_equal (scenario, "boundary-regrant-withdrawn");
    gboolean reset = g_str_equal (scenario, "boundary-regrant-reset");
    guint retained = voice ? 1 : sms ? 4 : 0;

    g_assert_null (control->start_task);
    receive (modem, 2, voice ? "+CIREGU: 1,1" : sms ? "+CIREGU: 1,4" : "+CIREGU: 0,0");
    check_services (modem, retained, 5, retained);
    queue_interface_replies (modem);
    receive (modem, 2, "+CIREGU: 1,5");
    g_assert_true (status_boolean (modem, "registered"));
    check_services (modem, 5, 5, retained);
    g_assert_cmpint (status_boolean (modem, "voice-available"), ==, voice);
    g_assert_cmpint (pecm30_ims_submit_allowed (modem), ==, sms);
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, voice ? epoch : 0);
    reply_on (1, "");
    g_assert_true (environment.notification_busy);
    check_services (modem, 5, 5, retained);
    if (withdrawn)
        receive (modem, 2, "+CIREGU: 0,0");
    if (reset)
        receive (modem, 5, "+EIMSPDN: \"init\"");
    reply_on (1, "");
    g_assert_true (pecm30_ims_bearer_drained (modem));
    if (withdrawn || reset) {
        check_services (modem, 0, 5, 0);
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (pecm30_ims_submit_allowed (modem));
        g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
        receive (modem, 2, "+CIREGU: 1,5");
    }
    check_services (modem, 5, 5, 5);
    g_assert_true (pecm30_ims_submit_allowed (modem));
    if (voice)
        g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, epoch);
    else
        g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), >, epoch);
    g_assert_cmpuint (environment.commands, ==, before + 2);
}

static void
check_deferred_query (GObject *modem, ImsControl *control, gboolean near_deadline)
{
    guint deadline_id = control->deadline;
    GSource *deadline = g_main_context_find_source_by_id (NULL, deadline_id);
    guint before;

    control_fire_recheck (modem);
    reply ("+CIREG: 2,0,0");
    before = environment.commands;
    g_source_set_ready_time (deadline, g_get_monotonic_time () + 25 * G_USEC_PER_SEC);
    receive (modem, 4, "+EIF: 100, ipadd, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:AF");
    await_interface (control, TRUE);
    g_assert_nonnull (environment.command[2]);
    control_fire_recheck (modem);
    g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
    g_assert_null (environment.command[0]);
    if (near_deadline)
        g_source_set_ready_time (deadline, g_get_monotonic_time () + 6 * G_USEC_PER_SEC);
    reply_on (2, "");
    await_interface (control, FALSE);
    g_assert_cmpuint (control->deadline, ==, deadline_id);
    g_assert_cmpuint (control->registration_recheck, ==, 0);
    if (near_deadline) {
        g_assert_cmpuint (environment.commands, ==, before + 1);
        receive (modem, 2, "+CIREGU: 1,5");
        while (g_main_context_iteration (NULL, FALSE)) {}
    } else {
        g_assert_cmpuint (environment.commands, ==, before + 2);
        g_assert_cmpuint (control->registration_rechecks_sent, ==, 2);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
        reply ("+CIREG: 2,1,5");
    }
}

static void
check_prefix_fallback (GObject *modem, ImsControl *control)
{
    guint deadline_id = control->deadline;
    GSource *deadline = g_main_context_find_source_by_id (NULL, deadline_id);
    guint timer = control->net->prefix_timer;
    guint before = environment.commands;

    g_assert_cmpuint (timer, !=, 0);
    control_fire_recheck (modem);
    reply ("+CIREG: 2,0,0");
    control_fire_recheck (modem);
    for (guint remaining = 35; remaining >= 20; remaining -= 15) {
        g_assert_true (control->registration_recheck_due);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_source_set_ready_time (deadline, g_get_monotonic_time () + remaining * G_USEC_PER_SEC);
        control->net->prefix_until = g_source_get_ready_time (deadline);
        g_source_set_ready_time (g_main_context_find_source_by_id (NULL, timer), 0);
        g_main_context_iteration (NULL, FALSE);
        g_assert_true (control->net->polling);
        await_interface (control, FALSE);
        g_assert_cmpuint (control->deadline, ==, deadline_id);
        g_assert_cmpuint (control->net->prefix_timer, ==, timer);
        g_assert_false (control->net->global_confirmed);
    }
    g_assert_false (control->registration_recheck_due);
    g_assert_cmpuint (control->registration_rechecks_sent, ==, 2);
    g_assert_cmpuint (environment.commands, ==, before + 2);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
    reply ("+CIREG: 2,0,0");
    g_assert_cmpuint (control->registration_recheck, ==, 0);
    g_assert_false (status_boolean (modem, "registered"));
    receive (modem, 2, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
check_lost_session (GObject *modem, ImsControl *control)
{
    guint before = environment.commands;
    gint64 limit = g_get_monotonic_time () + 4 * G_USEC_PER_SEC;

    while (control->mode != IMS_CONTROL_FAULTED && g_get_monotonic_time () < limit) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_false (pecm30_ims_submit_allowed (modem));
    g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
    g_assert_false (control->registration_known || control->net->global_confirmed);
    receive (modem, 2, "+CIREGU: 1,5");
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_false (status_boolean (modem, "sms-available"));
    g_assert_false (status_boolean (modem, "voice-available"));
    g_assert_true (environment.configuration_record && environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, before);
    stop (modem);
}

int
main (int argc, char **argv)
{
    GObject *modem = start ();
    BearerResult activation = { 0 }, shutdown = { 0 };
    ImsControl *control = ims_control_get (modem);
    Pecm30ImsConfig profile = control_profile ();
    guint64 first_epoch = 0;
    const gchar *scenario = argv[1];
    gboolean late = g_str_equal (scenario, "late");
    gboolean detach_config = g_str_equal (scenario, "boundary-detach-config");
    gboolean detach_crossing = g_str_equal (scenario, "boundary-detach-crossing");
    gboolean detach_deferred = g_str_equal (scenario, "boundary-detach-deferred");
    gboolean detach_query = g_str_equal (scenario, "boundary-detach-query") || detach_deferred;
    gboolean detach_error = g_str_equal (scenario, "detach-rejected");
    gboolean early_prefix = g_str_equal (scenario, "prefix-early-down");
    gboolean early_detach = g_str_equal (scenario, "early-down-detach-first");
    gboolean early_down = g_str_has_prefix (scenario, "early-down-") || early_prefix;
    gboolean stop_withdraw = g_str_equal (scenario, "stop-down-rejected");
    gboolean stop_withdraw_other = g_str_equal (scenario, "stop-down-rejected-other");
    gboolean down_error = g_str_equal (scenario, "down-rejected") || detach_error ||
                          g_str_equal (scenario, "early-down-rejected") || stop_withdraw || stop_withdraw_other;
    gboolean up_error = g_str_equal (scenario, "up-rejected");
    gboolean ack_claim = g_str_equal (scenario, "ack-claim");
    gboolean ack_command = g_str_equal (scenario, "ack-command");
    gboolean ack_prefix = g_str_equal (scenario, "prefix-ack");
    gboolean ack_terminal = ack_prefix || g_str_has_prefix (scenario, "ack-terminal");
    gboolean ack_release = g_str_equal (scenario, "ack-release");
    gboolean extended = g_str_equal (scenario, "extended");
    gboolean double_mtu = g_str_equal (scenario, "double-mtu");
    gboolean address_error = g_str_equal (scenario, "ip-rejected") || g_str_equal (scenario, "ip-timeout");
    gboolean prefix = g_str_has_prefix (scenario, "prefix");
    gboolean overlap = g_str_has_prefix (scenario, "overlap-") || g_str_equal (scenario, "prefix-overlap");
    gboolean address_first = g_str_equal (scenario, "overlap-address");
    gboolean invalid_queue = g_str_has_prefix (scenario, "invalid-queue-");
    gboolean poll_mtu = g_str_equal (scenario, "prefix-poll-mtu");
    gboolean fallback = g_str_equal (scenario, "prefix-fallback");
    gboolean no_ra = g_str_equal (scenario, "prefix-absent") || poll_mtu || fallback;
    gboolean lost = g_str_equal (scenario, "lost-peer") || g_str_has_prefix (scenario, "prefix-lost-");
    gboolean delayed = g_str_has_prefix (scenario, "prefix-delay");
    gboolean readback = g_str_has_prefix (scenario, "prefix-delay-readback");
    gboolean imminent = g_str_equal (scenario, "prefix-delay-readback-imminent");
    gboolean short_window = g_str_equal (scenario, "prefix-delay-readback-short");
    gboolean notified = g_str_equal (scenario, "prefix-delay-readback-notified");
    gboolean spontaneous = g_str_equal (scenario, "prefix-delay-readback-urc");
    gboolean expiring = g_str_equal (scenario, "prefix-delay-readback-expiry");
    gboolean delayed_mtu = g_str_equal (scenario, "prefix-delay-mtu");
    gboolean delayed_link = g_str_has_prefix (scenario, "prefix-delay-link");
    gboolean removed_link = g_str_equal (scenario, "prefix-delay-link-remove");
    gboolean reordered_link = g_str_equal (scenario, "prefix-delay-link-reorder");
    gboolean deferred = g_str_has_prefix (scenario, "deferred-");
    gboolean monitor = g_str_equal (scenario, "prefix-renew") || g_str_equal (scenario, "prefix-ndopt") ||
                       g_str_equal (scenario, "prefix-infinite");
    gboolean early = g_str_equal (scenario, "prefix-early");
    gboolean sms_only = g_str_equal (scenario, "boundary-sms-only");
    gboolean sms_remains = g_str_equal (scenario, "boundary-sms-remains");
    gboolean voice_remains = g_str_equal (scenario, "boundary-voice-remains");
    gboolean rebind = g_str_equal (scenario, "prefix-rebind");
    gboolean final_probe = g_str_has_prefix (scenario, "prefix-vops-final-");
    gboolean prefix_error = prefix && !no_ra && !lost && !delayed && !overlap && !monitor && !early && !rebind &&
                            !ack_prefix && !final_probe && !g_str_equal (scenario, "prefix");
    gboolean waiting = down_error || address_error || prefix_error;
    const gchar *features = "+EMDVER: \"IMS over 3gpp\",\"3\"\n+EMDVER: \"MD_MultiHoming\",\"1\"\n+EMDVER: \"MD_RSRA\",\"1\"";

    if (g_str_equal (scenario, "alias")) {
        g_object_unref (environment.ports[3]);
        environment.ports[3] = g_object_ref (environment.ports[0]);
    }
    if (sms_only)
        profile.volte = profile.vonr = FALSE;
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    if (g_str_has_prefix (scenario, "endpoint-")) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (activation.done && !activation.success);
        g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_false (environment.configuration_record || environment.lease_record || control->configuration_attempted);
        g_assert_null (control->binding);
        g_assert_null (control->net);
        g_clear_error (&activation.error);
        stop (modem);
        return 0;
    }
    if (g_str_equal (scenario, "early-replace") || g_str_equal (scenario, "alias")) {
        if (g_str_equal (scenario, "early-replace")) {
            g_object_unref (environment.ports[0]);
            environment.ports[0] = g_object_new (G_TYPE_OBJECT, NULL);
            reply (features);
        }
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (activation.done && !activation.success);
        g_assert_cmpuint (environment.commands, ==, g_str_equal (scenario, "alias") ? 0 : 1);
        g_assert_false (environment.configuration_record || environment.lease_record || control->configuration_attempted);
        g_assert_null (control->net);
        g_clear_error (&activation.error);
        stop (modem);
        return 0;
    }
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (index ? prerequisite_responses[index] : features);
    reply ("+CIREG: 0,0,0");
    reply_on (1, features);
    reply_on (1, "");
    reply ("");
    reply ("");
    g_assert_true (control->private_requested);
    g_assert_false (control->configuration_attempted);
    g_assert_false (pecm30_ims_data_available (modem));
    guint before_begin = environment.commands;
    await_interface (control, FALSE);
    if (g_str_equal (scenario, "refuse") || g_str_has_suffix (scenario, "-ready")) {
        if (before_begin != environment.commands)
            g_test_message ("unexpected command: %s", (gchar *) g_ptr_array_index (environment.wire, environment.wire->len - 1));
        g_assert_cmpuint (environment.commands, ==, before_begin);
        g_assert_false (control->configuration_attempted || control->net->rsra_accepted || control->net->eif_accepted);
        goto fault;
    }
    g_assert_false (control->configuration_attempted);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EMDRSRA=1");
    if (g_str_equal (scenario, "replace-data")) {
        g_object_unref (environment.ports[0]);
        environment.ports[0] = g_object_new (G_TYPE_OBJECT, NULL);
        reply_on (1, "");
        g_assert_null (environment.command[2]);
        goto fault;
    }
    if (g_str_equal (scenario, "rsra-timeout")) {
        reply_on (1, NULL);
        g_assert_false (control->configuration_attempted);
        goto fault;
    }
    reply_on (1, "");
    g_assert_true (control->net->rsra_accepted && !control->configuration_attempted);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIFCONFIG=3");
    if (g_str_equal (scenario, "eif-surplus")) {
        reply_on (2, "extra");
        g_assert_false (control->configuration_attempted);
        goto fault;
    }
    reply_on (2, "");
    g_assert_true (control->net->eif_accepted);
    g_assert_true (control->configuration_attempted);
    if (g_str_equal (scenario, "boundary-vops-config"))
        receive (modem, 1, "+CIREPI: 0,1");
    if (detach_config || detach_crossing) {
        guint commands = environment.commands;

        receive (modem, 2, "+CIREGU: 1,5");
        g_assert_true (status_boolean (modem, "registered"));
        receive (modem, 1, "+CGEV: NW DETACH");
        g_assert_false (status_boolean (modem, "registered"));
        receive (modem, 2, "+CIREGU: 1,5");
        g_assert_false (control->registration.registered || status_boolean (modem, "registered"));
        g_assert_cmpuint (control->mode, ==, IMS_CONTROL_PREPARING);
        g_assert_true (control->pending && control->net->detached);
        g_assert_cmpuint (environment.commands, ==, commands);
    }
    reply ("");
    if (g_str_equal (scenario, "boundary-vops-stale") || g_str_has_prefix (scenario, "boundary-probe-")) {
        receive (modem, 1, "+CIREPI: 0");
        receive (modem, 5, "+CIREPI: 1,0");
        if (g_str_equal (scenario, "boundary-probe-exhausted"))
            control->registration_rechecks_sent = 2;
    }
    if (g_str_equal (scenario, "boundary-vops-pending"))
        receive (modem, 5, "+CIREPI: 0,0");
    if (detach_config) {
        reply ("+CIREG: 2,1,5");
        g_assert_false (control->registration.registered || status_boolean (modem, "registered"));
        g_assert_cmpuint (control->registration_recheck, ==, 0);
    }
    for (guint generation = 1; generation <= 2; generation++) {
        guint transport = generation == 1 ? 100 : 900;
        g_autofree gchar *up = g_strdup_printf ("+EIF: %u, ifup, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0", transport);
        g_autofree gchar *down = g_strdup_printf ("+EIF: %u, ifdown, 0", transport);
        g_autofree gchar *up_command = g_strdup_printf ("+EIF=%u,\"ifst\",\"up\",2", transport);
        g_autofree gchar *down_command = g_strdup_printf ("+EIF=%u,\"ifst\",\"down\",0", transport);
        g_autofree gchar *mtu = g_strdup_printf ("+EIF: %u, mtu, 1440", transport);
        g_autofree gchar *secondary = g_strdup_printf ("+EIF: %u, ipadd, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:af", transport);

        receive (modem, 1, "+EDRETRY: \"ims\"");
        receive (modem, 4, up);
        if (invalid_queue) {
            guint before = environment.commands;
            if (g_str_equal (scenario, "invalid-queue-duplicate")) {
                receive (modem, 4, secondary);
                g_assert_cmpuint (control->mode, !=, IMS_CONTROL_FAULTED);
                receive (modem, 4, secondary);
            } else if (g_str_equal (scenario, "invalid-queue-owner"))
                receive (modem, 4, "+EIF: 900, ipadd, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:af");
            else if (g_str_equal (scenario, "invalid-queue-primary"))
                receive (modem, 4, "+EIF: 100, ipadd, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01");
            else
                receive (modem, 4, "+EIF: 100, ipdel, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:af");
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
            reply ("+CIREG: 2,1,5");
            g_assert_cmpuint (environment.commands, ==, before);
            g_assert_null (environment.command[2]);
            goto fault;
        }
        if (overlap && !prefix) {
            receive (modem, 4, address_first ? secondary : mtu);
            receive (modem, 4, address_first ? mtu : secondary);
            g_assert_cmpuint (control->mode, !=, IMS_CONTROL_FAULTED);
        }
        if (extended || double_mtu)
            receive (modem, 4, mtu);
        if (double_mtu) {
            guint previous = environment.commands;

            receive (modem, 4, mtu);
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
            g_assert_true (control->pending && environment.configuration_busy);
            reply ("+CIREG: 2,1,5");
            g_assert_true (!control->pending && environment.configuration_busy);
            g_assert_cmpuint (environment.commands, ==, previous);
            goto fault;
        }
        if (generation == 1) {
            g_assert_null (environment.command[2]);
            if (ack_claim) {
                reply_before_dispatch (0, "+CIREG: 2,1,5");
                g_assert_true (control->net->pending);
                queue_interface_replies (modem);
            } else if (!detach_config)
                reply (waiting || deferred || delayed || poll_mtu || fallback || detach_query || final_probe ? "+CIREG: 2,0,0" : "+CIREG: 2,1,5");
            if (detach_config || detach_crossing) {
                g_assert_false (control->net->detached || control->registration.registered);
                g_assert_false (status_boolean (modem, "registered"));
                receive (modem, 2, "+CIREGU: 1,5");
                g_assert_true (status_boolean (modem, "registered"));
            }
            g_assert_false (activation.done);
            if (g_str_equal (scenario, "boundary-up")) {
                g_assert_true (status_boolean (modem, "registered"));
                g_assert_true (status_boolean (modem, "capabilities-known"));
                g_assert_false (status_boolean (modem, "voice-available"));
                g_assert_false (status_boolean (modem, "sms-available"));
                g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            }
        }
        if (g_str_equal (scenario, "withdrawn")) {
            receive (modem, 4, down);
            goto fault;
        }
        if (g_str_equal (scenario, "replace")) {
            g_object_unref (environment.ports[3]);
            environment.ports[3] = g_object_new (G_TYPE_OBJECT, NULL);
        }
        await_interface (control, TRUE);
        if (g_str_equal (scenario, "replace") || g_str_equal (scenario, "wrong-token")) {
            g_assert_null (environment.command[2]);
            goto fault;
        }
        g_assert_nonnull (environment.command[2]);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, up_command);
        if (generation == 1 && ack_command)
            queue_interface_replies (modem);
        if (generation == 1 && (ack_claim || ack_command)) {
            g_assert_true (environment.configuration_busy);
            g_assert_false (environment.notification_busy);
            g_assert_null (environment.command[1]);
        }
        if (g_str_equal (scenario, "timeout")) {
            reply_on (2, NULL);
            g_assert_true (environment.configuration_busy && !control->net->rejected);
            goto fault;
        }
        if (up_error)
            goto reject;
        if (early_down && generation == 1) {
            guint before = environment.commands;

            reply_before_dispatch (2, "");
            g_assert_true (control->net->confirming_up);
            if (g_str_equal (scenario, "early-down-owner")) {
                receive (modem, 4, "+EIF: 900, ifdown, 0");
                goto fault;
            }
            if (early_detach)
                receive (modem, 1, "+CGEV: NW DETACH");
            receive (modem, 4, down);
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
            g_assert_cmpstr (control->net->queued_event, ==, down);
            g_assert_cmpint (control->net->detached, ==, early_detach);
            g_assert_false (status_boolean (modem, "registered"));
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_false (control->registration.registered || status_boolean (modem, "registered"));
            check_services (modem, 0, 5, 0);
            if (g_str_equal (scenario, "early-down-duplicate") || g_str_equal (scenario, "early-down-update")) {
                receive (modem, 4, g_str_equal (scenario, "early-down-update") ? mtu : down);
                g_assert_cmpuint (environment.commands, ==, before);
                goto fault;
            }
            if (g_str_equal (scenario, "early-down-detach")) {
                receive (modem, 1, "+CGEV: NW DETACH");
                g_assert_true (control->net->detached);
            }
            await_interface (control, TRUE);
            if (early_prefix) {
                g_assert_cmpuint (environment.commands, ==, before);
                g_assert_false (control->net->global_confirmed);
                goto fault;
            }
            g_assert_cmpuint (environment.commands, ==, before + 1);
            g_assert_false (activation.done || control->net->prefix_timer || control->net->global_confirmed);
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            goto confirm_down;
        }
        if (generation == 1 && ack_terminal) {
            reply_before_dispatch (2, "");
            g_assert_true (control->net->confirming_up);
            queue_interface_replies (modem);
            g_assert_false (environment.notification_busy);
            if (g_str_equal (scenario, "ack-terminal-reset")) {
                receive (modem, 5, "+EIMSPDN: \"init\"");
                g_assert_cmpuint (ims_bearer_get (modem)->discarded, ==, 2);
                g_assert_false (pecm30_ims_bearer_drained (modem));
            }
            if (g_str_equal (scenario, "ack-terminal-owner")) {
                environment.notification_busy = TRUE;
                await_interface (control, FALSE);
                g_assert_null (environment.command[1]);
                goto fault;
            }
        } else
            reply_on (2, "");
        if (g_str_equal (scenario, "legacy-done")) {
            await_interface (control, FALSE);
            g_assert_false (control->net->global_confirmed || pecm30_ims_data_available (modem));
            g_assert_null (environment.command[2]);
            goto fault;
        }
        if (delayed && generation == 2)
            no_ra = TRUE;
        if (prefix && !no_ra) {
            g_autofree gchar *expected = g_strdup_printf ("+EIF=%u,\"ipadd\",2,\"20:01:0D:B8:00:53:00:01:00:00:00:00:00:00:00:01/64\",0", transport);

            if (early || (rebind && generation == 2)) {
                await_interface (control, FALSE);
                g_assert_true (activation.done && activation.success);
                g_assert_null (control->start_task);
                g_assert_cmpuint (control->deadline, ==, 0);
                g_assert_cmpuint (control->registration_recheck, ==, 0);
                g_assert_cmpuint (control->net->active, ==, transport);
                g_assert_false (control->net->global_confirmed);
                g_assert_cmpuint (control->net->prefix_timer, !=, 0);
                g_assert_cmpint (control->mode, ==, generation == 1 ? IMS_CONTROL_REGISTERED : IMS_CONTROL_WAIT_REGISTRATION);
                guint before = environment.commands;
                guint timer = control->net->prefix_timer;
                environment.sms_submit_active = TRUE;
                g_source_set_ready_time (g_main_context_find_source_by_id (NULL, timer), 0);
                g_main_context_iteration (NULL, FALSE);
                g_assert_false (control->net->polling);
                g_assert_cmpuint (control->net->prefix_timer, ==, timer);
                environment.sms_submit_active = FALSE;
                await_interface (control, TRUE);
                g_assert_cmpuint (control->net->prefix_timer, ==, 0);
                g_assert_cmpuint (environment.commands, ==, before + 1);
                g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            }
            if (delayed) {
                await_interface (control, FALSE);
                g_assert_false (activation.done || control->net->global_confirmed);
                g_assert_cmpuint (control->net->active, ==, transport);
                g_assert_null (environment.command[2]);
                if (readback) {
                    g_assert_cmpuint (control->net->prefix_timer, !=, 0);
                    control_fire_recheck (modem);
                    g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                    reply ("+CIREG: 2,0,0");
                    if (!imminent)
                        control_fire_recheck (modem);
                    g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                    g_assert_true (control->registration_recheck_due == !imminent);
                    g_assert_null (environment.command[0]);
                }
                if (delayed_link) {
                    guint timer = control->net->prefix_timer;
                    guint before = environment.commands;
                    g_assert_cmpuint (timer, !=, 0);
                    for (guint index = 0; index < (removed_link ? 2u : 1u); index++) {
                        const gchar *operation = index ? "ipdel" : "ipadd";
                        g_autofree gchar *indication = g_strdup_printf ("+EIF: 100, %s, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:af", operation);
                        g_autofree gchar *confirmation = g_strdup_printf ("+EIF=100,\"%s\",2,\"FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:AF\"", operation);
                        receive (modem, 4, indication);
                        await_interface (control, TRUE);
                        g_assert_nonnull (environment.command[2]);
                        g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, confirmation);
                        reply_on (2, "");
                        await_interface (control, FALSE);
                        g_assert_cmpuint (control->net->prefix_timer, ==, timer);
                        g_assert_false (activation.done || control->net->global_confirmed);
                    }
                    g_assert_cmpuint (environment.commands, ==, before + (removed_link ? 2 : 1));
                }
                if (delayed_mtu) {
                    GSource *timer = g_main_context_find_source_by_id (NULL, control->net->prefix_timer);
                    g_assert_nonnull (timer);
                    g_usleep (450000);
                    g_source_set_ready_time (timer, 0);
                    g_main_context_iteration (NULL, FALSE);
                    g_assert_true (control->net->polling);
                    receive (modem, 4, mtu);
                }
            }
            await_interface (control, TRUE);
            if (reordered_link || g_str_equal (scenario, "prefix-changed") || g_str_equal (scenario, "prefix-delay-wrong")) {
                g_assert_null (environment.command[2]);
                goto fault;
            }
            g_assert_nonnull (environment.command[2]);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, expected);
            g_assert_true (environment.configuration_busy && !control->net->global_confirmed);
            if (generation == 1 && !early)
                g_assert_false (activation.done);
            if (prefix_error) {
                gboolean rejected = g_str_equal (scenario, "prefix-rejected");

                if (rejected)
                    reject_on (2, MM_MOBILE_EQUIPMENT_ERROR, 100);
                else
                    reply_on (2, NULL);
                await_interface (control, FALSE);
                g_assert_true (control->net->rejected == rejected && environment.configuration_busy != rejected);
                g_assert_false (control->net->global_confirmed);
                goto fault;
            }
            if (!delayed_mtu)
                receive (modem, 4, mtu);
            if (overlap) {
                receive (modem, 4, secondary);
                g_assert_cmpuint (control->mode, !=, IMS_CONTROL_FAULTED);
            }
            if (readback) {
                g_assert_true (control->registration_recheck_due == !imminent);
                g_assert_null (environment.command[0]);
                if (imminent)
                    g_source_set_ready_time (g_main_context_find_source_by_id (NULL, control->registration_recheck),
                                             g_get_monotonic_time () + G_USEC_PER_SEC);
                if (expiring || short_window)
                    g_source_set_ready_time (g_main_context_find_source_by_id (NULL, control->deadline),
                                             g_get_monotonic_time () + (expiring ? 6 : 11) * G_USEC_PER_SEC);
                if (spontaneous)
                    receive (modem, 2, "+CIREGU: 1,5");
            } else if (delayed) {
                receive (modem, 2, "+CIREGU: 1,5");
                g_assert_false (activation.done);
                g_assert_cmpuint (control->registration_rechecks_sent, ==, 0);
            }
            if (ack_prefix && generation == 1) {
                g_assert_false (environment.notification_busy);
                reply_on (2, "");
                while (control->net->pending && control->mode != IMS_CONTROL_FAULTED)
                    g_main_context_iteration (NULL, TRUE);
                g_assert_true (control->net->global_confirmed);
                g_assert_false (activation.done);
                drain_interface_replies (modem, FALSE);
            } else
                reply_on (2, "");
        }
        if (overlap) {
            g_autofree gchar *expected = g_strdup_printf ("+EIF=%u,\"ipadd\",2,\"FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:AF\"", transport);
            await_interface (control, TRUE);
            g_assert_nonnull (environment.command[2]);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, expected);
            g_assert_cmpuint (control->net->confirmed_mtu, ==, address_first ? 1500 : 1440);
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            g_assert_false (pecm30_ims_submit_allowed (modem));
            if (generation == 1)
                g_assert_false (activation.done);
            reply_on (2, "");
        }
        await_interface (control, FALSE);
        if (generation == 1 && !ack_prefix && (ack_claim || ack_command || ack_terminal)) {
            g_assert_false (activation.done);
            if (g_str_equal (scenario, "ack-terminal-timeout") || g_str_equal (scenario, "ack-terminal-reject")) {
                guint before = environment.commands;

                g_assert_true (environment.notification_busy);
                if (g_str_equal (scenario, "ack-terminal-timeout"))
                    reply_on (1, NULL);
                else
                    reject_on (1, MM_MOBILE_EQUIPMENT_ERROR, 100);
                g_assert_cmpuint (environment.commands, ==, before);
                g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 0);
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
                goto fault;
            }
            if (g_str_equal (scenario, "ack-terminal-reset")) {
                g_assert_null (environment.command[1]);
                g_assert_false (control->registration.registered);
                receive (modem, 2, "+CIREGU: 1,5");
                while (g_main_context_iteration (NULL, FALSE)) {}
            } else
                drain_interface_replies (modem, FALSE);
        }
        g_assert_true (control->net->global_confirmed == (prefix && !no_ra));
        if (overlap || (prefix && !no_ra))
            g_assert_cmpuint (control->net->confirmed_mtu, ==, 1440);
        if (readback && generation == 1) {
            g_assert_false (control->registration_recheck_due);
            if (!expiring && !spontaneous && !short_window) {
                GSource *timer;
                gint64 remaining;

                g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                g_assert_null (environment.command[0]);
                g_assert_false (activation.done);
                timer = g_main_context_find_source_by_id (NULL, control->registration_recheck);
                g_assert_nonnull (timer);
                remaining = g_source_get_ready_time (timer) - g_get_monotonic_time ();
                g_assert_cmpint (remaining, >, 4 * G_USEC_PER_SEC);
                g_assert_cmpint (remaining, <=, 5 * G_USEC_PER_SEC);
                if (notified)
                    receive (modem, 2, "+CIREGU: 1,5");
                else
                    control_fire_recheck (modem);
            }
            if (expiring || spontaneous || notified) {
                g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                g_assert_null (environment.command[0]);
                if (expiring)
                    receive (modem, 2, "+CIREGU: 1,5");
            } else {
                g_assert_cmpuint (control->registration_rechecks_sent, ==, 2);
                g_assert_false (activation.done);
                g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
                reply ("+CIREG: 2,1,5");
            }
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_cmpuint (control->registration_recheck, ==, 0);
        }
        if (generation == 1 && deferred)
            check_deferred_query (modem, control, g_str_equal (scenario, "deferred-deadline"));
        if (generation == 1 && fallback)
            check_prefix_fallback (modem, control);
        if (generation == 1 && poll_mtu) {
            guint before = environment.commands;
            guint timer = control->net->prefix_timer;

            g_assert_cmpuint (timer, !=, 0);
            g_source_set_ready_time (g_main_context_find_source_by_id (NULL, timer), 0);
            g_main_context_iteration (NULL, FALSE);
            g_assert_true (control->net->polling);
            receive (modem, 4, mtu);
            receive (modem, 2, "+CIREGU: 1,5");
            await_interface (control, FALSE);
            g_assert_cmpuint (control->net->confirmed_mtu, ==, 1440);
            g_assert_false (control->net->global_confirmed || control->net->polling);
            g_assert_cmpuint (control->net->prefix_timer, ==, timer);
            g_assert_cmpint (control->net->prefix_until, >, g_get_monotonic_time ());
            g_assert_null (control->start_task);
            g_assert_cmpuint (control->registration_recheck, ==, 0);
            control->net->prefix_until = g_get_monotonic_time () + 6 * G_USEC_PER_SEC;
            g_source_set_ready_time (g_main_context_find_source_by_id (NULL, timer), 0);
            g_main_context_iteration (NULL, FALSE);
            g_assert_null (g_main_context_find_source_by_id (NULL, timer));
            g_assert_cmpuint (control->net->prefix_timer, ==, 0);
            g_assert_cmpint (control->net->prefix_until, ==, 0);
            g_assert_cmpuint (environment.commands, ==, before);
        }
        if (generation == 1 && final_probe) {
            gboolean withdrawn = g_str_equal (scenario, "prefix-vops-final-withdrawn");
            gboolean superseded = g_str_equal (scenario, "prefix-vops-final-superseded");
            guint before = environment.commands;

            g_assert_true (control->net->global_confirmed);
            g_assert_false (activation.done);
            control_fire_recheck (modem);
            g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
            receive (modem, 1, "+CIREPI: 0");
            receive (modem, 5, "+CIREPI: 1,0");
            reply ("+CIREG: 2,1,5");
            g_assert_false (activation.done || status_boolean (modem, "voice-available"));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            g_assert_nonnull (environment.command[0]);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
            g_assert_cmpuint (control->registration_rechecks_sent, ==, 2);
            if (withdrawn)
                receive (modem, 1, "+CIREPI: 0,1");
            if (superseded)
                receive (modem, 1, "+CIREGU: 0");
            reply ("+CIREG: 2,1,5");
            if (withdrawn) {
                check_services (modem, 5, 5, 4);
                receive (modem, 1, "+CIREPI: 1,0");
                check_services (modem, 5, 5, 4);
            }
            if (superseded)
                g_assert_false (activation.done || status_boolean (modem, "registered"));
            if (withdrawn || superseded)
                receive (modem, 1, "+CIREGU: 1,5");
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_cmpuint (environment.commands, ==, before + 2);
            g_assert_cmpuint (control->registration_recheck, ==, 0);
            g_assert_false (control->registration_recheck_due);
            check_services (modem, 5, 5, 5);
        }
        if (generation == 1 && g_str_equal (scenario, "boundary-vops-stale")) {
            g_assert_false (activation.done || status_boolean (modem, "voice-available"));
            g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
            g_assert_nonnull (environment.command[0]);
            receive (modem, 1, "+CIREPI: 0");
            receive (modem, 1, "+CIREPI: 1,0");
            reply ("+CIREG: 2,1,5");
            g_assert_null (environment.command[0]);
        }
        if (generation == 1 && g_str_has_prefix (scenario, "boundary-probe-")) {
            guint before = environment.commands;

            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            if (g_str_equal (scenario, "boundary-probe-exhausted")) {
                g_assert_null (environment.command[0]);
                check_services (modem, 5, 5, 4);
                receive (modem, 1, "+CIREGU: 1,5");
            } else {
                g_assert_false (activation.done);
                g_assert_nonnull (environment.command[0]);
                g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
                g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                g_assert_cmpuint (control->registration_recheck, ==, 0);
                if (g_str_equal (scenario, "boundary-probe-withdrawn"))
                    receive (modem, 1, "+CIREPI: 0,1");
                if (g_str_equal (scenario, "boundary-probe-superseded"))
                    receive (modem, 1, "+CIREGU: 0");
                reply ("+CIREG: 2,1,5");
                if (g_str_equal (scenario, "boundary-probe-withdrawn")) {
                    check_services (modem, 5, 5, 4);
                    receive (modem, 1, "+CIREPI: 1,0");
                    check_services (modem, 5, 5, 4);
                    receive (modem, 1, "+CIREGU: 1,5");
                } else if (g_str_equal (scenario, "boundary-probe-superseded")) {
                    g_assert_false (activation.done || status_boolean (modem, "registered"));
                    receive (modem, 1, "+CIREGU: 1,5");
                }
            }
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_cmpuint (environment.commands, ==, before);
            check_services (modem, 5, 5, 5);
        }
        if (generation == 1 && (detach_query || detach_error)) {
            if (detach_query)
                control_fire_recheck (modem);
            if (detach_deferred) {
                reply ("+CIREG: 2,0,0");
                control_fire_recheck (modem);
                g_assert_true (control->registration_recheck_due);
                g_assert_cmpuint (control->registration_rechecks_sent, ==, 1);
                g_assert_null (environment.command[0]);
            }
            network_detach (modem, control, detach_query && !detach_deferred);
            g_assert_false (activation.done);
        } else if (!detach_query && !early_down)
            g_assert_true (waiting ? !activation.done : activation.done && activation.success);
        g_assert_cmpuint (control->net->active, ==, transport);
        if (sms_only) {
            guint before = environment.commands;
            if (generation == 2)
                receive (modem, 2, "+CIREGU: 1,D");
            check_services (modem, generation == 1 ? 5 : 13, 4, 4);
            g_assert_true (status_boolean (modem, "registered"));
            g_assert_true (status_boolean (modem, "sms-available"));
            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_false (status_boolean (modem, "video-available"));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            g_assert_true (pecm30_ims_submit_allowed (modem));
            receive (modem, 2, "+CIREGU: 1,1");
            g_assert_false (pecm30_ims_submit_allowed (modem));
            g_assert_false (status_boolean (modem, "voice-available"));
            receive (modem, 2, "+CIREGU: 1,4");
            g_assert_true (pecm30_ims_submit_allowed (modem));
            g_assert_cmpuint (environment.commands, ==, before);
        }
        if (generation == 1 && !waiting && !sms_only && !detach_query) {
            if (g_str_has_prefix (scenario, "boundary-vops-"))
                check_vops_voice_gate (modem, control, scenario);
            first_epoch = pecm30_ims_control_voice_epoch (modem, NULL);
            g_assert_cmpuint (first_epoch, >, 0);
            for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++)
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, environment.ports[index]), ==,
                                  index == 2 || index == 5 ? 0 : first_epoch);
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, first_epoch);
            if (g_str_has_prefix (scenario, "boundary-")) {
                g_assert_true (status_boolean (modem, "voice-available"));
                g_assert_true (status_boolean (modem, "sms-available"));
            }
            if (g_str_has_prefix (scenario, "boundary-regrant-"))
                check_service_regrant (modem, control, scenario, first_epoch);
            if (g_str_equal (scenario, "boundary-extra-video")) {
                receive (modem, 2, "+CIREGU: 1,\"0d\"");
                check_services (modem, 13, 5, 5);
                g_assert_true (status_boolean (modem, "voice-available"));
                g_assert_true (status_boolean (modem, "sms-available"));
                g_assert_false (status_boolean (modem, "video-available"));
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, first_epoch);
            }
            if (sms_remains || voice_remains) {
                guint before = environment.commands;
                receive (modem, 2, sms_remains ? "+CIREGU: 1,4" : "+CIREGU: 1,1");
                check_services (modem, sms_remains ? 4 : 1, 5, sms_remains ? 4 : 1);
                g_assert_true (status_boolean (modem, "registered"));
                g_assert_cmpint (status_boolean (modem, "sms-available"), ==, sms_remains);
                g_assert_cmpint (status_boolean (modem, "voice-available"), ==, voice_remains);
                g_assert_cmpint (pecm30_ims_submit_allowed (modem), ==, sms_remains);
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, voice_remains ? first_epoch : 0);
                receive (modem, 4, mtu);
                g_assert_true (ims_private_busy (control));
                receive (modem, 2, "+CIREGU: 1,5");
                check_services (modem, 5, 5, sms_remains ? 4 : 1);
                g_assert_cmpint (status_boolean (modem, "sms-available"), ==, sms_remains);
                g_assert_cmpint (status_boolean (modem, "voice-available"), ==, voice_remains);
                g_assert_false (pecm30_ims_submit_allowed (modem));
                await_interface (control, FALSE);
                g_assert_true (status_boolean (modem, "voice-available"));
                g_assert_true (pecm30_ims_submit_allowed (modem));
                guint64 restored = pecm30_ims_control_voice_epoch (modem, NULL);
                check_services (modem, 5, 5, 5);
                if (voice_remains)
                    g_assert_cmpuint (restored, ==, first_epoch);
                else
                    g_assert_cmpuint (restored, >, first_epoch);
                receive (modem, 2, "+CIREGU: 1");
                g_assert_false (pecm30_ims_submit_allowed (modem));
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
                receive (modem, 2, "+CIREGU: 1,4");
                check_services (modem, 4, 5, 0);
                g_assert_false (status_boolean (modem, "sms-available"));
                g_assert_false (pecm30_ims_submit_allowed (modem));
                receive (modem, 2, "+CIREGU: 1,5");
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), >, restored);
                g_assert_cmpuint (environment.commands, ==, before);
            }
            if (g_str_equal (scenario, "boundary-busy") || g_str_equal (scenario, "boundary-capability")) {
                guint before = environment.commands;
                receive (modem, 4, mtu);
                g_assert_true (ims_private_busy (control));
                receive (modem, 2, g_str_equal (scenario, "boundary-busy") ? "+CIREGU: 0,0" : "+CIREGU: 1,4");
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
                receive (modem, 2, "+CIREGU: 1,5");
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
                g_assert_false (status_boolean (modem, "voice-available"));
                await_interface (control, FALSE);
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), >, first_epoch);
                g_assert_cmpuint (environment.commands, ==, before);
                g_assert_true (status_boolean (modem, "voice-available"));
            }
            if (g_str_equal (scenario, "boundary-detach"))
                network_detach (modem, control, FALSE);
            if (lost) {
                check_lost_session (modem, control);
                return 0;
            }
        }
        if (generation == 2 && !sms_only) {
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
            g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            g_assert_false (status_boolean (modem, "registration-known"));
            g_assert_false (status_boolean (modem, "registered"));
            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_false (status_boolean (modem, "sms-available"));
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_REGISTERED);
            if (detach_query || early_down) {
                while (g_main_context_iteration (NULL, FALSE)) {}
                g_assert_true (activation.done && activation.success);
            }
            g_assert_true (pecm30_ims_control_submit_allowed (modem, control));
            g_assert_true (status_boolean (modem, "registered"));
            g_assert_true (status_boolean (modem, "voice-available"));
            g_assert_true (status_boolean (modem, "sms-available"));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), >, first_epoch);
            for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++) {
                GObject *original = environment.ports[index];

                environment.ports[index] = g_object_new (G_TYPE_OBJECT, NULL);
                check_services (modem, 5, 5, 0);
                g_assert_false (pecm30_ims_submit_allowed (modem));
                g_assert_false (status_boolean (modem, "voice-available"));
                g_assert_false (status_boolean (modem, "sms-available"));
                g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
                g_object_unref (environment.ports[index]);
                environment.ports[index] = original;
                g_assert_true (pecm30_ims_submit_allowed (modem));
            }
        }
        if (monitor) {
            guint before = environment.commands;
            guint64 epoch = pecm30_ims_control_voice_epoch (modem, NULL);
            gint64 deadline = g_get_monotonic_time () + 4800000;

            while (g_get_monotonic_time () < deadline) {
                g_main_context_iteration (NULL, FALSE);
                g_usleep (10000);
            }
            g_assert_cmpuint (environment.commands, ==, before);
            g_assert_true (status_boolean (modem, "registered"));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, epoch);
        }
        if (extended || address_error) {
            guint commands_before = environment.commands;

            g_assert_cmpuint (control->net->confirmed_mtu, ==, extended ? 1440 : 1500);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, up_command);
            receive (modem, 4, mtu);
            await_interface (control, FALSE);
            g_assert_cmpuint (environment.commands, ==, commands_before);
            for (guint index = 0; index < (generation == 1 ? 2u : 1u); index++) {
                const gchar *kind = index ? "ipdel" : "ipadd";
                g_autofree gchar *event = g_strdup_printf ("+EIF: %u, %s, 2, fe:80:00:00:00:00:00:00:00:00:00:00:00:00:00:af", transport, kind);
                g_autofree gchar *expected = g_strdup_printf ("+EIF=%u,\"%s\",2,\"FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:AF\"", transport, kind);

                receive (modem, 4, event);
                await_interface (control, TRUE);
                g_assert_nonnull (environment.command[2]);
                g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, expected);
                if (address_error) {
                    gboolean rejected = g_str_equal (scenario, "ip-rejected");

                    g_assert_true (environment.configuration_busy);
                    if (rejected)
                        reject_on (2, MM_MOBILE_EQUIPMENT_ERROR, 100);
                    else
                        reply_on (2, NULL);
                    await_interface (control, FALSE);
                    g_assert_true (control->net->rejected == rejected && environment.configuration_busy != rejected);
                    g_assert_cmpuint (control->net->active, ==, transport);
                    g_assert_false (control->off_proved || pecm30_ims_data_available (modem));
                    goto fault;
                }
                reply_on (2, "");
                await_interface (control, FALSE);
                g_assert_cmpuint (control->net->active, ==, transport);
            }
        }
        if (late && generation == 2) {
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
            receive (modem, 1, "+EIMCFLAG: 0");
            reply ("");
            reply ("+CIREG: 2,0,0");
            reply ("");
            reply ("+CIREG: 0,0,0");
            g_assert_true (control->net->release_waiting);
            g_assert_true (environment.configuration_record && environment.lease_record);
            g_assert_null (environment.command[1]);
        }
        if ((stop_withdraw || stop_withdraw_other) && generation == 2) {
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_STOPPING);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSCFG=0,0,0,0,0,0");
            g_assert_false (control->off_seen);
            reply ("");
            g_assert_true (control->off_accepted);
            g_assert_false (control->off_seen);
            g_assert_null (environment.command[0]);
        }
        receive (modem, 4, down);
        g_assert_cmpuint (control->net->prefix_timer, ==, 0);
        g_assert_cmpint (control->net->prefix_until, ==, 0);
        if (g_str_equal (scenario, "boundary-down")) {
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
            g_assert_false (status_boolean (modem, "registered"));
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_false (status_boolean (modem, "sms-available"));
            g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
        }
        await_interface (control, TRUE);
confirm_down:
        g_assert_nonnull (environment.command[2]);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, down_command);
        if (down_error && (!(stop_withdraw || stop_withdraw_other) || generation == 2)) {
reject:
            if (g_str_equal (scenario, "down-rejected") || stop_withdraw || stop_withdraw_other) {
                GTask *task = g_steal_pointer (&environment.command[2]);
                guint parsed;

                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: 5636 and text", &parsed));
                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: 5636\n", &parsed));
                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: +5636", &parsed));
                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: 65536", &parsed));
                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: 05636", &parsed));
                g_assert_false (ims_private_unknown_cme ("Unknown mobile equipment error: ", &parsed));
                g_task_return_new_error (task, MM_MOBILE_EQUIPMENT_ERROR, 100,
                                         stop_withdraw_other ? "Unknown mobile equipment error: 100" :
                                         "Unknown mobile equipment error: 5636");
                environment.callback[2] (g_task_get_source_object (task), G_ASYNC_RESULT (task), environment.user_data[2]);
                g_object_unref (task);
                while (g_main_context_iteration (NULL, FALSE)) {}
            } else
                reject_on (2, MM_MOBILE_EQUIPMENT_ERROR, 100);
            await_interface (control, FALSE);
            g_assert_true (control->net->rejected);
            {
                g_autoptr(GVariant) state = pecm30_ims_control_snapshot (modem);
                guint code;

                g_assert_true (g_variant_lookup (state, "private-interface-mm-error", "u", &code));
                g_assert_cmpuint (code, ==, 100);
                if (g_str_equal (scenario, "down-rejected") || stop_withdraw || stop_withdraw_other) {
                    g_assert_true (g_variant_lookup (state, "private-interface-cme", "u", &code));
                    g_assert_cmpuint (code, ==, stop_withdraw_other ? 100 : 5636);
                } else
                    g_assert_false (g_variant_lookup (state, "private-interface-cme", "u", &code));
            }
            if (stop_withdraw_other) {
                g_assert_false (control->net->withdrawn);
                g_assert_true (control->net->rejected);
                g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
                g_assert_nonnull (control->failure);
                g_assert_true (shutdown.done && !shutdown.success);
                g_clear_error (&shutdown.error);
                g_assert_true (environment.configuration_record && environment.lease_record);
                g_assert_false (status_boolean (modem, "registered"));
                g_assert_null (environment.command[0]);
                g_assert_null (environment.command[2]);
                stop (modem);
                return 0;
            }
            if (stop_withdraw) {
                g_assert_true (control->net->withdrawn);
                g_assert_cmpuint (control->net->active, ==, 0);
                g_assert_cmpuint (control->mode, ==, IMS_CONTROL_STOPPING);
                g_assert_false (control->off_seen);
                g_assert_false (control->failure != NULL);
                g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
                reply ("+CIREG: 2,0,0");
                g_assert_true (control->off_proved);
                g_assert_true (g_str_has_prefix (g_ptr_array_index (environment.wire, environment.wire->len - 1), "+CIREG="));
                reply ("");
                g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
                reply ("+CIREG: 0,0,0");
                for (gint64 limit = g_get_monotonic_time () + 5 * G_USEC_PER_SEC;
                     control->net && g_get_monotonic_time () < limit;) {
                    while (g_main_context_iteration (NULL, FALSE)) {}
                    g_usleep (1000);
                }
                g_assert_null (control->net);
                g_assert_false (shutdown.done);
                g_assert_nonnull (environment.command[1]);
                reply_on (1, "");
                while (g_main_context_iteration (NULL, FALSE)) {}
                g_assert_true (shutdown.done && shutdown.success);
                g_assert_cmpuint (control->mode, ==, IMS_CONTROL_STOPPED);
                g_assert_false (status_boolean (modem, "registered"));
                g_assert_false (environment.configuration_record || environment.lease_record);
                g_assert_null (environment.command[0]);
                g_assert_null (environment.command[1]);
                g_assert_null (environment.command[2]);
                stop (modem);
                return 0;
            }
            g_assert_false (environment.configuration_busy || ims_private_busy (control));
            g_assert_cmpuint (control->net->active, ==, down_error ? 100 : 0);
            g_assert_false (control->off_proved || pecm30_ims_data_available (modem));
            goto fault;
        }
        if (generation == 2 && !late) {
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
            g_assert_null (environment.command[0]);
        }
        reply_on (2, "");
        await_interface (control, FALSE);
        if (generation == 2 && late)
            goto unsubscribed;
        g_assert_cmpuint (control->net->active, ==, 0);
        g_assert_cmpuint (pecm30_ims_control_voice_epoch (modem, NULL), ==, 0);
        g_assert_false (control->net->global_confirmed);
        if (generation == 1) {
            g_assert_cmpuint (control->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
            g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            g_assert_false (status_boolean (modem, "registered"));
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_false (pecm30_ims_control_submit_allowed (modem, control));
            g_assert_false (status_boolean (modem, "registered"));
            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_false (status_boolean (modem, "sms-available"));
        }
    }
    receive (modem, 1, "+EIMCFLAG: 0");
    reply ("");
    reply ("+CIREG: 2,0,0");
    reply ("");
    if (ack_release) {
        reply_before_dispatch (0, "+CIREG: 0,0,0");
        g_assert_true (control->net->releasing);
        queue_interface_replies (modem);
        g_assert_false (environment.notification_busy);
    } else
        reply ("+CIREG: 0,0,0");
    g_assert_true (environment.configuration_record && environment.lease_record);
    g_assert_null (environment.command[1]);
    await_interface (control, FALSE);
unsubscribed:
    g_assert_null (control->net);
    if (ack_release) {
        g_assert_false (shutdown.done);
        drain_interface_replies (modem, TRUE);
        g_assert_false (shutdown.done);
    }
    g_assert_nonnull (environment.command[1]);
    reply_on (1, "");
    g_assert_true (shutdown.done && shutdown.success);
    g_assert_false (environment.configuration_record || environment.lease_record);
    stop (modem);
    return 0;
fault:
    await_interface (control, FALSE);
    g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_true (environment.configuration_record && environment.lease_record);
    g_assert_true (activation.done && !activation.success);
    g_clear_error (&activation.error);
    stop (modem);
    return 0;
}
