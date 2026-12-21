#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "pecm30-wireplumber-media-gate.c"
#include "pecm30-speech-reservation.c"

typedef struct {
    gboolean done, success;
    GError *error;
} Reply;

static struct {
    WpCore *core;
    Pecm30MediaGate *gate;
    GDBusConnection *wp_bus, *manager_bus;
    GDBusNodeInfo *manager_xml;
    guint registrations[3];
    GObject *owner;
    Pecm30SpeechReservation *reservation;
    GMainContext *context;
    guint32 main_pid;
    guint faults, queries, pid_reads;
    gboolean valid, activated, hold_unit, drift_pid;
    const gchar *active;
    GDBusMethodInvocation *pending;
    guint64 generation;
} fixture;

static GTestDBus *private_bus;
static const gchar *unit_path = "/org/freedesktop/systemd1/unit/wireplumber_2eservice";

static void
iterate (void)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
    if (fixture.context)
        while (g_main_context_iteration (fixture.context, FALSE)) {}
}

static void
wait_reply (Reply *reply)
{
    gint64 deadline = g_get_monotonic_time () + 3000000;

    while (!reply->done && g_get_monotonic_time () < deadline) {
        iterate ();
        g_usleep (1000);
    }
    g_assert_true (reply->done);
}

static void
drain (void)
{
    gint64 deadline = g_get_monotonic_time () + 50000;

    while (g_get_monotonic_time () < deadline) {
        iterate ();
        g_usleep (1000);
    }
}

static GDBusConnection *
connect_private_bus (void)
{
    g_autoptr(GError) error = NULL;
    GDBusConnection *bus = g_dbus_connection_new_for_address_sync (g_test_dbus_get_bus_address (private_bus),
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);

    g_assert_no_error (error);
    g_dbus_connection_set_exit_on_close (bus, FALSE);
    return bus;
}

static void
manager_method (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                const gchar *method, GVariant *arguments, GDBusMethodInvocation *invocation, gpointer data)
{
    const gchar *name = NULL;

    g_assert_cmpstr (method, ==, "GetUnit");
    g_variant_get (arguments, "(&s)", &name);
    g_assert_cmpstr (name, ==, "wireplumber.service");
    fixture.queries++;
    if (fixture.hold_unit) {
        g_assert_null (fixture.pending);
        fixture.pending = g_object_ref (invocation);
    } else
        g_dbus_method_invocation_return_value (invocation, g_variant_new ("(o)", unit_path));
}

static GVariant *
manager_property (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                  const gchar *property, GError **error, gpointer data)
{
    if (!g_strcmp0 (property, "MainPID")) {
        fixture.pid_reads++;
        return g_variant_new_uint32 (fixture.main_pid + (fixture.drift_pid && fixture.pid_reads > 1));
    }
    if (!g_strcmp0 (property, "Id"))
        return g_variant_new_string ("wireplumber.service");
    if (!g_strcmp0 (property, "LoadState"))
        return g_variant_new_string ("loaded");
    if (!g_strcmp0 (property, "ActiveState"))
        return g_variant_new_string (fixture.active);
    return g_variant_new_string ("running");
}

static const GDBusInterfaceVTable manager_vtable = {.method_call = manager_method, .get_property = manager_property};

static void
activation_done (GObject *object, GAsyncResult *result, gpointer data)
{
    g_autoptr(GError) error = NULL;

    g_assert_true (wp_object_activate_finish (WP_OBJECT (object), result, &error));
    g_assert_no_error (error);
    fixture.activated = TRUE;
}

static gboolean
physical_valid (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    if (!fixture.valid) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_CLOSED, "Explicit physical provider fixture changed");
        return FALSE;
    }
    g_assert_cmpstr (scope->binding, ==, "media-attestation-fixture");
    return TRUE;
}

static void
reservation_faulted (GObject *object, GError *error, gpointer data)
{
    fixture.faults++;
}

static void
done (GObject *object, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;

    g_assert_true (g_main_context_get_thread_default () == fixture.context);
    reply->success = pecm30_speech_reservation_finish (PECM30_SPEECH_RESERVATION (object), result, &reply->error);
    reply->done = TRUE;
}

static void
begin (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) named = NULL;
    Pecm30SpeechScope scope = {.binding = "media-attestation-fixture", .epoch = 1, .generation = 7, .timeout_ms = 1500};
    Reply acquired = {0};
    gboolean bound = FALSE;
    gint64 deadline;

    memset (&fixture, 0, sizeof (fixture));
    fixture.valid = TRUE;
    fixture.main_pid = getpid ();
    fixture.active = "active";
    fixture.core = wp_core_new (NULL, NULL, NULL);
    fixture.gate = PECM30_MEDIA_GATE (wireplumber__module_init (fixture.core, NULL, &error));
    g_assert_no_error (error);
    wp_object_activate (WP_OBJECT (fixture.gate), WP_PLUGIN_FEATURE_ENABLED, NULL, activation_done, NULL);
    while (!fixture.activated)
        g_main_context_iteration (NULL, TRUE);
    fixture.wp_bus = connect_private_bus ();
    fixture.manager_bus = connect_private_bus ();
    gate_attach_bus (fixture.gate, fixture.wp_bus);
    deadline = g_get_monotonic_time () + 2000000;
    while (!fixture.gate->name_held && g_get_monotonic_time () < deadline) {
        iterate ();
        g_usleep (1000);
    }
    g_assert_true (fixture.gate->name_held);
    g_signal_emit_by_name (fixture.gate, "bind-monitor", PECM30_MEDIA_GATE_POLICY, &fixture.generation);
    g_signal_emit_by_name (fixture.gate, "bind-card", fixture.generation, 5U, PECM30_MEDIA_GATE_CARD_ID, &bound);
    g_assert_true (bound);
    named = g_dbus_connection_call_sync (fixture.manager_bus, BUS_NAME, BUS_PATH, BUS_NAME, "RequestName",
        g_variant_new ("(su)", USER_MANAGER, 4U), G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    g_assert_no_error (error);
    fixture.manager_xml = g_dbus_node_info_new_for_xml (
        "<node><interface name='org.freedesktop.systemd1.Manager'><method name='GetUnit'>"
        "<arg type='s' direction='in'/><arg type='o' direction='out'/></method></interface>"
        "<interface name='org.freedesktop.systemd1.Unit'><property name='Id' type='s' access='read'/>"
        "<property name='LoadState' type='s' access='read'/><property name='ActiveState' type='s' access='read'/>"
        "<property name='SubState' type='s' access='read'/></interface>"
        "<interface name='org.freedesktop.systemd1.Service'><property name='MainPID' type='u' access='read'/></interface></node>", &error);
    g_assert_no_error (error);
    for (guint index = 0; index < G_N_ELEMENTS (fixture.registrations); index++) {
        fixture.registrations[index] = g_dbus_connection_register_object (fixture.manager_bus,
            index ? unit_path : USER_MANAGER_PATH, fixture.manager_xml->interfaces[index], &manager_vtable, NULL, NULL, &error);
        g_assert_no_error (error);
    }
    fixture.owner = g_object_new (G_TYPE_OBJECT, NULL);
    fixture.context = g_main_context_new ();
    g_main_context_push_thread_default (fixture.context);
    fixture.reservation = pecm30_speech_reservation_new (fixture.owner, &scope, g_test_dbus_get_bus_address (private_bus), 5, physical_valid, &error);
    g_assert_no_error (error);
    g_signal_connect (fixture.reservation, "fault", G_CALLBACK (reservation_faulted), NULL);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, done, &acquired);
    wait_reply (&acquired);
    g_assert_no_error (acquired.error);
    g_assert_true (acquired.success);
    fixture.reservation->authenticated = TRUE;
    fixture.reservation->user_uid = getuid ();
}

static void
late_reply (void)
{
    if (fixture.pending) {
        g_dbus_method_invocation_return_value (fixture.pending, g_variant_new ("(o)", unit_path));
        g_clear_object (&fixture.pending);
    }
}

static void
end (void)
{
    late_reply ();
    g_object_run_dispose (G_OBJECT (fixture.reservation));
    g_clear_object (&fixture.reservation);
    drain ();
    g_main_context_pop_thread_default (fixture.context);
    g_clear_pointer (&fixture.context, g_main_context_unref);
    wp_object_deactivate (WP_OBJECT (fixture.gate), WP_PLUGIN_FEATURE_ENABLED);
    g_clear_object (&fixture.gate);
    for (guint index = 0; index < G_N_ELEMENTS (fixture.registrations); index++)
        g_dbus_connection_unregister_object (fixture.manager_bus, fixture.registrations[index]);
    g_dbus_connection_close_sync (fixture.wp_bus, NULL, NULL);
    g_dbus_connection_close_sync (fixture.manager_bus, NULL, NULL);
    g_clear_object (&fixture.wp_bus);
    g_clear_object (&fixture.manager_bus);
    g_clear_pointer (&fixture.manager_xml, g_dbus_node_info_unref);
    g_clear_object (&fixture.owner);
    g_clear_object (&fixture.core);
    drain ();
}

static void
prove (void)
{
    Reply reply = {0};

    pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &reply);
    wait_reply (&reply);
    g_assert_no_error (reply.error);
    g_assert_true (reply.success);
    g_assert_true (fixture.reservation->gate_verified);
    g_assert_cmpuint (fixture.reservation->gate_generation, ==, fixture.generation);
    g_assert_cmpuint (fixture.reservation->gate_pid, ==, getpid ());
    g_assert_cmpstr (fixture.reservation->gate_owner, ==, g_dbus_connection_get_unique_name (fixture.wp_bus));
}

static void
assert_fault_retains_reservation (void)
{
    drain ();
    g_assert_cmpint (fixture.reservation->mode, ==, RESERVATION_FAULTED);
    g_assert_true (fixture.reservation->held);
    g_assert_false (fixture.reservation->gate_verified);
    g_assert_cmpuint (fixture.faults, ==, 1);
}

static void
wait_pending (void)
{
    gint64 deadline = g_get_monotonic_time () + 1000000;

    while (!fixture.pending && g_get_monotonic_time () < deadline) {
        iterate ();
        g_usleep (1000);
    }
    g_assert_nonnull (fixture.pending);
}

static void
test_real_plugin_private_bus_and_repeat_blocked_health_checks (void)
{
    Reply checked = {0}, released_reply = {0};
    int descriptor;

    begin ();
    prove ();
    descriptor = open (PECM30_MEDIA_GATE_DIRECTORY "/blocked", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0640);
    g_assert_cmpint (descriptor, >=, 0);
    close (descriptor);
    pecm30_speech_reservation_check (fixture.reservation, NULL, done, &checked);
    wait_reply (&checked);
    g_assert_no_error (checked.error);
    g_assert_true (checked.success && fixture.reservation->gate_verified);
    g_assert_cmpint (unlink (PECM30_MEDIA_GATE_DIRECTORY "/blocked"), ==, 0);
    pecm30_speech_reservation_release (fixture.reservation, NULL, done, &released_reply);
    wait_reply (&released_reply);
    g_assert_no_error (released_reply.error);
    g_assert_false (fixture.reservation->gate_verified);
    end ();
}

static void
test_missing_gate_or_wrong_identity_never_passes (void)
{
    for (guint variant = 0; variant < 7; variant++) {
        Reply reply = {0};
        gboolean bound;

        begin ();
        if (!variant)
            gate_attach_bus (fixture.gate, NULL);
        else if (variant == 1)
            fixture.main_pid++;
        else if (variant == 2)
            fixture.reservation->user_uid++;
        else if (variant == 3)
            fixture.active = "inactive";
        else if (variant == 4)
            g_signal_emit_by_name (fixture.gate, "unbind-monitor", fixture.generation, &bound);
        else {
            g_signal_emit_by_name (fixture.gate, "bind-card", fixture.generation, 6U, PECM30_MEDIA_GATE_CARD_ID, &bound);
            if (variant == 6)
                g_signal_emit_by_name (fixture.gate, "unbind-card", fixture.generation, 5U, &bound);
        }
        drain ();
        pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &reply);
        wait_reply (&reply);
        g_assert_false (reply.success);
        g_assert_nonnull (reply.error);
        g_clear_error (&reply.error);
        assert_fault_retains_reservation ();
        end ();
    }
}

static void
test_unauthenticated_adapter_is_not_upgraded_by_a_good_gate (void)
{
    Reply reply = {0};

    begin ();
    fixture.reservation->authenticated = FALSE;
    pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &reply);
    wait_reply (&reply);
    g_assert_false (reply.success);
    g_assert_error (reply.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&reply.error);
    g_assert_cmpuint (fixture.queries, ==, 0);
    g_assert_cmpuint (fixture.faults, ==, 0);
    end ();
}

static void
test_blocked_start_is_rejected_but_not_mistaken_for_lost_binding (void)
{
    Reply reply = {0};
    int descriptor;

    begin ();
    descriptor = open (PECM30_MEDIA_GATE_DIRECTORY "/blocked.next", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0640);
    g_assert_cmpint (descriptor, >=, 0);
    close (descriptor);
    pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &reply);
    wait_reply (&reply);
    g_assert_false (reply.success);
    g_clear_error (&reply.error);
    assert_fault_retains_reservation ();
    g_assert_cmpint (unlink (PECM30_MEDIA_GATE_DIRECTORY "/blocked.next"), ==, 0);
    end ();
}

static void
test_actual_owner_and_binding_changes_revoke_proof (void)
{
    for (guint variant = 0; variant < 5; variant++) {
        gboolean result;

        begin ();
        prove ();
        if (!variant)
            g_signal_emit_by_name (fixture.gate, "unbind-card", fixture.generation, 5U, &result);
        else if (variant == 1)
            g_dbus_connection_close_sync (fixture.wp_bus, NULL, NULL);
        else if (variant == 2)
            g_dbus_connection_close_sync (fixture.manager_bus, NULL, NULL);
        else if (variant == 4)
            g_dbus_connection_emit_signal (fixture.manager_bus, NULL, unit_path, "org.freedesktop.DBus.Properties",
                "PropertiesChanged", g_variant_new ("(s)", "invalid-shape"), NULL);
        else {
            GVariantBuilder changed, invalidated;

            g_variant_builder_init (&changed, G_VARIANT_TYPE_VARDICT);
            g_variant_builder_init (&invalidated, G_VARIANT_TYPE ("as"));
            g_variant_builder_add (&invalidated, "s", "MainPID");
            g_dbus_connection_emit_signal (fixture.manager_bus, NULL, unit_path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                g_variant_new ("(sa{sv}as)", USER_SERVICE, &changed, &invalidated), NULL);
        }
        assert_fault_retains_reservation ();
        end ();
    }
}

static void
test_spoofed_binding_signal_is_ignored (void)
{
    Reply checked = {0};

    begin ();
    prove ();
    g_dbus_connection_emit_signal (fixture.manager_bus, NULL, PECM30_MEDIA_GATE_PATH, PECM30_MEDIA_GATE_INTERFACE,
        "BindingChanged", NULL, NULL);
    drain ();
    g_assert_cmpuint (fixture.faults, ==, 0);
    pecm30_speech_reservation_check (fixture.reservation, NULL, done, &checked);
    wait_reply (&checked);
    g_assert_no_error (checked.error);
    g_assert_true (checked.success);
    end ();
}

static void
test_drift_without_signal_is_found_on_recheck (void)
{
    for (guint variant = 0; variant < 2; variant++) {
        Reply checked = {0};

        begin ();
        prove ();
        if (variant)
            fixture.gate->generation++;
        else
            fixture.main_pid++;
        pecm30_speech_reservation_check (fixture.reservation, NULL, done, &checked);
        wait_reply (&checked);
        g_assert_false (checked.success);
        g_clear_error (&checked.error);
        assert_fault_retains_reservation ();
        end ();
    }
}

static void
test_pending_cancel_timeout_scope_change_and_late_reply (void)
{
    for (guint variant = 0; variant < 4; variant++) {
        Reply reply = {0};
        g_autoptr(GCancellable) cancel = g_cancellable_new ();
        gboolean result;
        guint queries;

        begin ();
        fixture.reservation->scope.timeout_ms = 300;
        fixture.hold_unit = TRUE;
        pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, cancel, done, &reply);
        wait_pending ();
        queries = fixture.queries;
        if (!variant)
            g_cancellable_cancel (cancel);
        else if (variant == 1) {
            fixture.valid = FALSE;
            late_reply ();
        } else if (variant == 2)
            g_signal_emit_by_name (fixture.gate, "unbind-card", fixture.generation, 5U, &result);
        wait_reply (&reply);
        g_assert_false (reply.success);
        g_assert_nonnull (reply.error);
        g_clear_error (&reply.error);
        late_reply ();
        assert_fault_retains_reservation ();
        g_assert_cmpuint (fixture.queries, ==, queries);
        end ();
    }
}

static void
test_concurrent_check_does_not_mutate_pending_require_clear (void)
{
    Reply first = {0}, other = {0};

    begin ();
    fixture.hold_unit = TRUE;
    pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &first);
    wait_pending ();
    pecm30_speech_reservation_check_media_gate (fixture.reservation, FALSE, NULL, done, &other);
    wait_reply (&other);
    g_assert_false (other.success);
    g_clear_error (&other.error);
    g_assert_true (fixture.reservation->gate_clear);
    fixture.hold_unit = FALSE;
    late_reply ();
    wait_reply (&first);
    g_assert_no_error (first.error);
    g_assert_true (first.success);
    end ();
}

static void
test_stale_native_generation_cannot_unbind_new_monitor (void)
{
    guint64 next = 0;
    gboolean result = TRUE;

    begin ();
    g_signal_emit_by_name (fixture.gate, "bind-monitor", PECM30_MEDIA_GATE_POLICY, &next);
    g_assert_cmpuint (next, >, fixture.generation);
    g_signal_emit_by_name (fixture.gate, "bind-card", next, 5U, PECM30_MEDIA_GATE_CARD_ID, &result);
    g_assert_true (result);
    g_signal_emit_by_name (fixture.gate, "unbind-card", fixture.generation, 5U, &result);
    g_assert_false (result);
    g_signal_emit_by_name (fixture.gate, "unbind-monitor", fixture.generation, &result);
    g_assert_false (result);
    fixture.generation = next;
    drain ();
    prove ();
    end ();
}

static void
test_service_is_rechecked_after_native_status (void)
{
    Reply reply = {0};

    begin ();
    fixture.drift_pid = TRUE;
    pecm30_speech_reservation_check_media_gate (fixture.reservation, TRUE, NULL, done, &reply);
    wait_reply (&reply);
    g_assert_false (reply.success);
    g_clear_error (&reply.error);
    g_assert_cmpuint (fixture.pid_reads, ==, 2);
    assert_fault_retains_reservation ();
    end ();
}

static void
test_typed_status_matrix_rejects_missing_wrong_and_foreign_values (void)
{
    begin ();
    fixture.reservation->gate_clear = TRUE;
    for (guint variant = 0; variant <= 13; variant++) {
        GVariantBuilder status, cards;
        g_autoptr(GVariant) properties = NULL;

        g_variant_builder_init (&status, G_VARIANT_TYPE_VARDICT);
        if (variant != 1)
            g_variant_builder_add (&status, "{sv}", "protocol", variant == 2 ? g_variant_new_string ("1") :
                g_variant_new_uint32 (variant == 3 ? 2 : PECM30_MEDIA_GATE_PROTOCOL));
        g_variant_builder_add (&status, "{sv}", "policy", g_variant_new_string (variant == 4 ? "other" : PECM30_MEDIA_GATE_POLICY));
        g_variant_builder_add (&status, "{sv}", "directory", g_variant_new_string (variant == 5 ? "/run/other" : PECM30_MEDIA_GATE_DIRECTORY));
        g_variant_builder_add (&status, "{sv}", "card-id", g_variant_new_string (variant == 6 ? "other" : PECM30_MEDIA_GATE_CARD_ID));
        g_variant_builder_add (&status, "{sv}", "monitor-bound", g_variant_new_boolean (variant != 7));
        g_variant_builder_add (&status, "{sv}", "watch-ready", g_variant_new_boolean (variant != 8));
        g_variant_builder_add (&status, "{sv}", "allowed", g_variant_new_boolean (variant != 9));
        g_variant_builder_add (&status, "{sv}", "generation", g_variant_new_uint64 (variant == 10 ? 0 : variant == 11 ? 2 : 1));
        g_variant_builder_init (&cards, G_VARIANT_TYPE ("au"));
        g_variant_builder_add (&cards, "u", variant == 12 ? 6U : 5U);
        if (variant == 13)
            g_variant_builder_add (&cards, "u", 6U);
        g_variant_builder_add (&status, "{sv}", "cards", g_variant_builder_end (&cards));
        properties = g_variant_ref_sink (g_variant_builder_end (&status));
        g_assert_cmpint (gate_status_valid (fixture.reservation, properties), ==, variant == 0);
    }
    end ();
}

static void
test_generation_exhaustion_revokes_existing_native_binding (void)
{
    guint64 next = 1;

    begin ();
    prove ();
    fixture.gate->generation = G_MAXUINT64;
    g_signal_emit_by_name (fixture.gate, "bind-monitor", PECM30_MEDIA_GATE_POLICY, &next);
    g_assert_cmpuint (next, ==, 0);
    g_assert_false (fixture.gate->monitor_bound);
    assert_fault_retains_reservation ();
    end ();
}

static void
component_done (GObject *object, GAsyncResult *result, gpointer data)
{
    Reply *reply = data;

    reply->success = wp_core_load_component_finish (WP_CORE (object), result, &reply->error);
    reply->done = TRUE;
}

static void
load_component (WpCore *core, const gchar *component, const gchar *type, WpSpaJson *arguments)
{
    Reply reply = {0};

    wp_core_load_component (core, component, type, arguments, NULL, NULL, component_done, &reply);
    wait_reply (&reply);
    g_assert_no_error (reply.error);
    g_assert_true (reply.success);
}

static void
test_real_wireplumber_lua_action_marshalling (void)
{
    begin ();
    wp_core_register_object (fixture.core, g_object_ref (fixture.gate));
    load_component (fixture.core, "libwireplumber-module-lua-scripting", "module", NULL);
    load_component (fixture.core, g_getenv ("PECM30_WP_ACTION_TEST"), "script/lua", NULL);
    fixture.generation = fixture.gate->generation;
    prove ();
    end ();
}

static void
test_real_reserve_device_dbus_connection_is_used_by_plugin_enable (void)
{
    g_autoptr(WpCore) core = wp_core_new (NULL, NULL, NULL);
    g_autoptr(Pecm30MediaGate) gate = NULL;
    g_autoptr(WpSpaJson) arguments = wp_spa_json_new_from_string (
        "{ \"plugin.name\": \"dbus-connection\", \"bus.system\": false }");
    gint64 deadline;

    memset (&fixture, 0, sizeof (fixture));
    load_component (core, "libwireplumber-module-dbus-connection", "module", arguments);
    load_component (core, "libwireplumber-module-reserve-device", "module", NULL);
    gate = PECM30_MEDIA_GATE (wireplumber__module_init (core, NULL, NULL));
    wp_object_activate (WP_OBJECT (gate), WP_PLUGIN_FEATURE_ENABLED, NULL, activation_done, NULL);
    deadline = g_get_monotonic_time () + 2000000;
    while ((!fixture.activated || !gate->name_held) && g_get_monotonic_time () < deadline) {
        iterate ();
        g_usleep (1000);
    }
    g_assert_true (fixture.activated && gate->name_held);
    g_assert_nonnull (gate->dbus);
    g_assert_nonnull (gate->bus);
    g_assert_true (g_dbus_is_unique_name (g_dbus_connection_get_unique_name (gate->bus)));
    wp_object_deactivate (WP_OBJECT (gate), WP_PLUGIN_FEATURE_ENABLED);
    g_assert_null (gate->dbus);
    g_assert_null (gate->bus);
    drain ();
}

int
main (int count, char **arguments)
{
    int result;

    wp_init (WP_INIT_ALL);
    g_test_init (&count, &arguments, NULL);
    private_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (private_bus);
    g_test_add_func ("/speech-media-attestation/real-plugin-repeat", test_real_plugin_private_bus_and_repeat_blocked_health_checks);
    g_test_add_func ("/speech-media-attestation/missing-wrong-identity", test_missing_gate_or_wrong_identity_never_passes);
    g_test_add_func ("/speech-media-attestation/unauthenticated-adapter", test_unauthenticated_adapter_is_not_upgraded_by_a_good_gate);
    g_test_add_func ("/speech-media-attestation/blocked-start", test_blocked_start_is_rejected_but_not_mistaken_for_lost_binding);
    g_test_add_func ("/speech-media-attestation/live-owner-binding-changes", test_actual_owner_and_binding_changes_revoke_proof);
    g_test_add_func ("/speech-media-attestation/spoofed-signal", test_spoofed_binding_signal_is_ignored);
    g_test_add_func ("/speech-media-attestation/drift-recheck", test_drift_without_signal_is_found_on_recheck);
    g_test_add_func ("/speech-media-attestation/pending-failures-late-reply", test_pending_cancel_timeout_scope_change_and_late_reply);
    g_test_add_func ("/speech-media-attestation/concurrent-check", test_concurrent_check_does_not_mutate_pending_require_clear);
    g_test_add_func ("/speech-media-attestation/stale-native-generation", test_stale_native_generation_cannot_unbind_new_monitor);
    g_test_add_func ("/speech-media-attestation/recheck-service", test_service_is_rechecked_after_native_status);
    g_test_add_func ("/speech-media-attestation/typed-status-matrix", test_typed_status_matrix_rejects_missing_wrong_and_foreign_values);
    g_test_add_func ("/speech-media-attestation/generation-exhaustion", test_generation_exhaustion_revokes_existing_native_binding);
    g_test_add_func ("/speech-media-attestation/real-lua-actions", test_real_wireplumber_lua_action_marshalling);
    g_test_add_func ("/speech-media-attestation/real-rd-dbus-plugin", test_real_reserve_device_dbus_connection_is_used_by_plugin_enable);
    result = g_test_run ();
    g_test_dbus_down (private_bus);
    g_clear_object (&private_bus);
    return result;
}
