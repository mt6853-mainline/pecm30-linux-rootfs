#define main speech_session_fixture_main
#include "pecm30-speech-session-runtime.c"
#undef main

#include "pecm30-speech-reservation.h"
#include "pecm30-speech-bus.h"

#include <dirent.h>
#include <sys/socket.h>

typedef struct {
    gboolean done;
    gboolean success;
    GError *error;
    GMainContext *expected;
} ReservationOperation;

typedef struct {
    Fixture identity;
    GObject *owner;
    Pecm30SpeechReservation *reservation;
    GDBusConnection *peer;
    GDBusConnection *observer;
    GDBusNodeInfo *interface;
    guint registration;
    gboolean valid, keep_name;
    guint requests, faults, validations, ticks;
    guint dispose_on_validation;
} ReservationFixture;

static const gchar *helper_path;
static const gchar *scenario;
static const gchar *reservation_name = "org.freedesktop.ReserveDevice1.Audio5";
static const gchar *reservation_path = "/org/freedesktop/ReserveDevice1/Audio5";

static gboolean
provider_valid (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    ReservationFixture *fixture = g_object_get_data (owner, "fixture");

    g_assert_cmpstr (scope->binding, ==, "session-reservation-provider");
    g_assert_cmpuint (scope->epoch, ==, 9);
    g_assert_cmpuint (scope->generation, ==, 12);
    fixture->validations++;
    if (fixture->dispose_on_validation == fixture->validations)
        g_object_run_dispose (G_OBJECT (fixture->reservation));
    return fixture->valid;
}

static void
reserve_faulted (Pecm30SpeechReservation *reservation, GError *error, gpointer user_data)
{
    ReservationFixture *fixture = user_data;

    if (fixture->identity.context)
        g_assert_true (g_main_context_is_owner (fixture->identity.context));
    fixture->faults++;
}

static void
reserve_completed (GObject *source, GAsyncResult *result, gpointer user_data)
{
    ReservationOperation *operation = user_data;

    g_assert_false (operation->done);
    if (operation->expected)
        g_assert_true (g_main_context_is_owner (operation->expected));
    operation->success = pecm30_speech_reservation_finish (PECM30_SPEECH_RESERVATION (source), result, &operation->error);
    operation->done = TRUE;
}

static void
reserve_wait (ReservationFixture *fixture, ReservationOperation *operation)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (!operation->done && g_get_monotonic_time () < deadline) {
        iterate (fixture->identity.context);
        g_usleep (1000);
    }
    g_assert_true (operation->done);
}

static guint32
name_method (GDBusConnection *bus, const gchar *method)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) result = g_dbus_connection_call_sync (bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
        "org.freedesktop.DBus", method, !strcmp (method, "RequestName") ? g_variant_new ("(su)", reservation_name, 0U) :
        g_variant_new ("(s)", reservation_name), G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    guint32 code;

    g_assert_no_error (error);
    g_variant_get (result, "(u)", &code);
    return code;
}

static gchar *
name_owner (ReservationFixture *fixture)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) result = g_dbus_connection_call_sync (fixture->observer, "org.freedesktop.DBus", "/org/freedesktop/DBus",
        "org.freedesktop.DBus", "GetNameOwner", g_variant_new ("(s)", reservation_name), G_VARIANT_TYPE ("(s)"),
        G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    gchar *owner = NULL;

    if (error) {
        g_assert_error (error, G_DBUS_ERROR, G_DBUS_ERROR_NAME_HAS_NO_OWNER);
        return NULL;
    }
    g_variant_get (result, "(s)", &owner);
    return owner;
}

static void
peer_release (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
               const gchar *method, GVariant *arguments, GDBusMethodInvocation *invocation, gpointer user_data)
{
    ReservationFixture *fixture = user_data;

    fixture->requests++;
    if (!fixture->keep_name)
        g_assert_cmpuint (name_method (bus, "ReleaseName"), ==, 1);
    g_dbus_method_invocation_return_value (invocation, g_variant_new ("(b)", TRUE));
}

static GVariant *
peer_value (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
             const gchar *property, GError **error, gpointer user_data)
{
    if (!strcmp (property, "Priority"))
        return g_variant_new_int32 (-20);
    return g_variant_new_string ("isolated user WirePlumber fixture");
}

static const GDBusInterfaceVTable peer_methods = { .method_call = peer_release, .get_property = peer_value };

static void
reserve_init (ReservationFixture *fixture, gboolean occupied, gboolean resolved, guint timeout, GMainContext *context,
               const gchar *helper, gboolean peers)
{
    g_autoptr(GError) error = NULL;
    Pecm30SpeechScope scope = { "session-reservation-provider", 9, 12, timeout };

    *fixture = (ReservationFixture) { .valid = TRUE };
    fixture_init (&fixture->identity, 1500);
    fixture->identity.context = context;
    fixture->identity.listed_uid = fixture->identity.property_uid = 1000;
    fixture->owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_object_set_data (fixture->owner, "fixture", fixture);
    fixture->reservation = pecm30_speech_reservation_new_for_session (fixture->owner, &scope, fixture->identity.session,
        helper, 5, provider_valid, &error);
    g_assert_no_error (error);
    g_assert_cmpuint (fixture->identity.listed + fixture->identity.property_queries + fixture->validations, ==, 0);
    g_signal_connect (fixture->reservation, "fault", G_CALLBACK (reserve_faulted), fixture);
    if (resolved)
        resolve (&fixture->identity);
    if (peers) {
        int runtime = open ("/run/user/1000", O_PATH | O_DIRECTORY | O_CLOEXEC);

        g_assert_cmpint (runtime, >=, 0);
        fixture->observer = pecm30_speech_bus_connect_sync (runtime, 1000, helper_path, 1500, NULL, &error);
        fixture->peer = pecm30_speech_bus_connect_sync (runtime, 1000, helper_path, 1500, NULL, &error);
        close (runtime);
        g_assert_no_error (error);
        g_assert_nonnull (fixture->observer);
        fixture->interface = g_dbus_node_info_new_for_xml (
            "<node><interface name='org.freedesktop.ReserveDevice1'>"
            "<method name='RequestRelease'><arg type='i' direction='in'/><arg type='b' direction='out'/></method>"
            "<property name='Priority' type='i' access='read'/><property name='ApplicationName' type='s' access='read'/>"
            "<property name='ApplicationDeviceName' type='s' access='read'/></interface></node>", &error);
        g_assert_no_error (error);
        fixture->registration = g_dbus_connection_register_object (fixture->peer, reservation_path,
            fixture->interface->interfaces[0], &peer_methods, fixture, NULL, &error);
        g_assert_no_error (error);
        if (occupied)
            g_assert_cmpuint (name_method (fixture->peer, "RequestName"), ==, 1);
    }
}

static void
reserve_end (ReservationFixture *fixture)
{
    gpointer weak = fixture->reservation;
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    g_object_add_weak_pointer (G_OBJECT (fixture->reservation), &weak);
    g_clear_object (&fixture->reservation);
    while (weak && g_get_monotonic_time () < deadline) {
        iterate (fixture->identity.context);
        g_usleep (1000);
    }
    g_assert_null (weak);
    if (fixture->peer) {
        g_dbus_connection_unregister_object (fixture->peer, fixture->registration);
        g_dbus_connection_close_sync (fixture->peer, NULL, NULL);
        g_dbus_connection_close_sync (fixture->observer, NULL, NULL);
        g_clear_object (&fixture->peer);
        g_clear_object (&fixture->observer);
        g_clear_pointer (&fixture->interface, g_dbus_node_info_unref);
    }
    g_clear_object (&fixture->owner);
    fixture_end (&fixture->identity);
}

static gboolean
reserve_flag (ReservationFixture *fixture, const gchar *key)
{
    g_autoptr(GVariant) snapshot = pecm30_speech_reservation_snapshot (fixture->reservation);
    gboolean value;

    g_assert_true (g_variant_lookup (snapshot, key, "b", &value));
    return value;
}

static void
reserve_release (ReservationFixture *fixture)
{
    ReservationOperation operation = { .expected = fixture->identity.context };

    pecm30_speech_reservation_release (fixture->reservation, NULL, reserve_completed, &operation);
    reserve_wait (fixture, &operation);
    g_assert_no_error (operation.error);
    g_assert_true (operation.success);
    g_assert_false (reserve_flag (fixture, "owned-observation"));
    g_assert_false (reserve_flag (fixture, "modem-channel-released"));
}

static void
reserve_acquire (ReservationFixture *fixture)
{
    ReservationOperation operation = { .expected = fixture->identity.context };

    pecm30_speech_reservation_acquire (fixture->reservation, NULL, reserve_completed, &operation);
    reserve_wait (fixture, &operation);
    g_assert_no_error (operation.error);
    g_assert_true (operation.success);
    g_assert_true (reserve_flag (fixture, "authenticated-user-bus"));
    g_assert_true (reserve_flag (fixture, "owned-observation"));
    g_assert_false (reserve_flag (fixture, "route-enabled"));
    g_assert_cmpuint (geteuid (), ==, 0);
}

static void
test_passive_and_unresolved (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };

    reserve_init (&fixture, FALSE, FALSE, 1500, NULL, helper_path, TRUE);
    g_assert_true (reserve_flag (&fixture, "trusted-session-bound"));
    g_assert_false (reserve_flag (&fixture, "authenticated-user-bus"));
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_assert_null (name_owner (&fixture));
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static void
test_free_acquire_check_release (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    g_autoptr(GVariant) snapshot = NULL;
    guint32 uid;

    reserve_init (&fixture, FALSE, TRUE, 1500, NULL, helper_path, TRUE);
    reserve_acquire (&fixture);
    snapshot = pecm30_speech_reservation_snapshot (fixture.reservation);
    g_assert_true (g_variant_lookup (snapshot, "uid", "u", &uid));
    g_assert_cmpuint (uid, ==, 1000);
    pecm30_speech_reservation_check (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_no_error (operation.error);
    g_assert_true (operation.success);
    reserve_release (&fixture);
    reserve_end (&fixture);
}

static void
test_graceful_handoff (void)
{
    ReservationFixture fixture;

    reserve_init (&fixture, TRUE, TRUE, 1500, NULL, helper_path, TRUE);
    reserve_acquire (&fixture);
    g_assert_cmpuint (fixture.requests, ==, 1);
    reserve_release (&fixture);
    reserve_end (&fixture);
}

static void
test_true_without_release_is_not_owned (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    g_autofree gchar *owner = NULL;

    reserve_init (&fixture, TRUE, TRUE, 400, NULL, helper_path, TRUE);
    fixture.keep_name = TRUE;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_false (reserve_flag (&fixture, "owned-observation"));
    g_assert_cmpuint (fixture.requests, ==, 1);
    owner = name_owner (&fixture);
    g_assert_cmpstr (owner, ==, g_dbus_connection_get_unique_name (fixture.peer));
    name_method (fixture.peer, "ReleaseName");
    drain (NULL);
    g_assert_null (name_owner (&fixture));
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static gboolean
tick (gpointer data)
{
    ReservationFixture *fixture = data;

    fixture->ticks++;
    return G_SOURCE_CONTINUE;
}

static gboolean
cancel_operation (gpointer data)
{
    g_cancellable_cancel (data);
    return G_SOURCE_REMOVE;
}

static void
slow_helper (void)
{
    g_autofree gchar *contents = g_strdup_printf ("#!/bin/sh\nsleep 0.2\nexec %s \"$@\"\n", helper_path);
    g_autoptr(GError) error = NULL;

    g_assert_true (g_file_set_contents ("/run/slow-bus-helper", contents, -1, &error));
    g_assert_cmpint (chmod ("/run/slow-bus-helper", 0700), ==, 0);
}

static void
test_cancel_worker_and_keep_main_context_responsive (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 }, pre_cancelled = { 0 };
    g_autoptr(GCancellable) cancellation = g_cancellable_new ();
    GSource *heartbeat, *cancel_source;

    slow_helper ();
    reserve_init (&fixture, TRUE, TRUE, 1500, NULL, "/run/slow-bus-helper", TRUE);
    g_cancellable_cancel (cancellation);
    pecm30_speech_reservation_acquire (fixture.reservation, cancellation, reserve_completed, &pre_cancelled);
    reserve_wait (&fixture, &pre_cancelled);
    g_assert_error (pre_cancelled.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&pre_cancelled.error);
    g_assert_cmpuint (fixture.validations, ==, 0);
    g_cancellable_reset (cancellation);
    heartbeat = g_timeout_source_new (5);
    cancel_source = g_timeout_source_new (40);
    g_source_set_callback (heartbeat, tick, &fixture, NULL);
    g_source_set_callback (cancel_source, cancel_operation, cancellation, NULL);
    g_source_attach (heartbeat, NULL);
    g_source_attach (cancel_source, NULL);
    pecm30_speech_reservation_acquire (fixture.reservation, cancellation, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (fixture.ticks, >, 1);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_source_destroy (heartbeat);
    g_source_destroy (cancel_source);
    g_source_unref (heartbeat);
    g_source_unref (cancel_source);
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static gboolean
lose_session (gpointer data)
{
    ReservationFixture *fixture = data;
    GVariantBuilder changed, invalidated;

    fixture->identity.active = FALSE;
    g_variant_builder_init (&changed, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add (&changed, "{sv}", "Active", g_variant_new_boolean (FALSE));
    g_variant_builder_init (&invalidated, G_VARIANT_TYPE_STRING_ARRAY);
    g_dbus_connection_emit_signal (fixture->identity.authority, NULL, first_path, "org.freedesktop.DBus.Properties",
        "PropertiesChanged", g_variant_new ("(sa{sv}as)", "org.freedesktop.login1.Session", &changed, &invalidated), NULL);
    g_dbus_connection_flush_sync (fixture->identity.authority, NULL, NULL);
    return G_SOURCE_REMOVE;
}

static void
test_lost_session_before_handoff_does_not_request_release (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    GSource *source;

    slow_helper ();
    reserve_init (&fixture, TRUE, TRUE, 1500, NULL, "/run/slow-bus-helper", TRUE);
    source = g_timeout_source_new (40);
    g_source_set_callback (source, lose_session, &fixture, NULL);
    g_source_attach (source, NULL);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_false (operation.success);
    g_assert_nonnull (operation.error);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_source_destroy (source);
    g_source_unref (source);
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static void
test_delivered_session_loss_retains_name_until_cleanup (void)
{
    ReservationFixture fixture;
    g_autofree gchar *before = NULL, *after = NULL;
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    reserve_init (&fixture, FALSE, TRUE, 1500, NULL, helper_path, TRUE);
    reserve_acquire (&fixture);
    before = name_owner (&fixture);
    lose_session (&fixture);
    while (!fixture.faults && g_get_monotonic_time () < deadline) {
        iterate (NULL);
        g_usleep (1000);
    }
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_assert_true (reserve_flag (&fixture, "owned-observation"));
    after = name_owner (&fixture);
    g_assert_cmpstr (after, ==, before);
    reserve_release (&fixture);
    g_assert_true (reserve_flag (&fixture, "fault-history"));
    reserve_end (&fixture);
}

static void
test_check_uses_fresh_logind_properties (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };

    reserve_init (&fixture, FALSE, TRUE, 1500, NULL, helper_path, TRUE);
    reserve_acquire (&fixture);
    fixture.identity.started++;
    pecm30_speech_reservation_check (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_false (operation.success);
    g_assert_true (reserve_flag (&fixture, "owned-observation"));
    g_assert_true (reserve_flag (&fixture, "fault-history"));
    reserve_release (&fixture);
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static void
test_original_context_and_reject_other_owner (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    g_autoptr(GMainContext) context = g_main_context_new (), foreign = g_main_context_new ();
    g_autoptr(GError) error = NULL;
    Pecm30SpeechScope scope = { "session-reservation-provider", 9, 12, 1500 };

    g_main_context_push_thread_default (context);
    reserve_init (&fixture, TRUE, TRUE, 1500, context, helper_path, TRUE);
    g_main_context_pop_thread_default (context);
    g_main_context_push_thread_default (foreign);
    g_assert_null (pecm30_speech_reservation_new_for_session (fixture.owner, &scope, fixture.identity.session,
        helper_path, 5, provider_valid, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    operation.expected = context;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    g_main_context_pop_thread_default (foreign);
    reserve_wait (&fixture, &operation);
    g_assert_no_error (operation.error);
    g_assert_true (operation.success);
    reserve_release (&fixture);
    reserve_end (&fixture);
}

static gboolean
invalidate_provider (gpointer data)
{
    ((ReservationFixture *) data)->valid = FALSE;
    return G_SOURCE_REMOVE;
}

static void
test_provider_lost_during_worker_never_requests_release (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    GSource *source;

    slow_helper ();
    reserve_init (&fixture, TRUE, TRUE, 1500, NULL, "/run/slow-bus-helper", TRUE);
    source = g_timeout_source_new (40);
    g_source_set_callback (source, invalidate_provider, &fixture, NULL);
    g_source_attach (source, NULL);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_assert_false (reserve_flag (&fixture, "owned-observation"));
    g_source_destroy (source);
    g_source_unref (source);
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static void
test_timeout_in_real_transport_phase (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };
    GSource *source = g_timeout_source_new (5);
    gint64 started = g_get_monotonic_time ();

    reserve_init (&fixture, FALSE, TRUE, 400, NULL, helper_path, FALSE);
    g_source_set_callback (source, tick, &fixture, NULL);
    g_source_attach (source, NULL);
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_cmpint (g_get_monotonic_time () - started, <, G_TIME_SPAN_SECOND * 2);
    g_assert_cmpuint (fixture.ticks, >, 2);
    g_assert_false (reserve_flag (&fixture, "owned-observation"));
    g_source_destroy (source);
    g_source_unref (source);
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

static GHashTable *
user_socket_descriptors (void)
{
    GHashTable *descriptors = g_hash_table_new (g_direct_hash, g_direct_equal);
    DIR *directory = opendir ("/proc/self/fd");
    struct dirent *entry;

    g_assert_nonnull (directory);
    while ((entry = readdir (directory))) {
        gchar *end = NULL;
        guint64 parsed = g_ascii_strtoull (entry->d_name, &end, 10);
        struct ucred peer;
        socklen_t size = sizeof (peer);
        int type;
        socklen_t type_size = sizeof (type);

        if (!end || *end || parsed > G_MAXINT)
            continue;
        if (!getsockopt ((int) parsed, SOL_SOCKET, SO_TYPE, &type, &type_size) && type == SOCK_STREAM &&
            !getsockopt ((int) parsed, SOL_SOCKET, SO_PEERCRED, &peer, &size) && peer.uid == 1000)
            g_hash_table_add (descriptors, GINT_TO_POINTER ((int) parsed));
    }
    closedir (directory);
    return descriptors;
}

static void
test_real_bus_loss_in_original_context (void)
{
    ReservationFixture fixture;
    g_autoptr(GMainContext) context = g_main_context_new ();
    g_autoptr(GHashTable) before = NULL, after = NULL;
    GHashTableIter iterator;
    gpointer key;
    int descriptor = -1;
    guint candidates = 0;
    gint64 deadline;

    g_main_context_push_thread_default (context);
    reserve_init (&fixture, FALSE, TRUE, 1500, context, helper_path, TRUE);
    g_main_context_pop_thread_default (context);
    before = user_socket_descriptors ();
    reserve_acquire (&fixture);
    after = user_socket_descriptors ();
    g_hash_table_iter_init (&iterator, after);
    while (g_hash_table_iter_next (&iterator, &key, NULL)) {
        if (!g_hash_table_contains (before, key)) {
            candidates++;
            descriptor = GPOINTER_TO_INT (key);
        }
    }
    g_assert_cmpuint (candidates, ==, 1);
    g_assert_cmpint (shutdown (descriptor, SHUT_RDWR), ==, 0);
    deadline = g_get_monotonic_time () + G_TIME_SPAN_SECOND;
    while (!fixture.faults && g_get_monotonic_time () < deadline) {
        iterate (context);
        g_usleep (1000);
    }
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_assert_false (reserve_flag (&fixture, "owned-observation"));
    g_assert_true (reserve_flag (&fixture, "fault-history"));
    g_assert_false (reserve_flag (&fixture, "modem-channel-released"));
    reserve_end (&fixture);
}

static void
test_reentrant_validation_dispose_cannot_continue_pipeline (void)
{
    ReservationFixture fixture;
    ReservationOperation operation = { 0 };

    reserve_init (&fixture, TRUE, TRUE, 1500, NULL, helper_path, TRUE);
    fixture.dispose_on_validation = 2;
    pecm30_speech_reservation_acquire (fixture.reservation, NULL, reserve_completed, &operation);
    reserve_wait (&fixture, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.requests, ==, 0);
    g_assert_false (reserve_flag (&fixture, "owned-observation"));
    g_clear_error (&operation.error);
    reserve_end (&fixture);
}

int
main (int argc, char **argv)
{
    int result;

    g_assert_cmpint (argc, >=, 2);
    helper_path = argv[1];
    scenario = argc > 2 ? argv[2] : "normal";
    argc = 1;
    g_test_init (&argc, &argv, NULL);
    test_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (test_bus);
    if (!strcmp (scenario, "normal")) {
        g_test_add_func ("/session-reservation/passive-unresolved", test_passive_and_unresolved);
        g_test_add_func ("/session-reservation/free-check-release", test_free_acquire_check_release);
        g_test_add_func ("/session-reservation/graceful-handoff", test_graceful_handoff);
        g_test_add_func ("/session-reservation/true-is-not-owned", test_true_without_release_is_not_owned);
        g_test_add_func ("/session-reservation/worker-cancel-responsive", test_cancel_worker_and_keep_main_context_responsive);
        g_test_add_func ("/session-reservation/session-lost-before-grant", test_lost_session_before_handoff_does_not_request_release);
        g_test_add_func ("/session-reservation/session-lost-after-grant", test_delivered_session_loss_retains_name_until_cleanup);
        g_test_add_func ("/session-reservation/check-fresh-properties", test_check_uses_fresh_logind_properties);
        g_test_add_func ("/session-reservation/original-context", test_original_context_and_reject_other_owner);
        g_test_add_func ("/session-reservation/provider-lost-during-worker", test_provider_lost_during_worker_never_requests_release);
        g_test_add_func ("/session-reservation/bus-lost-original-context", test_real_bus_loss_in_original_context);
        g_test_add_func ("/session-reservation/reentrant-dispose", test_reentrant_validation_dispose_cannot_continue_pipeline);
    } else
        g_test_add_func ("/session-reservation/transport-timeout", test_timeout_in_real_transport_phase);
    result = g_test_run ();
    g_test_dbus_down (test_bus);
    g_object_unref (test_bus);
    return result;
}
