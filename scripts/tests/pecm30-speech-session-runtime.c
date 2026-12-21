#include "pecm30-speech-session.c"

#include <stdio.h>

typedef struct {
    gboolean done;
    gboolean success;
    GError *error;
    GMainContext *expected;
} Operation;

typedef struct {
    GDBusConnection *authority;
    GDBusConnection *client;
    GDBusNodeInfo *interfaces;
    guint registrations[4];
    Pecm30SpeechSession *session;
    GDBusMethodInvocation *pending;
    GMainContext *context;
    gboolean active, remote, second, seat_wrong, hold, oversized;
    guint32 property_uid;
    guint32 listed_uid;
    const gchar *type;
    const gchar *class;
    guint64 started;
    guint listed, faults, property_queries;
} Fixture;

static GTestDBus *test_bus;
static const gchar *first_path = "/org/freedesktop/login1/session/_31";
static const gchar *second_path = "/org/freedesktop/login1/session/_32";

static void
iterate (GMainContext *context)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
    if (context)
        while (g_main_context_iteration (context, FALSE)) {}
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

static void
wait_operation (Operation *operation, GMainContext *context)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (!operation->done && g_get_monotonic_time () < deadline) {
        iterate (context);
        g_usleep (1000);
    }
    g_assert_true (operation->done);
}

static void
completed (GObject *source, GAsyncResult *result, gpointer user_data)
{
    Operation *operation = user_data;

    g_assert_false (operation->done);
    if (operation->expected)
        g_assert_true (g_main_context_is_owner (operation->expected));
    operation->success = pecm30_speech_session_finish (PECM30_SPEECH_SESSION (source), result, &operation->error);
    operation->done = TRUE;
}

static GDBusConnection *
connection (void)
{
    GError *error = NULL;
    GDBusConnection *bus = g_dbus_connection_new_for_address_sync (g_test_dbus_get_bus_address (test_bus),
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);

    g_assert_no_error (error);
    g_dbus_connection_set_exit_on_close (bus, FALSE);
    return bus;
}

static void
request_name (GDBusConnection *bus, guint32 flags)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) reply = g_dbus_connection_call_sync (bus, SESSION_BUS_NAME, SESSION_BUS_PATH, SESSION_BUS_NAME,
        "RequestName", g_variant_new ("(su)", SESSION_AUTHORITY, flags), G_VARIANT_TYPE ("(u)"), 0, 1000, NULL, &error);
    guint32 result;

    g_assert_no_error (error);
    g_variant_get (reply, "(u)", &result);
    g_assert_cmpuint (result, ==, 1);
}

static void
manager_method (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                 const gchar *method, GVariant *arguments, GDBusMethodInvocation *invocation, gpointer user_data)
{
    Fixture *fixture = user_data;
    GVariantBuilder sessions;

    g_assert_cmpstr (method, ==, "ListSessions");
    fixture->listed++;
    if (fixture->hold) {
        fixture->pending = g_object_ref (invocation);
        return;
    }
    g_variant_builder_init (&sessions, G_VARIANT_TYPE ("a(susso)"));
    g_variant_builder_add (&sessions, "(susso)", "ssh", 0U, "root", "", first_path);
    g_variant_builder_add (&sessions, "(susso)", "1", fixture->listed_uid, "fixture-user", "seat0", first_path);
    if (fixture->second)
        g_variant_builder_add (&sessions, "(susso)", "2", 0U, "root", "seat0", second_path);
    if (fixture->oversized)
        for (guint count = 0; count < SESSION_MAX_ENTRIES; count++)
            g_variant_builder_add (&sessions, "(susso)", "ignored", 0U, "root", "", first_path);
    g_dbus_method_invocation_return_value (invocation, g_variant_new ("(a(susso))", &sessions));
}

static GVariant *
property_value (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
                 const gchar *property, GError **error, gpointer user_data)
{
    Fixture *fixture = user_data;
    gboolean second = !g_strcmp0 (path, second_path);

    fixture->property_queries++;
    if (!g_strcmp0 (interface, "org.freedesktop.login1.Seat"))
        return g_variant_new ("(so)", fixture->seat_wrong ? "2" : "1", fixture->seat_wrong ? second_path : first_path);
    if (!g_strcmp0 (property, "Id"))
        return g_variant_new_string (second ? "2" : "1");
    if (!g_strcmp0 (property, "User"))
        return g_variant_new ("(uo)", fixture->property_uid, "/org/freedesktop/login1/user/_30");
    if (!g_strcmp0 (property, "Seat"))
        return g_variant_new ("(so)", "seat0", SESSION_SEAT);
    if (!g_strcmp0 (property, "Type"))
        return g_variant_new_string (fixture->type);
    if (!g_strcmp0 (property, "Class"))
        return g_variant_new_string (fixture->class);
    if (!g_strcmp0 (property, "State"))
        return g_variant_new_string (fixture->active ? "active" : "online");
    if (!g_strcmp0 (property, "Active"))
        return g_variant_new_boolean (fixture->active);
    if (!g_strcmp0 (property, "Remote"))
        return g_variant_new_boolean (fixture->remote);
    if (!g_strcmp0 (property, "Leader"))
        return g_variant_new_uint32 (100 + second);
    return g_variant_new_uint64 (fixture->started + second);
}

static const GDBusInterfaceVTable manager_vtable = { .method_call = manager_method };
static const GDBusInterfaceVTable properties_vtable = { .get_property = property_value };

static void
faulted (Pecm30SpeechSession *session, GError *error, gpointer user_data)
{
    Fixture *fixture = user_data;

    g_assert_nonnull (error);
    fixture->faults++;
}

static void
fixture_init (Fixture *fixture, guint timeout)
{
    g_autoptr(GError) error = NULL;

    g_assert_cmpuint (geteuid (), ==, 0);
    unlink ("/run/user/0/normal-cache");
    unlink ("/run/user/0");
    rmdir ("/run/user/0");
    rmdir ("/run/session-old");
    g_assert_cmpint (g_mkdir_with_parents ("/run/user/0", 0700), ==, 0);
    g_assert_cmpint (chmod ("/run/user", 0755), ==, 0);
    g_assert_cmpint (chmod ("/run/user/0", 0700), ==, 0);
    *fixture = (Fixture) { .active = TRUE, .type = "wayland", .class = "user", .started = 12345 };
    fixture->authority = connection ();
    fixture->client = connection ();
    fixture->interfaces = g_dbus_node_info_new_for_xml (
        "<node><interface name='org.freedesktop.login1.Manager'>"
        "<method name='ListSessions'><arg type='a(susso)' direction='out'/></method>"
        "<signal name='SessionRemoved'><arg type='s'/><arg type='o'/></signal></interface>"
        "<interface name='org.freedesktop.login1.Session'>"
        "<property name='Id' type='s' access='read'/><property name='User' type='(uo)' access='read'/>"
        "<property name='Seat' type='(so)' access='read'/><property name='Type' type='s' access='read'/>"
        "<property name='Class' type='s' access='read'/><property name='State' type='s' access='read'/>"
        "<property name='Active' type='b' access='read'/><property name='Remote' type='b' access='read'/>"
        "<property name='Leader' type='u' access='read'/><property name='TimestampMonotonic' type='t' access='read'/></interface>"
        "<interface name='org.freedesktop.login1.Seat'><property name='ActiveSession' type='(so)' access='read'/></interface></node>", &error);
    g_assert_no_error (error);
    fixture->registrations[0] = g_dbus_connection_register_object (fixture->authority, SESSION_MANAGER,
        fixture->interfaces->interfaces[0], &manager_vtable, fixture, NULL, &error);
    fixture->registrations[1] = g_dbus_connection_register_object (fixture->authority, first_path,
        fixture->interfaces->interfaces[1], &properties_vtable, fixture, NULL, &error);
    fixture->registrations[2] = g_dbus_connection_register_object (fixture->authority, second_path,
        fixture->interfaces->interfaces[1], &properties_vtable, fixture, NULL, &error);
    fixture->registrations[3] = g_dbus_connection_register_object (fixture->authority, SESSION_SEAT,
        fixture->interfaces->interfaces[2], &properties_vtable, fixture, NULL, &error);
    g_assert_no_error (error);
    request_name (fixture->authority, 5);
    fixture->session = pecm30_speech_session_new (fixture->client, timeout, &error);
    g_assert_no_error (error);
    g_signal_connect (fixture->session, "fault", G_CALLBACK (faulted), fixture);
}

static void
fixture_end (Fixture *fixture)
{
    g_clear_object (&fixture->session);
    if (fixture->pending) {
        g_dbus_method_invocation_return_dbus_error (fixture->pending, "org.freedesktop.DBus.Error.Failed", "fixture drained");
        g_clear_object (&fixture->pending);
    }
    drain (fixture->context);
    for (guint index = 0; index < G_N_ELEMENTS (fixture->registrations); index++)
        g_dbus_connection_unregister_object (fixture->authority, fixture->registrations[index]);
    if (!g_dbus_connection_is_closed (fixture->client))
        g_dbus_connection_close_sync (fixture->client, NULL, NULL);
    g_dbus_connection_close_sync (fixture->authority, NULL, NULL);
    g_clear_object (&fixture->client);
    g_clear_object (&fixture->authority);
    g_dbus_node_info_unref (fixture->interfaces);
    drain (fixture->context);
}

static gboolean
flag (Fixture *fixture, const gchar *key)
{
    g_autoptr(GVariant) snapshot = pecm30_speech_session_snapshot (fixture->session);
    gboolean value = FALSE;

    g_assert_true (g_variant_lookup (snapshot, key, "b", &value));
    return value;
}

static void
resolve (Fixture *fixture)
{
    Operation operation = { 0 };

    pecm30_speech_session_resolve (fixture->session, NULL, completed, &operation);
    wait_operation (&operation, fixture->context);
    g_assert_no_error (operation.error);
    g_assert_true (operation.success);
}

static void
test_constructor_resolve_and_real_opath (void)
{
    Fixture fixture;
    Operation checked = { 0 };
    g_autoptr(GError) error = NULL;
    int descriptor = -1;
    guint32 uid = G_MAXUINT32;
    struct stat metadata;

    fixture_init (&fixture, 1000);
    g_assert_cmpuint (fixture.listed + fixture.property_queries, ==, 0);
    g_assert_false (pecm30_speech_session_dup_runtime (fixture.session, &descriptor, &uid, &error));
    g_assert_cmpint (descriptor, ==, -1);
    g_clear_error (&error);
    resolve (&fixture);
    g_assert_true (flag (&fixture, "runtime-validated"));
    g_assert_false (flag (&fixture, "socket-validated"));
    g_assert_false (flag (&fixture, "transport-authenticated"));
    g_assert_false (flag (&fixture, "audio-ready"));
    g_assert_true (pecm30_speech_session_dup_runtime (fixture.session, &descriptor, &uid, &error));
    g_assert_cmpuint (uid, ==, 0);
    g_assert_true (fcntl (descriptor, F_GETFL) & O_PATH);
    g_assert_true (fcntl (descriptor, F_GETFD) & FD_CLOEXEC);
    g_assert_cmpint (fstat (descriptor, &metadata), ==, 0);
    g_assert_true (S_ISDIR (metadata.st_mode));
    close (descriptor);
    g_assert_true (g_file_set_contents ("/run/user/0/normal-cache", "cache", -1, &error));
    pecm30_speech_session_check (fixture.session, NULL, completed, &checked);
    wait_operation (&checked, NULL);
    g_assert_no_error (checked.error);
    g_assert_true (checked.success);
    fixture_end (&fixture);
}

static void
test_not_eligible_ambiguous_or_bad_identity (void)
{
    for (guint scenario = 0; scenario < 7; scenario++) {
        Fixture fixture;
        Operation operation = { 0 };

        fixture_init (&fixture, 1000);
        if (scenario == 0) fixture.active = FALSE;
        if (scenario == 1) fixture.remote = TRUE;
        if (scenario == 2) fixture.type = "tty";
        if (scenario == 3) fixture.class = "greeter";
        if (scenario == 4) fixture.second = TRUE;
        if (scenario == 5) fixture.property_uid = 1000;
        if (scenario == 6) fixture.oversized = TRUE;
        pecm30_speech_session_resolve (fixture.session, NULL, completed, &operation);
        wait_operation (&operation, NULL);
        g_assert_false (operation.success);
        g_assert_nonnull (operation.error);
        g_assert_false (flag (&fixture, "runtime-validated"));
        g_assert_false (g_dbus_connection_is_closed (fixture.client));
        g_clear_error (&operation.error);
        fixture_end (&fixture);
    }
}

static void
test_seat_and_runtime_policy (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        Fixture fixture;
        Operation operation = { 0 };

        fixture_init (&fixture, 1000);
        if (scenario == 0)
            fixture.seat_wrong = TRUE;
        if (scenario == 1)
            g_assert_cmpint (chmod ("/run/user/0", 0755), ==, 0);
        if (scenario == 2)
            g_assert_cmpint (chmod ("/run/user", 0777), ==, 0);
        if (scenario == 3) {
            g_assert_cmpint (rmdir ("/run/user/0"), ==, 0);
            g_assert_cmpint (symlink ("/tmp", "/run/user/0"), ==, 0);
        }
        pecm30_speech_session_resolve (fixture.session, NULL, completed, &operation);
        wait_operation (&operation, NULL);
        g_assert_false (operation.success);
        g_assert_nonnull (operation.error);
        g_assert_false (flag (&fixture, "runtime-validated"));
        g_clear_error (&operation.error);
        fixture_end (&fixture);
    }
}

static void
test_identity_or_runtime_changed (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        Fixture fixture;
        Operation operation = { 0 };

        fixture_init (&fixture, 1000);
        resolve (&fixture);
        if (scenario == 0)
            fixture.started++;
        else {
            g_assert_cmpint (rename ("/run/user/0", "/run/session-old"), ==, 0);
            g_assert_cmpint (mkdir ("/run/user/0", 0700), ==, 0);
        }
        pecm30_speech_session_check (fixture.session, NULL, completed, &operation);
        wait_operation (&operation, NULL);
        g_assert_false (operation.success);
        g_assert_nonnull (operation.error);
        g_assert_false (flag (&fixture, "runtime-validated"));
        g_clear_error (&operation.error);
        fixture_end (&fixture);
    }
}

static void
emit_property (Fixture *fixture, const gchar *path, const gchar *interface, const gchar *property, GVariant *value)
{
    GVariantBuilder values;

    g_variant_builder_init (&values, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add (&values, "{sv}", property, value);
    g_assert_true (g_dbus_connection_emit_signal (fixture->authority, NULL, path, SESSION_PROPERTIES, "PropertiesChanged",
        g_variant_new ("(sa{sv}as)", interface, &values, NULL), NULL));
    g_dbus_connection_flush_sync (fixture->authority, NULL, NULL);
    drain (fixture->context);
}

static void
test_notification_and_authority_loss (void)
{
    for (guint scenario = 0; scenario < 6; scenario++) {
        Fixture fixture;

        fixture_init (&fixture, 1000);
        resolve (&fixture);
        emit_property (&fixture, first_path, SESSION_INTERFACE, "IdleHint", g_variant_new_boolean (TRUE));
        g_assert_true (g_dbus_connection_emit_signal (fixture.authority, NULL, SESSION_MANAGER, "org.freedesktop.login1.Manager",
            "SessionRemoved", g_variant_new ("(so)", "ssh", second_path), NULL));
        drain (NULL);
        g_assert_cmpuint (fixture.faults, ==, 0);
        if (scenario == 0)
            emit_property (&fixture, first_path, SESSION_INTERFACE, "Active", g_variant_new_boolean (FALSE));
        if (scenario == 1)
            emit_property (&fixture, SESSION_SEAT, "org.freedesktop.login1.Seat", "ActiveSession", g_variant_new ("(so)", "2", second_path));
        if (scenario == 2) {
            g_assert_true (g_dbus_connection_emit_signal (fixture.authority, NULL, SESSION_MANAGER, "org.freedesktop.login1.Manager",
                "SessionRemoved", g_variant_new ("(so)", "1", first_path), NULL));
            drain (NULL);
        }
        if (scenario == 3) {
            g_autoptr(GDBusConnection) replacement = connection ();

            request_name (replacement, 6);
            drain (NULL);
            g_dbus_connection_close_sync (replacement, NULL, NULL);
        }
        if (scenario == 4) {
            g_dbus_connection_close_sync (fixture.client, NULL, NULL);
            drain (NULL);
        }
        if (scenario == 5) {
            g_assert_true (g_dbus_connection_emit_signal (fixture.authority, NULL, first_path, SESSION_PROPERTIES,
                "PropertiesChanged", g_variant_new ("(s)", "invalid-fixture-notification"), NULL));
            drain (NULL);
        }
        g_assert_cmpuint (fixture.faults, ==, 1);
        g_assert_false (flag (&fixture, "runtime-validated"));
        fixture_end (&fixture);
    }
}

static void
test_timeout_cancel_and_late_reply (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        Fixture fixture;
        Operation operation = { 0 };
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();
        guint queries;

        fixture_init (&fixture, scenario == 0 ? 150 : 1000);
        fixture.hold = TRUE;
        pecm30_speech_session_resolve (fixture.session, cancellable, completed, &operation);
        while (!fixture.pending) {
            iterate (NULL);
            g_usleep (1000);
        }
        if (scenario == 1)
            g_cancellable_cancel (cancellable);
        wait_operation (&operation, NULL);
        g_assert_false (operation.success);
        g_assert_nonnull (operation.error);
        queries = fixture.property_queries;
        g_dbus_method_invocation_return_value (fixture.pending, g_variant_new ("(a(susso))", NULL));
        g_clear_object (&fixture.pending);
        drain (NULL);
        g_assert_cmpuint (fixture.property_queries, ==, queries);
        g_assert_false (flag (&fixture, "runtime-validated"));
        g_clear_error (&operation.error);
        fixture_end (&fixture);
    }
}

static GDBusMessage *
nonroot_reply (GDBusConnection *bus, GDBusMessage *message, gboolean incoming, gpointer user_data)
{
    GVariant *body = g_dbus_message_get_body (message);

    if (incoming && g_dbus_message_get_message_type (message) == G_DBUS_MESSAGE_TYPE_METHOD_RETURN &&
        body && g_variant_is_of_type (body, G_VARIANT_TYPE ("(u)"))) {
        GDBusMessage *copy = g_dbus_message_copy (message, NULL);

        g_dbus_message_set_body (copy, g_variant_new ("(u)", 1000U));
        g_object_unref (message);
        return copy;
    }
    return message;
}

static void
test_nonroot_authority_rejected_before_session_lookup (void)
{
    Fixture fixture;
    Operation operation = { 0 };
    guint filter;

    fixture_init (&fixture, 1000);
    filter = g_dbus_connection_add_filter (fixture.client, nonroot_reply, NULL, NULL);
    pecm30_speech_session_resolve (fixture.session, NULL, completed, &operation);
    wait_operation (&operation, NULL);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_PERMISSION_DENIED);
    g_assert_cmpuint (fixture.listed, ==, 0);
    g_clear_error (&operation.error);
    g_dbus_connection_remove_filter (fixture.client, filter);
    fixture_end (&fixture);
}

static void
test_original_context_and_pending_dispose (void)
{
    Fixture fixture;
    Operation operation = { 0 };
    g_autoptr(GMainContext) context = g_main_context_new ();
    g_autoptr(GMainContext) foreign = g_main_context_new ();
    g_autoptr(GError) error = NULL;

    fixture_init (&fixture, 1000);
    g_clear_object (&fixture.session);
    fixture.context = context;
    fixture.hold = TRUE;
    g_main_context_push_thread_default (context);
    fixture.session = pecm30_speech_session_new (fixture.client, 1000, &error);
    g_main_context_pop_thread_default (context);
    g_assert_no_error (error);
    operation.expected = context;
    g_main_context_push_thread_default (foreign);
    pecm30_speech_session_resolve (fixture.session, NULL, completed, &operation);
    g_main_context_pop_thread_default (foreign);
    while (!fixture.pending) {
        iterate (context);
        g_usleep (1000);
    }
    g_object_run_dispose (G_OBJECT (fixture.session));
    wait_operation (&operation, context);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&operation.error);
    fixture_end (&fixture);
}

int
main (int argc, char **argv)
{
    int result;

    g_test_init (&argc, &argv, NULL);
    test_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (test_bus);
    g_test_add_func ("/speech-session/resolve-real-opath", test_constructor_resolve_and_real_opath);
    g_test_add_func ("/speech-session/eligibility-identity-bound", test_not_eligible_ambiguous_or_bad_identity);
    g_test_add_func ("/speech-session/seat-runtime-policy", test_seat_and_runtime_policy);
    g_test_add_func ("/speech-session/lifetime-inode-change", test_identity_or_runtime_changed);
    g_test_add_func ("/speech-session/notifications-authority-loss", test_notification_and_authority_loss);
    g_test_add_func ("/speech-session/timeout-cancel-late", test_timeout_cancel_and_late_reply);
    g_test_add_func ("/speech-session/nonroot-credential-fixture", test_nonroot_authority_rejected_before_session_lookup);
    g_test_add_func ("/speech-session/context-dispose", test_original_context_and_pending_dispose);
    result = g_test_run ();
    g_test_dbus_down (test_bus);
    g_object_unref (test_bus);
    return result;
}
