#include "pecm30-speech-reservation.c"

typedef struct {
    gboolean done;
    gboolean success;
    GError *error;
    GMainContext *expected_context;
} Operation;

typedef struct {
    gboolean done;
    GVariant *reply;
    GError *error;
} BusReply;

typedef struct {
    GDBusConnection *peer;
    GDBusConnection *observer;
    GDBusNodeInfo *interface;
    guint registration;
    GObject *owner;
    Pecm30SpeechReservation *reservation;
    gboolean valid;
    gboolean accept;
    gboolean keep_name;
    gboolean hold_reply;
    gboolean malformed;
    gint priority;
    guint requests;
    guint faults;
    guint validations;
    guint invalidate_at;
    GDBusMethodInvocation *pending;
    GMainContext *context;
} Fixture;

static GTestDBus *test_bus;
static const gchar *test_name = "org.freedesktop.ReserveDevice1.Audio5";
static const gchar *test_path = "/org/freedesktop/ReserveDevice1/Audio5";

static void
iterate (GMainContext *context)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
    if (context)
        while (g_main_context_iteration (context, FALSE)) {}
}

static void
wait_done (gboolean *done, GMainContext *context)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (!*done && g_get_monotonic_time () < deadline) {
        iterate (context);
        g_usleep (1000);
    }
    g_assert_true (*done);
}

static void
drain (GMainContext *context)
{
    gint64 deadline = g_get_monotonic_time () + 50 * G_TIME_SPAN_MILLISECOND;

    while (g_get_monotonic_time () < deadline) {
        iterate (context);
        g_usleep (1000);
    }
}

static GDBusConnection *
connection (void)
{
    GError *error = NULL;
    GDBusConnection *bus = g_dbus_connection_new_for_address_sync (g_test_dbus_get_bus_address (test_bus),
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION,
        NULL, NULL, &error);

    g_assert_no_error (error);
    g_dbus_connection_set_exit_on_close (bus, FALSE);
    return bus;
}

static guint32
bus_name_call (GDBusConnection *bus, const gchar *method, guint32 flags)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_sync (bus, BUS_NAME, BUS_PATH, BUS_NAME, method,
        !g_strcmp0 (method, "RequestName") ? g_variant_new ("(su)", test_name, flags) : g_variant_new ("(s)", test_name),
        G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    guint32 code = 0;

    g_assert_no_error (error);
    g_variant_get (reply, "(u)", &code);
    return code;
}

static gchar *
bus_owner (Fixture *fixture)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_sync (fixture->observer, BUS_NAME, BUS_PATH, BUS_NAME,
        "GetNameOwner", g_variant_new ("(s)", test_name), G_VARIANT_TYPE ("(s)"),
        G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    gchar *owner = NULL;

    if (error) {
        g_assert_error (error, G_DBUS_ERROR, G_DBUS_ERROR_NAME_HAS_NO_OWNER);
        return NULL;
    }
    g_variant_get (reply, "(s)", &owner);
    return owner;
}

static void
peer_method (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
              const gchar *method, GVariant *arguments, GDBusMethodInvocation *invocation, gpointer user_data)
{
    Fixture *fixture = user_data;
    gint32 priority;

    g_assert_cmpstr (method, ==, "RequestRelease");
    g_variant_get (arguments, "(i)", &priority);
    g_assert_cmpint (priority, ==, G_MAXINT32);
    fixture->requests++;
    if (fixture->hold_reply) {
        fixture->pending = g_object_ref (invocation);
        return;
    }
    if (fixture->accept && !fixture->keep_name)
        g_assert_cmpuint (bus_name_call (bus, "ReleaseName", 0), ==, 1);
    g_dbus_method_invocation_return_value (invocation, g_variant_new ("(b)", fixture->accept));
}

static GVariant *
peer_property (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                const gchar *property, GError **error, gpointer user_data)
{
    Fixture *fixture = user_data;

    if (!g_strcmp0 (property, "Priority"))
        return fixture->malformed ? g_variant_new_string ("not-an-integer") : g_variant_new_int32 (fixture->priority);
    if (!g_strcmp0 (property, "ApplicationName"))
        return g_variant_new_string ("WirePlumber fixture");
    return g_variant_new_string ("alsa_card.platform-sound fixture");
}

static const GDBusInterfaceVTable peer_vtable = { .method_call = peer_method, .get_property = peer_property };

static gboolean
validate (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    Fixture *fixture = g_object_get_data (owner, "fixture");

    g_assert_cmpstr (scope->binding, ==, "test-physical-provider");
    g_assert_cmpuint (scope->epoch, ==, 9);
    g_assert_cmpuint (scope->generation, ==, 12);
    fixture->validations++;
    if (fixture->invalidate_at && fixture->validations >= fixture->invalidate_at)
        fixture->valid = FALSE;
    return fixture->valid;
}

static void
faulted (Pecm30SpeechReservation *reservation, GError *error, gpointer user_data)
{
    Fixture *fixture = user_data;

    g_assert_nonnull (error);
    fixture->faults++;
}

static void
completed (GObject *source, GAsyncResult *result, gpointer user_data)
{
    Operation *operation = user_data;

    g_assert_false (operation->done);
    if (operation->expected_context)
        g_assert_true (g_main_context_is_owner (operation->expected_context));
    operation->success = pecm30_speech_reservation_finish (PECM30_SPEECH_RESERVATION (source), result, &operation->error);
    operation->done = TRUE;
}

static void
fixture_init (Fixture *fixture, gboolean peer, gboolean malformed, guint timeout)
{
    g_autoptr(GError) error = NULL;
    Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, timeout };
    g_autofree gchar *xml = NULL;

    *fixture = (Fixture) { .valid = TRUE, .accept = TRUE, .priority = -20, .malformed = malformed };
    fixture->observer = connection ();
    fixture->peer = connection ();
    fixture->owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_object_set_data (fixture->owner, "fixture", fixture);
    fixture->reservation = pecm30_speech_reservation_new (fixture->owner, &scope,
        g_test_dbus_get_bus_address (test_bus), 5, validate, &error);
    g_assert_no_error (error);
    g_signal_connect (fixture->reservation, "fault", G_CALLBACK (faulted), fixture);
    xml = g_strdup_printf ("<node><interface name='org.freedesktop.ReserveDevice1'>"
        "<method name='RequestRelease'><arg type='i' direction='in'/><arg type='b' direction='out'/></method>"
        "<property name='Priority' type='%s' access='read'/><property name='ApplicationName' type='s' access='read'/>"
        "<property name='ApplicationDeviceName' type='s' access='read'/></interface></node>", malformed ? "s" : "i");
    fixture->interface = g_dbus_node_info_new_for_xml (xml, &error);
    g_assert_no_error (error);
    fixture->registration = g_dbus_connection_register_object (fixture->peer, test_path,
        fixture->interface->interfaces[0], &peer_vtable, fixture, NULL, &error);
    g_assert_no_error (error);
    if (peer)
        g_assert_cmpuint (bus_name_call (fixture->peer, "RequestName", 5), ==, 1);
}

static void
fixture_end (Fixture *fixture)
{
    g_clear_object (&fixture->reservation);
    if (fixture->pending) {
        g_dbus_method_invocation_return_value (fixture->pending, g_variant_new ("(b)", FALSE));
        g_clear_object (&fixture->pending);
    }
    drain (fixture->context);
    g_dbus_connection_unregister_object (fixture->peer, fixture->registration);
    g_dbus_connection_close_sync (fixture->peer, NULL, NULL);
    g_dbus_connection_close_sync (fixture->observer, NULL, NULL);
    g_clear_object (&fixture->peer);
    g_clear_object (&fixture->observer);
    g_clear_object (&fixture->owner);
    g_dbus_node_info_unref (fixture->interface);
    drain (fixture->context);
}

static gboolean
status_flag (Fixture *fixture, const gchar *key)
{
    g_autoptr(GVariant) snapshot = pecm30_speech_reservation_snapshot (fixture->reservation);
    gboolean value = FALSE;

    g_assert_true (g_variant_lookup (snapshot, key, "b", &value));
    return value;
}

static void
assert_held (Fixture *fixture)
{
    g_autofree gchar *owner = bus_owner (fixture);

    g_assert_nonnull (owner);
    g_assert_cmpstr (owner, ==, g_dbus_connection_get_unique_name (fixture->reservation->bus));
    g_assert_true (status_flag (fixture, "owned-observation"));
    g_assert_false (status_flag (fixture, "route-enabled"));
    g_assert_false (status_flag (fixture, "modem-channel-released"));
}

static void
release_reservation (Fixture *fixture)
{
    Operation released = { 0 };

    pecm30_speech_reservation_release (fixture->reservation, NULL, completed, &released);
    wait_done (&released.done, fixture->context);
    g_assert_true (released.success);
    g_assert_no_error (released.error);
    g_assert_false (status_flag (fixture, "owned-observation"));
}

static void
test_construct_and_invalid_scope (void)
{
    Fixture fixture;
    Operation acquired = { 0 };
    g_autoptr(GError) error = NULL;
    Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, 500 };

    fixture_init (&fixture, FALSE, FALSE, 500);
    g_assert_cmpuint (fixture.validations, ==, 0);
    g_assert_null (bus_owner (&fixture));
    g_assert_null (pecm30_speech_reservation_new (fixture.owner, &scope, "tcp:host=localhost,port=1234", 5, validate, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    fixture.valid = FALSE;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_error (acquired.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_assert_null (bus_owner (&fixture));
    g_clear_error (&acquired.error);
    fixture_end (&fixture);
}

static void
bus_reply_done (GObject *source, GAsyncResult *result, gpointer user_data)
{
    BusReply *response = user_data;

    response->reply = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), result, &response->error);
    response->done = TRUE;
}

static void
test_free_acquire_check_and_properties (void)
{
    Fixture fixture;
    Operation acquired = { 0 }, checked = { 0 };
    BusReply properties = { 0 }, denied = { 0 };
    g_autoptr(GVariant) values = NULL;
    gint32 priority = 0;
    gboolean accepted = TRUE;

    fixture_init (&fixture, FALSE, FALSE, 1000);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_true (acquired.success);
    g_assert_no_error (acquired.error);
    assert_held (&fixture);
    g_assert_cmpuint (fixture.requests, ==, 0);
    pecm30_speech_reservation_check (fixture.reservation, NULL, completed, &checked);
    wait_done (&checked.done, NULL);
    g_assert_true (checked.success);
    g_dbus_connection_call (fixture.observer, test_name, test_path, "org.freedesktop.DBus.Properties", "GetAll",
        g_variant_new ("(s)", RESERVE_INTERFACE), G_VARIANT_TYPE ("(a{sv})"), 0, 1000, NULL, bus_reply_done, &properties);
    wait_done (&properties.done, NULL);
    g_assert_no_error (properties.error);
    g_variant_get (properties.reply, "(@a{sv})", &values);
    g_assert_true (g_variant_lookup (values, "Priority", "i", &priority));
    g_assert_cmpint (priority, ==, G_MAXINT32);
    g_dbus_connection_call (fixture.observer, test_name, test_path, RESERVE_INTERFACE, "RequestRelease",
        g_variant_new ("(i)", G_MAXINT32), G_VARIANT_TYPE ("(b)"), 0, 1000, NULL, bus_reply_done, &denied);
    wait_done (&denied.done, NULL);
    g_assert_no_error (denied.error);
    g_variant_get (denied.reply, "(b)", &accepted);
    g_assert_false (accepted);
    g_assert_cmpuint (bus_name_call (fixture.peer, "RequestName", 6), ==, 3);
    assert_held (&fixture);
    release_reservation (&fixture);
    g_variant_unref (properties.reply);
    g_variant_unref (denied.reply);
    fixture_end (&fixture);
}

static void
test_graceful_wireplumber_handoff (void)
{
    Fixture fixture;
    Operation acquired = { 0 };

    fixture_init (&fixture, TRUE, FALSE, 1000);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_no_error (acquired.error);
    g_assert_true (acquired.success);
    g_assert_cmpuint (fixture.requests, ==, 1);
    assert_held (&fixture);
    release_reservation (&fixture);
    fixture_end (&fixture);
}

static void
test_acceptance_is_not_ownership (void)
{
    Fixture fixture;
    Operation acquired = { 0 };
    g_autofree gchar *owner = NULL;

    fixture_init (&fixture, TRUE, FALSE, 1000);
    fixture.keep_name = TRUE;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    while (!fixture.requests) {
        iterate (NULL);
        g_usleep (1000);
    }
    drain (NULL);
    g_assert_false (acquired.done);
    g_assert_false (status_flag (&fixture, "owned-observation"));
    owner = bus_owner (&fixture);
    g_assert_cmpstr (owner, ==, g_dbus_connection_get_unique_name (fixture.peer));
    g_assert_cmpuint (bus_name_call (fixture.peer, "ReleaseName", 0), ==, 1);
    wait_done (&acquired.done, NULL);
    g_assert_true (acquired.success);
    assert_held (&fixture);
    release_reservation (&fixture);
    fixture_end (&fixture);
}

static void
test_rejection_and_bad_properties (void)
{
    guint scenario;

    for (scenario = 0; scenario < 3; scenario++) {
        Fixture fixture;
        Operation acquired = { 0 };
        g_autofree gchar *owner = NULL;

        fixture_init (&fixture, TRUE, scenario == 2, 1000);
        fixture.accept = FALSE;
        if (scenario == 1)
            fixture.priority = G_MAXINT32;
        pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
        wait_done (&acquired.done, NULL);
        g_assert_false (acquired.success);
        g_assert_nonnull (acquired.error);
        g_assert_cmpuint (fixture.requests, ==, scenario == 0 ? 1 : 0);
        owner = bus_owner (&fixture);
        g_assert_cmpstr (owner, ==, g_dbus_connection_get_unique_name (fixture.peer));
        g_clear_error (&acquired.error);
        fixture_end (&fixture);
    }
}

static void
test_timeout_never_acquires_later (void)
{
    Fixture fixture;
    Operation acquired = { 0 }, again = { 0 };

    fixture_init (&fixture, TRUE, FALSE, 150);
    fixture.keep_name = TRUE;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_error (acquired.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_cmpuint (fixture.requests, ==, 1);
    g_assert_cmpuint (bus_name_call (fixture.peer, "ReleaseName", 0), ==, 1);
    drain (NULL);
    g_assert_null (bus_owner (&fixture));
    g_assert_false (status_flag (&fixture, "owned-observation"));
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &again);
    wait_done (&again.done, NULL);
    g_assert_error (again.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_clear_error (&acquired.error);
    g_clear_error (&again.error);
    fixture_end (&fixture);
}

static void
test_cancel_and_late_peer_reply (void)
{
    Fixture fixture;
    Operation acquired = { 0 };
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    guint validations;

    fixture_init (&fixture, TRUE, FALSE, 1000);
    fixture.hold_reply = TRUE;
    pecm30_speech_reservation_acquire (fixture.reservation, cancellable, completed, &acquired);
    while (!fixture.pending) {
        iterate (NULL);
        g_usleep (1000);
    }
    g_cancellable_cancel (cancellable);
    wait_done (&acquired.done, NULL);
    g_assert_error (acquired.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    validations = fixture.validations;
    g_dbus_method_invocation_return_value (fixture.pending, g_variant_new ("(b)", TRUE));
    g_clear_object (&fixture.pending);
    g_assert_cmpuint (bus_name_call (fixture.peer, "ReleaseName", 0), ==, 1);
    drain (NULL);
    g_assert_null (bus_owner (&fixture));
    g_assert_cmpuint (fixture.validations, ==, validations);
    g_clear_error (&acquired.error);
    fixture_end (&fixture);
}

static void
test_provider_lost_after_grant_before_delivery (void)
{
    Fixture fixture;
    Operation acquired = { 0 };

    fixture_init (&fixture, FALSE, FALSE, 1000);
    fixture.invalidate_at = 3;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_error (acquired.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    drain (NULL);
    g_assert_null (bus_owner (&fixture));
    g_assert_false (status_flag (&fixture, "owned-observation"));
    g_clear_error (&acquired.error);
    fixture_end (&fixture);
}

static void
test_already_cancelled_and_busy_operation (void)
{
    Fixture fixture;
    Operation cancelled = { 0 }, acquired = { 0 }, busy = { 0 };
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();

    fixture_init (&fixture, TRUE, FALSE, 1000);
    g_cancellable_cancel (cancellable);
    pecm30_speech_reservation_acquire (fixture.reservation, cancellable, completed, &cancelled);
    wait_done (&cancelled.done, NULL);
    g_assert_error (cancelled.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (fixture.validations, ==, 0);
    fixture.hold_reply = TRUE;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    pecm30_speech_reservation_check (fixture.reservation, NULL, completed, &busy);
    wait_done (&busy.done, NULL);
    g_assert_error (busy.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_false (acquired.done);
    while (!fixture.pending) {
        iterate (NULL);
        g_usleep (1000);
    }
    g_assert_cmpuint (bus_name_call (fixture.peer, "ReleaseName", 0), ==, 1);
    g_dbus_method_invocation_return_value (fixture.pending, g_variant_new ("(b)", TRUE));
    g_clear_object (&fixture.pending);
    wait_done (&acquired.done, NULL);
    g_assert_no_error (acquired.error);
    g_assert_true (acquired.success);
    release_reservation (&fixture);
    g_clear_error (&cancelled.error);
    g_clear_error (&busy.error);
    fixture_end (&fixture);
}

static void
test_provider_fault_retains_reservation_until_explicit_cleanup (void)
{
    Fixture fixture;
    Operation acquired = { 0 }, checked = { 0 };

    fixture_init (&fixture, FALSE, FALSE, 1000);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_true (acquired.success);
    fixture.valid = FALSE;
    pecm30_speech_reservation_check (fixture.reservation, NULL, completed, &checked);
    wait_done (&checked.done, NULL);
    g_assert_error (checked.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_true (status_flag (&fixture, "fault-history"));
    assert_held (&fixture);
    release_reservation (&fixture);
    g_assert_true (status_flag (&fixture, "fault-history"));
    g_assert_false (status_flag (&fixture, "modem-channel-released"));
    g_clear_error (&checked.error);
    fixture_end (&fixture);
}

static void
test_bus_loss_and_dispose (void)
{
    Fixture fixture;
    Operation acquired = { 0 }, checked = { 0 };

    fixture_init (&fixture, FALSE, FALSE, 1000);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    g_assert_true (acquired.success);
    g_dbus_connection_close_sync (fixture.reservation->bus, NULL, NULL);
    drain (NULL);
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_assert_false (status_flag (&fixture, "owned-observation"));
    pecm30_speech_reservation_check (fixture.reservation, NULL, completed, &checked);
    wait_done (&checked.done, NULL);
    g_assert_error (checked.error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&checked.error);
    fixture_end (&fixture);
}

static void
test_dispose_does_not_leak_name_owner_cycle (void)
{
    Fixture fixture;
    Operation acquired = { 0 };
    gpointer weak = NULL;

    fixture_init (&fixture, FALSE, FALSE, 1000);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    wait_done (&acquired.done, NULL);
    weak = fixture.reservation;
    g_object_add_weak_pointer (G_OBJECT (fixture.reservation), &weak);
    g_clear_object (&fixture.reservation);
    drain (NULL);
    g_assert_null (weak);
    g_assert_null (bus_owner (&fixture));
    fixture_end (&fixture);
}

static void
test_original_context_and_pending_dispose (void)
{
    Fixture fixture;
    Operation acquired = { 0 };
    g_autoptr(GMainContext) context = g_main_context_new ();
    g_autoptr(GMainContext) foreign = g_main_context_new ();
    g_autoptr(GError) error = NULL;
    Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, 1000 };

    fixture_init (&fixture, TRUE, FALSE, 1000);
    g_clear_object (&fixture.reservation);
    fixture.context = context;
    fixture.hold_reply = TRUE;
    g_main_context_push_thread_default (context);
    fixture.reservation = pecm30_speech_reservation_new (fixture.owner, &scope,
        g_test_dbus_get_bus_address (test_bus), 5, validate, &error);
    g_main_context_pop_thread_default (context);
    g_assert_no_error (error);
    acquired.expected_context = context;
    g_main_context_push_thread_default (foreign);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, completed, &acquired);
    g_main_context_pop_thread_default (foreign);
    while (!fixture.pending) {
        iterate (context);
        g_usleep (1000);
    }
    g_object_run_dispose (G_OBJECT (fixture.reservation));
    {
        g_autoptr(GVariant) snapshot = pecm30_speech_reservation_snapshot (fixture.reservation);
        const gchar *state = NULL;

        g_assert_true (g_variant_lookup (snapshot, "state", "&s", &state));
        g_assert_cmpstr (state, ==, "disposed");
    }
    wait_done (&acquired.done, context);
    g_assert_error (acquired.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&acquired.error);
    fixture_end (&fixture);
}

int
main (int argc, char **argv)
{
    int result;

    g_test_init (&argc, &argv, NULL);
    test_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (test_bus);
    g_test_add_func ("/speech-reservation/constructor-scope", test_construct_and_invalid_scope);
    g_test_add_func ("/speech-reservation/free-check-properties", test_free_acquire_check_and_properties);
    g_test_add_func ("/speech-reservation/graceful-handoff", test_graceful_wireplumber_handoff);
    g_test_add_func ("/speech-reservation/acceptance-not-ownership", test_acceptance_is_not_ownership);
    g_test_add_func ("/speech-reservation/rejection-properties", test_rejection_and_bad_properties);
    g_test_add_func ("/speech-reservation/timeout-no-late-acquisition", test_timeout_never_acquires_later);
    g_test_add_func ("/speech-reservation/cancel-late-reply", test_cancel_and_late_peer_reply);
    g_test_add_func ("/speech-reservation/provider-lost-before-delivery", test_provider_lost_after_grant_before_delivery);
    g_test_add_func ("/speech-reservation/pre-cancel-and-busy", test_already_cancelled_and_busy_operation);
    g_test_add_func ("/speech-reservation/provider-fault-holds-card", test_provider_fault_retains_reservation_until_explicit_cleanup);
    g_test_add_func ("/speech-reservation/bus-loss", test_bus_loss_and_dispose);
    g_test_add_func ("/speech-reservation/dispose-no-cycle", test_dispose_does_not_leak_name_owner_cycle);
    g_test_add_func ("/speech-reservation/original-context-dispose", test_original_context_and_pending_dispose);
    result = g_test_run ();
    g_test_dbus_down (test_bus);
    g_object_unref (test_bus);
    return result;
}
