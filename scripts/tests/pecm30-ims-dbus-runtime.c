#include <gio/gio.h>
#include "pecm30-ims-dbus-generated.h"

#define MM_BASE_MODEM_VALID "base-modem-valid"
#define MM_IFACE_MODEM_STATE "iface-modem-state"
#define MM_MODEM_STATE_UNKNOWN 0
#define MM_MODEM_STATE_ENABLED 6
#define MM_MODEM_STATE_REGISTERED 8
#define MM_AUTHORIZATION_DEVICE_CONTROL "org.freedesktop.ModemManager1.Device.Control"

typedef struct {
    GDBusObjectSkeleton parent;
    gboolean valid;
    gint state;
} FixtureModem;

typedef GDBusObjectSkeletonClass FixtureModemClass;
G_DEFINE_TYPE (FixtureModem, fixture_modem, G_TYPE_DBUS_OBJECT_SKELETON)

static void
fixture_modem_get_property (GObject *object, guint property_id, GValue *value, GParamSpec *specification)
{
    FixtureModem *modem = (FixtureModem *) object;

    if (property_id == 1)
        g_value_set_boolean (value, modem->valid);
    else if (property_id == 2)
        g_value_set_int (value, modem->state);
    else
        G_OBJECT_WARN_INVALID_PROPERTY_ID (object, property_id, specification);
}

static void
fixture_modem_class_init (FixtureModemClass *klass)
{
    G_OBJECT_CLASS (klass)->get_property = fixture_modem_get_property;
    g_object_class_install_property (G_OBJECT_CLASS (klass), 1,
        g_param_spec_boolean (MM_BASE_MODEM_VALID, "valid", "valid", TRUE, G_PARAM_READABLE));
    g_object_class_install_property (G_OBJECT_CLASS (klass), 2,
        g_param_spec_int (MM_IFACE_MODEM_STATE, "state", "state", -1, 11, MM_MODEM_STATE_REGISTERED, G_PARAM_READABLE));
}

static void
fixture_modem_init (FixtureModem *modem)
{
    modem->valid = TRUE;
    modem->state = MM_MODEM_STATE_REGISTERED;
}

typedef FixtureModem FixturePecm30;
typedef FixtureModemClass FixturePecm30Class;
G_DEFINE_TYPE (FixturePecm30, fixture_pecm30, fixture_modem_get_type ())

static GObject *
fixture_dbus_modem_new (void)
{
    GObject *modem = g_object_new (fixture_pecm30_get_type (), NULL);

    g_dbus_object_skeleton_set_object_path (G_DBUS_OBJECT_SKELETON (modem), "/org/freedesktop/ModemManager1/Modem/0");
    return modem;
}

#define PECM30_TEST_IMS_DBUS
#define main ims_core_unused_main
#include "pecm30-ims-runtime.c"
#undef main

typedef enum {
    MM_BASE_MODEM_OPERATION_PRIORITY_DEFAULT = 1,
} MMBaseModemOperationPriority;

typedef struct {
    GTask *task;
    GAsyncReadyCallback callback;
    gpointer user_data;
} FixtureAuthorization;

typedef struct {
    GTask *task;
    gssize id;
} FixtureLock;

static struct {
    gboolean authorize;
    gboolean hold_authorization;
    GQueue authorizations;
    GQueue locks;
    gboolean locked;
    gssize current_id;
    gssize next_id;
    guint authorization_calls;
    guint lock_calls;
    guint unlock_calls;
} api_environment;

static void
fixture_authorization_complete (FixtureAuthorization *authorization, gboolean allowed)
{
    if (allowed)
        g_task_return_boolean (authorization->task, TRUE);
    else
        g_task_return_new_error (authorization->task, G_IO_ERROR, G_IO_ERROR_PERMISSION_DENIED, "synthetic Device.Control permission denied");
    authorization->callback (g_task_get_source_object (authorization->task), G_ASYNC_RESULT (authorization->task), authorization->user_data);
    g_object_unref (authorization->task);
    g_free (authorization);
}

static void
mm_base_modem_authorize (MMBaseModem *modem, GDBusMethodInvocation *invocation,
                         const gchar *authorization, GAsyncReadyCallback callback, gpointer user_data)
{
    FixtureAuthorization *pending = g_new0 (FixtureAuthorization, 1);

    g_assert_cmpstr (authorization, ==, MM_AUTHORIZATION_DEVICE_CONTROL);
    api_environment.authorization_calls++;
    pending->task = g_task_new (modem, NULL, NULL, NULL);
    pending->callback = callback;
    pending->user_data = user_data;
    if (api_environment.hold_authorization)
        g_queue_push_tail (&api_environment.authorizations, pending);
    else
        fixture_authorization_complete (pending, api_environment.authorize);
}

static gboolean
mm_base_modem_authorize_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static void
fixture_lock_run (FixtureLock *lock)
{
    api_environment.locked = TRUE;
    api_environment.current_id = lock->id;
    g_task_return_int (lock->task, lock->id);
    g_object_unref (lock->task);
    g_free (lock);
}

static void
mm_base_modem_operation_lock (MMBaseModem *modem, MMBaseModemOperationPriority priority,
                              const gchar *description, GAsyncReadyCallback callback, gpointer user_data)
{
    FixtureLock *lock = g_new0 (FixtureLock, 1);

    g_assert_cmpuint (priority, ==, MM_BASE_MODEM_OPERATION_PRIORITY_DEFAULT);
    api_environment.lock_calls++;
    lock->id = api_environment.next_id++;
    lock->task = g_task_new (modem, NULL, callback, user_data);
    if (api_environment.locked)
        g_queue_push_tail (&api_environment.locks, lock);
    else
        fixture_lock_run (lock);
}

static gssize
mm_base_modem_operation_lock_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_int (G_TASK (result), error);
}

static void
mm_base_modem_operation_unlock (MMBaseModem *modem, gssize id)
{
    g_assert_true (api_environment.locked);
    g_assert_cmpint (api_environment.current_id, ==, id);
    api_environment.unlock_calls++;
    api_environment.locked = FALSE;
    if (!g_queue_is_empty (&api_environment.locks))
        fixture_lock_run (g_queue_pop_head (&api_environment.locks));
}

static void
mm_dbus_method_invocation_take_error (GDBusMethodInvocation *invocation, GError *error)
{
    g_dbus_method_invocation_return_gerror (invocation, error);
    g_error_free (error);
}

#include "ims-dbus-actual.inc"

static void
fixture_pecm30_init (FixturePecm30 *modem)
{
}

static void
fixture_pecm30_class_init (FixturePecm30Class *klass)
{
    pecm30_ims_dbus_class_init (G_OBJECT_CLASS (klass));
}

static void
test_ims_property (void)
{
    g_autoptr(GObject) modem = fixture_dbus_modem_new ();
    GParamSpec *property = g_object_class_find_property (G_OBJECT_GET_CLASS (modem), "ims");
    GObject *current = NULL;
    gboolean valid = FALSE;
    gint state = 0;

    g_assert_nonnull (property);
    g_assert_cmpuint (property->value_type, ==, PECM30_DBUS_TYPE_IMS);
    g_assert_false (property->flags & G_PARAM_WRITABLE);
    g_object_get (modem, "ims", &current, MM_BASE_MODEM_VALID, &valid, MM_IFACE_MODEM_STATE, &state, NULL);
    g_assert_true (valid);
    g_assert_cmpint (state, ==, MM_MODEM_STATE_REGISTERED);
    g_assert_null (current);
    for (guint index = 0; index < 2; index++) {
        pecm30_ims_dbus_setup (MM_BASE_MODEM (modem));
        g_object_notify (modem, "ims");
        g_object_get (modem, "ims", &current, NULL);
        g_assert_true (current == G_OBJECT (ims_dbus_get (MM_BASE_MODEM (modem))->skeleton));
        g_object_add_weak_pointer (current, (gpointer *) &current);
        g_object_unref (current);
        pecm30_ims_dbus_dispose (MM_BASE_MODEM (modem));
        g_assert_null (current);
        g_object_notify (modem, "ims");
        g_object_get (modem, "ims", &current, NULL);
        g_assert_null (current);
    }
}

typedef struct {
    gboolean done;
    GVariant *response;
    GError *error;
} ApiResult;

typedef struct {
    GObject *modem;
    GDBusObjectManagerServer *manager;
    GDBusConnection *server;
    GDBusConnection *client;
} ApiFixture;

static GTestDBus *private_bus;

static GDBusConnection *
fixture_connection (void)
{
    g_autoptr(GError) error = NULL;
    GDBusConnection *connection = g_dbus_connection_new_for_address_sync (
        g_test_dbus_get_bus_address (private_bus), G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT |
        G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);

    g_assert_no_error (error);
    g_assert_nonnull (connection);
    return connection;
}

static ApiFixture
api_fixture (void)
{
    ApiFixture fixture = { 0 };

    memset (&api_environment, 0, sizeof (api_environment));
    api_environment.authorize = TRUE;
    g_queue_init (&api_environment.authorizations);
    g_queue_init (&api_environment.locks);
    fixture.modem = start ();
    fixture.server = fixture_connection ();
    fixture.client = fixture_connection ();
    fixture.manager = g_dbus_object_manager_server_new ("/org/freedesktop/ModemManager1");
    g_dbus_object_manager_server_export (fixture.manager, G_DBUS_OBJECT_SKELETON (fixture.modem));
    g_dbus_object_manager_server_set_connection (fixture.manager, fixture.server);
    g_assert_nonnull (ims_dbus_get (fixture.modem));
    return fixture;
}

static void
api_fixture_end (ApiFixture *fixture)
{
    g_assert_false (api_environment.locked);
    g_assert_true (g_queue_is_empty (&api_environment.authorizations));
    g_assert_true (g_queue_is_empty (&api_environment.locks));
    g_assert_null (ims_dbus_get (fixture->modem)->requests);
    g_dbus_object_manager_server_unexport (fixture->manager, "/org/freedesktop/ModemManager1/Modem/0");
    g_dbus_object_manager_server_set_connection (fixture->manager, NULL);
    g_clear_object (&fixture->manager);
    stop (fixture->modem);
    g_assert_true (g_dbus_connection_close_sync (fixture->client, NULL, NULL));
    g_assert_true (g_dbus_connection_close_sync (fixture->server, NULL, NULL));
    g_clear_object (&fixture->client);
    g_clear_object (&fixture->server);
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
api_done (GObject *connection, GAsyncResult *result, ApiResult *call)
{
    call->response = g_dbus_connection_call_finish (G_DBUS_CONNECTION (connection), result, &call->error);
    call->done = TRUE;
}

static void
api_call (ApiFixture *fixture, const gchar *method, GVariant *parameters, ApiResult *call)
{
    g_dbus_connection_call (fixture->client, g_dbus_connection_get_unique_name (fixture->server),
        "/org/freedesktop/ModemManager1/Modem/0", ims_dbus_interface, method, parameters,
        G_VARIANT_TYPE ("(a{sv})"), G_DBUS_CALL_FLAGS_NONE, 5000, NULL, (GAsyncReadyCallback) api_done, call);
}

static void
api_wait (ApiResult *call)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (!call->done && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_true (call->done);
}

static void
api_commands (guint count)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (environment.commands < count && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpuint (environment.commands, ==, count);
}

static void
api_authorizations (guint count)
{
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

    while (api_environment.authorization_calls < count && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpuint (api_environment.authorization_calls, ==, count);
}

static void
api_result_clear (ApiResult *call)
{
    g_clear_pointer (&call->response, g_variant_unref);
    g_clear_error (&call->error);
}

static void
api_configure_pending (ApiFixture *fixture, ApiResult *activation)
{
    api_call (fixture, "Start", g_variant_new ("(s)", "volte-vonr-sms"), activation);
    api_commands (1);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    reply_on (1, prerequisite_responses[0]);
    reply_on (1, "");
    reply ("");
    reply ("");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSCFG=3,0,0,0,1,1");
    reply ("");
    reply ("+CIREG: 2,0,0");
    g_assert_false (activation->done);
    g_assert_true (api_environment.locked);
}

static void
api_stop_registered (ApiFixture *fixture)
{
    ApiResult deactivation = { 0 };
    guint before = environment.commands;

    api_call (fixture, "Stop", NULL, &deactivation);
    api_commands (before + 1);
    control_finish_stop (fixture->modem, TRUE);
    api_wait (&deactivation);
    g_assert_no_error (deactivation.error);
    api_result_clear (&deactivation);
}

static void
test_api_status_is_exported_and_never_touches_hardware (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult status = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    gboolean known = TRUE;

    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    g_assert_true (g_variant_lookup (dictionary, "registration-known", "b", &known));
    g_assert_false (known);
    g_assert_cmpuint (api_environment.authorization_calls, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.configuration_record);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_vops_indication_is_passive_and_visible (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult status = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    g_autoptr(GVariant) reports = NULL;
    gboolean value;
    guint64 revision;

    receive (fixture.modem, 1, "+EIRS: 0");
    receive (fixture.modem, 1, "+CIREPI: 1,0");
    receive (fixture.modem, 1, "+EIDRS: 0");
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    g_assert_true (g_variant_lookup (dictionary, "vops-indication-revision", "t", &revision));
    g_assert_cmpuint (revision, ==, 1);
    reports = g_variant_lookup_value (dictionary, "registration-reports", G_VARIANT_TYPE_VARDICT);
    for (guint index = 0; index < 2; index++) {
        g_autoptr(GVariant) report = g_variant_lookup_value (reports, index ? "EIDRS" : "EIRS", G_VARIANT_TYPE_VARDICT);
        gint number;

        g_assert_true (g_variant_lookup (report, "integer-1", "i", &number));
        g_assert_cmpint (number, ==, 0);
        g_assert_true (g_variant_lookup (report, "revision", "t", &revision));
        g_assert_cmpuint (revision, ==, index + 1);
    }
    g_assert_true (g_variant_lookup (dictionary, "vops-last-indication", "b", &value));
    g_assert_true (value);
    g_assert_true (g_variant_lookup (dictionary, "registration-known", "b", &value));
    g_assert_false (value);
    g_assert_true (g_variant_lookup (dictionary, "prerequisites-known", "b", &value));
    g_assert_false (value);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_eireg_is_cached_diagnostics_not_registration_or_hardware_access (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult status = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    g_autoptr(GVariant) reports = NULL;
    g_autoptr(GVariant) observation = NULL;
    const gchar *source_port;
    gboolean registered = TRUE;
    guint count;
    gint integer;

    receive (fixture.modem, 2, "+EIREG: 1,0,0,0,0,5,0,2");
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    reports = g_variant_lookup_value (dictionary, "registration-reports", G_VARIANT_TYPE_VARDICT);
    observation = g_variant_lookup_value (reports, "EIREG", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (observation, "registration-state", "i", &integer));
    g_assert_cmpint (integer, ==, 1);
    g_assert_true (g_variant_lookup (observation, "field-count", "u", &count));
    g_assert_cmpuint (count, ==, 8);
    g_assert_true (g_variant_lookup (observation, "extension-1", "i", &integer));
    g_assert_cmpint (integer, ==, 2);
    const gchar *hint;
    g_assert_true (g_variant_lookup (observation, "reported-access-hint", "&s", &hint));
    g_assert_cmpstr (hint, ==, "nr");
    g_assert_false (g_variant_lookup (observation, "slot", "i", &integer));
    g_assert_true (g_variant_lookup (observation, "source-port", "&s", &source_port));
    g_assert_cmpstr (source_port, ==, port_names[2]);
    g_assert_true (g_variant_lookup (dictionary, "registered", "b", &registered));
    g_assert_false (registered);
    g_assert_cmpuint (ims_get (fixture.modem)->engine, ==, IMS_ENGINE_UNKNOWN);
    g_assert_cmpuint (api_environment.authorization_calls, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_denied_requests_and_bad_profiles_never_acquire_the_modem (void)
{
    ApiFixture fixture = api_fixture ();
    const gchar *methods[] = { "Start", "Stop", "Refresh", "Recover", "InspectConfiguration", "InspectSmsPolicy" };

    api_environment.authorize = FALSE;
    for (guint index = 0; index < G_N_ELEMENTS (methods); index++) {
        ApiResult call = { 0 };

        api_call (&fixture, methods[index], index ? NULL : g_variant_new ("(s)", "sms"), &call);
        api_wait (&call);
        g_assert_nonnull (call.error);
        g_assert_nonnull (strstr (call.error->message, "denied"));
        api_result_clear (&call);
    }
    {
        ApiResult call = { 0 };

        api_call (&fixture, "Start", g_variant_new ("(s)", "sms;ATD123"), &call);
        api_wait (&call);
        g_assert_nonnull (call.error);
        api_result_clear (&call);
    }
    g_assert_cmpuint (api_environment.authorization_calls, ==, 6);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    g_assert_cmpuint (environment.commands, ==, 0);
    api_fixture_end (&fixture);
}

static gboolean
api_dispatch_registration (gpointer data)
{
    receive (G_OBJECT (data), 2, "+CIREGU: 1,5");
    return G_SOURCE_REMOVE;
}

static void
test_api_start_registration_and_stop_use_real_controller_callbacks (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult status = { 0 };
    g_autoptr(GVariant) result = NULL;
    gboolean active;
    guint mask;

    api_configure_pending (&fixture, &activation);
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_assert_false (activation.done);
    receive (fixture.modem, 2, "+EIMCFLAG: 1");
    g_assert_false (activation.done);
    g_idle_add (api_dispatch_registration, fixture.modem);
    api_wait (&activation);
    g_assert_no_error (activation.error);
    g_variant_get (activation.response, "(@a{sv})", &result);
    g_assert_true (g_variant_lookup (result, "registered", "b", &active) && active);
    g_assert_true (g_variant_lookup (result, "voice-available", "b", &active) && active);
    g_assert_true (g_variant_lookup (result, "sms-available", "b", &active) && active);
    g_assert_true (g_variant_lookup (result, "capabilities", "u", &mask));
    g_assert_cmpuint (mask, ==, 5);
    g_assert_false (api_environment.locked);
    api_stop_registered (&fixture);
    g_assert_cmpuint (api_environment.lock_calls, ==, 2);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 2);
    api_result_clear (&status);
    api_result_clear (&activation);
    api_fixture_end (&fixture);
}

static void
test_api_submission_fence (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult status = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    gboolean quiet = TRUE;

    environment.sms_submit_active = TRUE;
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    g_assert_true (g_variant_lookup (dictionary, "sms-submit-quiet", "b", &quiet));
    g_assert_false (quiet);
    api_result_clear (&status);
    status = (ApiResult) { 0 };
    api_call (&fixture, "PrepareShutdown", NULL, &status);
    api_wait (&status);
    g_assert_nonnull (status.error);
    g_assert_true (ims_dbus_get (fixture.modem)->quiescing);
    api_result_clear (&status);
    environment.sms_submit_active = FALSE;
    g_assert_false (pecm30_ims_submit_allowed (fixture.modem));
    status = (ApiResult) { 0 };
    api_call (&fixture, "PrepareShutdown", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_selection_history (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult status = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    g_autoptr(GVariant) reports = NULL;
    g_autoptr(GVariant) previous = NULL;
    g_autoptr(GVariant) current = NULL;
    g_autoptr(GVariant) reset = NULL;
    g_autoptr(GVariant) pair = NULL;
    gboolean fresh;
    guint64 revision;
    guint32 cause;
    guint before;

    receive (fixture.modem, 5, "+EIMSPDN: \"reject\",29,\"ims\"");
    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    receive (fixture.modem, 0, "+EAPNINFO: EAPNSET,\"ims\",\"ims\",1,0,0,\"IPv4v6\",\"IPv4v6\",0");
    receive (fixture.modem, 5, "+EIMSPDN: \"init\"");
    receive (fixture.modem, 5, "+EIMSPDN: \"reject\",33,\"emergency\"");
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    reports = g_variant_lookup_value (dictionary, "selection-reports", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (reports, "start-sequence", "t", &revision));
    g_assert_cmpuint (revision, ==, 1);
    g_assert_true (g_variant_lookup (reports, "start-baseline", "t", &revision));
    g_assert_cmpuint (revision, ==, 1);
    previous = g_variant_lookup_value (reports, "ims-reject", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (previous, "since-start", "b", &fresh));
    g_assert_false (fresh);
    g_assert_true (g_variant_lookup (previous, "cause", "u", &cause));
    g_assert_cmpuint (cause, ==, 29);
    current = g_variant_lookup_value (reports, "emergency-reject", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (current, "since-start", "b", &fresh));
    g_assert_true (fresh);
    g_assert_true (g_variant_lookup (current, "cause", "u", &cause));
    g_assert_cmpuint (cause, ==, 33);
    reset = g_variant_lookup_value (reports, "pdn-init", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (reset, "revision", "t", &revision));
    g_assert_cmpuint (revision, ==, 3);
    pair = g_variant_lookup_value (reports, "apn-ims-pair", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (pair, "since-start", "b", &fresh));
    g_assert_true (fresh);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (activation.done);
    g_assert_false (status_boolean (fixture.modem, "registered"));
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_stop_registered (&fixture);
    api_result_clear (&status);
    api_result_clear (&activation);
    api_fixture_end (&fixture);
}

static void
test_api_start_waits_for_bearer_terminals (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        ApiFixture fixture = api_fixture ();
        ApiResult activation = { 0 };
        guint before;

        api_configure_pending (&fixture, &activation);
        before = environment.commands;
        receive (fixture.modem, 1, "+EIMSPDN: \"notify\", 21, 1, \"ims\",2,1,192.0.2.1,0");
        receive (fixture.modem, 5, "+EIMSPDIS: 18,0,2,\"ccmni0\"");
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, before), ==, "+EIMSPDN=\"confirm\",21,0");
        receive (fixture.modem, 2, "+CIREGU: 1,5");
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_test_message ("registration before bearer terminal: lock=%d", api_environment.locked);
        g_assert_true (api_environment.locked);
        g_assert_false (activation.done);
        reply_on (1, "");
        g_assert_true (api_environment.locked);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, before + 1), ==, "+EIMSPDIS=18,2,0");
        if (scenario == 2)
            receive (fixture.modem, 2, "+CIREGU: 0");
        reply_on (1, scenario == 1 ? NULL : "");
        if (scenario == 2) {
            g_assert_true (api_environment.locked);
            g_assert_false (activation.done);
            receive (fixture.modem, 2, "+CIREGU: 1,5");
        }
        api_wait (&activation);
        g_assert_false (api_environment.locked);
        g_assert_cmpuint (environment.commands, ==, before + 2);
        if (scenario == 1) {
            g_assert_nonnull (activation.error);
            g_assert_true (environment.configuration_record);
            g_assert_true (environment.lease_record);
        } else {
            g_assert_no_error (activation.error);
            api_stop_registered (&fixture);
        }
        api_result_clear (&activation);
        api_fixture_end (&fixture);
    }
}

static void
test_api_delayed_registration_keeps_lock_through_readback (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    control_fire_recheck (fixture.modem);
    g_assert_cmpuint (environment.commands, ==, before + 1);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_false (activation.done);
    g_assert_true (api_environment.locked);
    reply ("+CIREG: 2,0,0");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    g_assert_false (api_environment.locked);
    api_stop_registered (&fixture);
    api_result_clear (&activation);
    api_fixture_end (&fixture);
}

static void
test_api_eregrt_is_not_a_registration_deadline_or_success (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult status = { 0 }, activation = { 0 };
    g_autoptr(GVariant) dictionary = NULL;
    g_autoptr(GVariant) reports = NULL;
    g_autoptr(GVariant) timer = NULL;
    ImsControl *control = ims_control_get (fixture.modem);
    guint deadline, recheck, before;
    gint value;

    api_configure_pending (&fixture, &activation);
    deadline = control->deadline;
    recheck = control->registration_recheck;
    before = environment.commands;
    receive (fixture.modem, 2, "+EREGRT: 1,90,0,44");
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    g_variant_get (status.response, "(@a{sv})", &dictionary);
    reports = g_variant_lookup_value (dictionary, "registration-reports", G_VARIANT_TYPE_VARDICT);
    timer = g_variant_lookup_value (reports, "EREGRT", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (timer, "rereg-flag", "i", &value) && value == 1);
    g_assert_true (g_variant_lookup (timer, "rereg-remain-time", "i", &value) && value == 90);
    g_assert_true (g_variant_lookup (timer, "resub-flag", "i", &value) && value == 0);
    g_assert_true (g_variant_lookup (timer, "resub-remain-time", "i", &value) && value == 44);
    g_assert_cmpuint (control->deadline, ==, deadline);
    g_assert_cmpuint (control->registration_recheck, ==, recheck);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (activation.done);
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_stop_registered (&fixture);
    api_result_clear (&activation);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_stop_contradiction_waits_for_last_inflight_terminal (void)
{
    const gchar *events[] = { "+CIREGU: 1,5", "+EIMCFLAG: 1", "+EIMS: 1" };

    for (guint scenario = 0; scenario < 6; scenario++) {
        ApiFixture fixture = api_fixture ();
        ApiResult activation = { 0 }, shutdown = { 0 };
        guint before;

        api_configure_pending (&fixture, &activation);
        receive (fixture.modem, 2, "+CIREGU: 1,5");
        api_wait (&activation);
        g_assert_no_error (activation.error);
        before = environment.commands;
        api_call (&fixture, "Stop", NULL, &shutdown);
        api_commands (before + 1);
        reply ("");
        receive (fixture.modem, 1, "+EIMCFLAG: 0");
        reply ("+CIREG: 2,0,0");
        reply ("");
        if (scenario % 2)
            reply ("+CIREG: 0,0,0");
        before = environment.commands;
        receive (fixture.modem, 2, events[scenario / 2]);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (api_environment.locked);
        g_assert_false (shutdown.done);
        g_assert_false (ims_control_get (fixture.modem)->off_proved);
        if (scenario % 2)
            reply_on (1, "");
        else
            reply ("+CIREG: 0,0,0");
        api_wait (&shutdown);
        g_assert_nonnull (shutdown.error);
        g_assert_false (api_environment.locked);
        g_assert_cmpuint (api_environment.unlock_calls, ==, 2);
        g_assert_true (environment.configuration_record && environment.lease_record);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_cmpuint (ims_control_get (fixture.modem)->mode, ==, IMS_CONTROL_FAULTED);
        api_result_clear (&activation);
        api_result_clear (&shutdown);
        api_fixture_end (&fixture);
    }
}

static void
test_api_authorized_stop_cancels_a_start_without_deadlocking_the_lock (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_commands (before + 1);
    g_assert_cmpuint (api_environment.lock_calls, ==, 1);
    g_assert_true (api_environment.locked);
    control_finish_stop (fixture.modem, TRUE);
    api_wait (&activation);
    api_wait (&deactivation);
    g_assert_nonnull (activation.error);
    g_assert_no_error (deactivation.error);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_denied_stop_cannot_cancel_an_authorized_start (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult denied = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    api_environment.authorize = FALSE;
    api_call (&fixture, "Stop", NULL, &denied);
    api_wait (&denied);
    g_assert_nonnull (denied.error);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (ims_control_get (fixture.modem)->stop_requested);
    api_environment.authorize = TRUE;
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_stop_registered (&fixture);
    api_result_clear (&activation);
    api_result_clear (&denied);
    api_fixture_end (&fixture);
}

static void
test_api_stop_wins_before_the_start_authorization_arrives (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };

    api_environment.hold_authorization = TRUE;
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
    api_authorizations (1);
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_authorizations (2);
    fixture_authorization_complete (g_queue_pop_tail (&api_environment.authorizations), TRUE);
    api_wait (&deactivation);
    fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), TRUE);
    api_wait (&activation);
    g_assert_no_error (deactivation.error);
    g_assert_nonnull (activation.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 1);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_queued_start_is_cancelled_before_the_native_lock_is_granted (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };

    api_environment.locked = TRUE;
    api_environment.current_id = 1000;
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
    api_authorizations (1);
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_authorizations (2);
    g_assert_cmpuint (g_queue_get_length (&api_environment.locks), ==, 2);
    mm_base_modem_operation_unlock (fixture.modem, 1000);
    api_wait (&activation);
    api_wait (&deactivation);
    g_assert_nonnull (activation.error);
    g_assert_no_error (deactivation.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 3);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_object_replacement_during_authorization_or_lock_wait (void)
{
    for (guint waiting_lock = 0; waiting_lock < 2; waiting_lock++) {
        ApiFixture fixture = api_fixture ();
        ApiResult activation = { 0 };

        api_environment.hold_authorization = !waiting_lock;
        if (waiting_lock) {
            api_environment.locked = TRUE;
            api_environment.current_id = 1000;
        }
        api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
        api_authorizations (1);
        pecm30_ims_dispose (fixture.modem);
        pecm30_ims_setup (fixture.modem);
        if (waiting_lock)
            mm_base_modem_operation_unlock (fixture.modem, 1000);
        else
            fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), TRUE);
        api_wait (&activation);
        g_assert_nonnull (activation.error);
        g_assert_cmpuint (environment.commands, ==, 0);
        api_result_clear (&activation);
        api_fixture_end (&fixture);
    }
}

static void
test_api_state_is_rechecked_after_authorization_and_lock (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };

    ((FixtureModem *) fixture.modem)->valid = FALSE;
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
    api_wait (&activation);
    g_assert_nonnull (activation.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_wait (&deactivation);
    g_assert_no_error (deactivation.error);
    g_assert_false (ims_control_get (fixture.modem)->off_proved);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 2);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_refresh_is_authorized_serialized_and_not_an_activation (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult refresh = { 0 };

    api_call (&fixture, "Refresh", NULL, &refresh);
    api_commands (1);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    api_wait (&refresh);
    g_assert_no_error (refresh.error);
    g_assert_true (ims_get (fixture.modem)->prerequisites_known);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 4);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    api_result_clear (&refresh);
    api_fixture_end (&fixture);
}

static void
test_api_provisioning_is_authorized_and_waits_for_value_before_unlock (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult inspection = { 0 };
    ApiResult blocked = { 0 };

    api_environment.authorize = FALSE;
    api_call (&fixture, "InspectProvisioning", NULL, &inspection);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&inspection);
    inspection = (ApiResult) { 0 };
    api_environment.authorize = TRUE;
    api_call (&fixture, "InspectProvisioning", NULL, &inspection);
    api_commands (1);
    reply ("");
    g_assert_true (api_environment.locked);
    g_assert_false (ims_get (fixture.modem)->provisioning.known);
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &blocked);
    api_wait (&blocked);
    g_assert_nonnull (blocked.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    receive (fixture.modem, 0, "+EPVSGET: \"sms_over_ip\",\"1\"");
    api_wait (&inspection);
    g_assert_no_error (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    g_assert_true (ims_get (fixture.modem)->provisioning.known);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    api_result_clear (&inspection);
    api_result_clear (&blocked);
    api_fixture_end (&fixture);
}

static void
test_api_stop_during_readiness_keeps_lock_until_readonly_callback (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };

    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
    api_commands (1);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    g_assert_cmpuint (environment.commands, ==, 5);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_authorizations (2);
    g_assert_true (api_environment.locked);
    reply_on (1, prerequisite_responses[0]);
    api_wait (&activation);
    api_wait (&deactivation);
    g_assert_nonnull (activation.error);
    g_assert_no_error (deactivation.error);
    g_assert_cmpuint (environment.commands, ==, 5);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_readonly_transport_is_authorized_and_never_activates (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult inspection = { 0 };
    ApiResult blocked = { 0 };

    api_environment.authorize = FALSE;
    api_call (&fixture, "InspectTransport", NULL, &inspection);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&inspection);
    inspection = (ApiResult) { 0 };
    api_environment.authorize = TRUE;
    api_call (&fixture, "InspectTransport", NULL, &inspection);
    api_commands (1);
    reply (prerequisite_responses[0]);
    g_assert_cmpuint (environment.commands, ==, 2);
    g_assert_false (ims_get (fixture.modem)->transport_known);
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &blocked);
    api_wait (&blocked);
    g_assert_nonnull (blocked.error);
    g_assert_true (api_environment.locked);
    reply_on (1, prerequisite_responses[0]);
    api_wait (&inspection);
    g_assert_no_error (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    g_assert_true (ims_get (fixture.modem)->transport_known);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (ims_control_get (fixture.modem)->mode, ==, IMS_CONTROL_PASSIVE);
    g_assert_false (status_boolean (fixture.modem, "registered"));
    api_result_clear (&inspection);
    api_result_clear (&blocked);
    api_fixture_end (&fixture);
}

static void
test_api_request_queue_is_bounded_without_blocking_cached_status (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult calls[9] = { 0 };
    ApiResult status = { 0 };

    api_environment.hold_authorization = TRUE;
    for (guint index = 0; index < 9; index++)
        api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &calls[index]);
    api_wait (&calls[8]);
    g_assert_nonnull (calls[8].error);
    g_assert_cmpuint (api_environment.authorization_calls, ==, 8);
    api_call (&fixture, "GetStatus", NULL, &status);
    api_wait (&status);
    g_assert_no_error (status.error);
    while (!g_queue_is_empty (&api_environment.authorizations))
        fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), FALSE);
    for (guint index = 0; index < 9; index++) {
        api_wait (&calls[index]);
        g_assert_nonnull (calls[index].error);
        api_result_clear (&calls[index]);
    }
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&status);
    api_fixture_end (&fixture);
}

static void
test_api_group_retains_lock_when_start_completion_was_already_queued (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };

    api_configure_pending (&fixture, &activation);
    api_environment.hold_authorization = TRUE;
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_authorizations (2);
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), TRUE);
    api_wait (&activation);
    g_assert_nonnull (activation.error);
    g_assert_true (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 0);
    control_finish_stop (fixture.modem, TRUE);
    api_wait (&deactivation);
    g_assert_no_error (deactivation.error);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_failed_cleanup_is_not_hidden_as_a_successful_cancellation (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult deactivation = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    api_call (&fixture, "Stop", NULL, &deactivation);
    api_commands (before + 1);
    reply ("");
    control_fire_deadline (fixture.modem);
    api_wait (&activation);
    api_wait (&deactivation);
    g_assert_nonnull (activation.error);
    g_assert_nonnull (strstr (activation.error->message, "deadline"));
    g_assert_nonnull (deactivation.error);
    g_assert_nonnull (strstr (deactivation.error->message, "deadline"));
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    api_result_clear (&activation);
    api_result_clear (&deactivation);
    api_fixture_end (&fixture);
}

static void
test_api_denied_shutdown_cannot_fence_or_cancel (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult shutdown = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    api_environment.authorize = FALSE;
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_wait (&shutdown);
    g_assert_nonnull (shutdown.error);
    g_assert_false (ims_dbus_get (fixture.modem)->quiescing);
    g_assert_false (activation.done);
    g_assert_cmpuint (environment.commands, ==, before);
    api_environment.authorize = TRUE;
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_stop_registered (&fixture);
    api_result_clear (&activation);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_shutdown_reserved_slot_fences_pending_and_future_starts (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activations[8] = { 0 };
    ApiResult shutdown = { 0 };
    ApiResult future = { 0 };
    guint64 generation = ims_dbus_get (fixture.modem)->generation;

    api_environment.hold_authorization = TRUE;
    for (guint index = 0; index < G_N_ELEMENTS (activations); index++)
        api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activations[index]);
    api_authorizations (8);
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_authorizations (9);
    fixture_authorization_complete (g_queue_pop_tail (&api_environment.authorizations), TRUE);
    api_wait (&shutdown);
    g_assert_no_error (shutdown.error);
    g_assert_true (ims_dbus_get (fixture.modem)->quiescing);
    while (!g_queue_is_empty (&api_environment.authorizations))
        fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), TRUE);
    for (guint index = 0; index < G_N_ELEMENTS (activations); index++) {
        api_wait (&activations[index]);
        g_assert_nonnull (activations[index].error);
        api_result_clear (&activations[index]);
    }
    api_environment.hold_authorization = FALSE;
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &future);
    api_wait (&future);
    g_assert_nonnull (future.error);
    g_assert_cmpuint (ims_dbus_get (fixture.modem)->generation, ==, generation);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 1);
    api_result_clear (&future);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_shutdown_fences_inspections (void)
{
    const gchar *methods[] = { "Refresh", "InspectProvisioning", "InspectConfiguration", "InspectSmsPolicy", "InspectTransport" };

    for (guint scenario = 0; scenario < 3; scenario++) {
        ApiFixture fixture = api_fixture ();
        ApiResult calls[G_N_ELEMENTS (methods)] = { 0 };
        ApiResult shutdown = { 0 };
        ApiResult status = { 0 };

        if (scenario == 0) {
            api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
            api_wait (&shutdown);
            g_assert_no_error (shutdown.error);
        } else if (scenario == 1)
            api_environment.hold_authorization = TRUE;
        else {
            api_environment.locked = TRUE;
            api_environment.current_id = 1000;
        }
        for (guint index = 0; index < G_N_ELEMENTS (methods); index++)
            api_call (&fixture, methods[index], NULL, &calls[index]);
        if (scenario != 0)
            api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
        api_authorizations (G_N_ELEMENTS (methods) + 1);
        if (scenario == 1) {
            fixture_authorization_complete (g_queue_pop_tail (&api_environment.authorizations), TRUE);
            api_wait (&shutdown);
            while (!g_queue_is_empty (&api_environment.authorizations))
                fixture_authorization_complete (g_queue_pop_head (&api_environment.authorizations), TRUE);
        } else if (scenario == 2)
            mm_base_modem_operation_unlock (fixture.modem, 1000);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_test_message ("shutdown scenario=%u lock requests=%u commands=%u", scenario, api_environment.lock_calls, environment.commands);
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_cmpuint (api_environment.lock_calls, ==, scenario == 2 ? 1 + G_N_ELEMENTS (methods) : 1);
        api_wait (&shutdown);
        g_assert_no_error (shutdown.error);
        for (guint index = 0; index < G_N_ELEMENTS (methods); index++) {
            api_wait (&calls[index]);
            g_assert_nonnull (calls[index].error);
            api_result_clear (&calls[index]);
        }
        api_call (&fixture, "GetStatus", NULL, &status);
        api_wait (&status);
        g_assert_no_error (status.error);
        g_assert_false (api_environment.locked);
        g_assert_cmpuint (environment.commands, ==, 0);
        api_result_clear (&status);
        api_result_clear (&shutdown);
        api_fixture_end (&fixture);
    }
}

static void
test_api_coalesced_shutdown_waiters_share_proof_and_keep_the_lock (void)
{
    for (guint outcome = 0; outcome < 3; outcome++) {
        ApiFixture fixture = api_fixture ();
        ApiResult activation = { 0 };
        ApiResult deactivation = { 0 };
        ApiResult waiters[3] = { 0 };
        guint before;
        guint64 generation = ims_dbus_get (fixture.modem)->generation;

        api_configure_pending (&fixture, &activation);
        before = environment.commands;
        api_call (&fixture, "Stop", NULL, &deactivation);
        api_commands (before + 1);
        for (guint index = 0; index < G_N_ELEMENTS (waiters); index++)
            api_call (&fixture, index == 1 ? "Stop" : "PrepareShutdown", NULL, &waiters[index]);
        api_authorizations (5);
        g_assert_true (ims_dbus_get (fixture.modem)->quiescing);
        g_assert_cmpuint (g_list_length (ims_dbus_get (fixture.modem)->active->stop_waiters), ==, 3);
        g_assert_cmpuint (api_environment.lock_calls, ==, 1);
        g_assert_cmpuint (api_environment.unlock_calls, ==, 0);
        if (outcome == 0)
            control_finish_stop (fixture.modem, TRUE);
        else if (outcome == 1) {
            reply ("");
            control_fire_deadline (fixture.modem);
        } else {
            pecm30_ims_dispose (fixture.modem);
            pecm30_ims_setup (fixture.modem);
            reply ("");
            g_assert_cmpuint (ims_dbus_get (fixture.modem)->generation, !=, generation);
            g_assert_false (ims_dbus_get (fixture.modem)->quiescing);
        }
        api_wait (&activation);
        api_wait (&deactivation);
        g_assert_nonnull (activation.error);
        for (guint index = 0; index < G_N_ELEMENTS (waiters); index++) {
            api_wait (&waiters[index]);
            if (outcome == 0)
                g_assert_no_error (waiters[index].error);
            else {
                g_assert_nonnull (waiters[index].error);
                if (outcome == 1)
                    g_assert_nonnull (strstr (waiters[index].error->message, "deadline"));
            }
            api_result_clear (&waiters[index]);
        }
        if (outcome == 0)
            g_assert_no_error (deactivation.error);
        else
            g_assert_nonnull (deactivation.error);
        g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
        api_result_clear (&activation);
        api_result_clear (&deactivation);
        api_fixture_end (&fixture);
    }
}

typedef struct {
    gboolean done;
    gchar *output;
    gchar *errors;
    GError *error;
} BusctlResult;

static void
fixture_busctl_done (GObject *process, GAsyncResult *result, BusctlResult *output)
{
    g_assert_true (g_subprocess_communicate_utf8_finish (G_SUBPROCESS (process), result,
        &output->output, &output->errors, &output->error));
    output->done = TRUE;
}

static void
test_api_real_busctl_json_schema_after_native_shutdown (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult shutdown = { 0 };
    BusctlResult output = { 0 };
    g_autoptr(GSubprocess) process = NULL;
    g_autoptr(GError) error = NULL;
    g_autofree gchar *address = g_strdup_printf ("--address=%s", g_test_dbus_get_bus_address (private_bus));
    gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;
    const gchar *destination = g_getenv ("PECM30_TEST_DBUS_STATUS_OUTPUT");

    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_wait (&shutdown);
    g_assert_no_error (shutdown.error);
    process = g_subprocess_new (G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_PIPE,
        &error, "busctl", address, "--json=short", "--timeout=2s", "call",
        g_dbus_connection_get_unique_name (fixture.server), "/org/freedesktop/ModemManager1/Modem/0",
        ims_dbus_interface, "GetStatus", NULL);
    g_assert_no_error (error);
    g_subprocess_communicate_utf8_async (process, NULL, NULL, (GAsyncReadyCallback) fixture_busctl_done, &output);
    while (!output.done && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_true (output.done);
    g_assert_no_error (output.error);
    g_assert_true (g_subprocess_get_successful (process));
    g_assert_nonnull (strstr (output.output, "shutdown-requested"));
    g_assert_nonnull (strstr (output.output, "api-generation"));
    if (destination) {
        g_assert_true (g_file_set_contents (destination, output.output, -1, &error));
        g_assert_no_error (error);
    }
    g_free (output.output);
    g_free (output.errors);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_shutdown_refuses_unowned_notification_intent (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult shutdown = { 0 };

    environment.lease_record = TRUE;
    environment.lease_binding = environment.binding;
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_wait (&shutdown);
    g_assert_nonnull (shutdown.error);
    g_assert_nonnull (strstr (shutdown.error->message, "unowned"));
    g_assert_true (ims_dbus_get (fixture.modem)->quiescing);
    g_assert_true (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 0);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_shutdown_during_first_read_does_not_claim_subscription_off (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult shutdown = { 0 };
    g_autoptr(GVariant) status = NULL;
    g_autoptr(GVariant) bearer = NULL;
    gboolean attempted = TRUE;
    gboolean uncertain = FALSE;

    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &activation);
    api_commands (1);
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_authorizations (2);
    g_assert_cmpuint (environment.commands, ==, 1);
    reply (prerequisite_responses[0]);
    api_wait (&activation);
    api_wait (&shutdown);
    g_assert_nonnull (activation.error);
    g_assert_no_error (shutdown.error);
    g_assert_cmpuint (ims_control_get (fixture.modem)->mode, ==, IMS_CONTROL_STOPPED);
    g_variant_get (shutdown.response, "(@a{sv})", &status);
    bearer = g_variant_lookup_value (status, "bearer-control", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (bearer, "subscription-attempted", "b", &attempted));
    g_assert_false (attempted);
    g_assert_true (g_variant_lookup (bearer, "notification-mode-uncertain", "b", &uncertain));
    g_assert_true (uncertain);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    api_result_clear (&activation);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_post_registration_reject_cleanup_uses_native_lock_and_generation (void)
{
    for (guint outcome = 0; outcome < 3; outcome++) {
        ApiFixture fixture = api_fixture ();
        ApiResult activation = { 0 };
        ApiResult shutdown = { 0 };
        guint before;

        api_configure_pending (&fixture, &activation);
        receive (fixture.modem, 2, "+CIREGU: 1,5");
        api_wait (&activation);
        g_assert_no_error (activation.error);
        g_assert_false (api_environment.locked);
        api_environment.locked = TRUE;
        api_environment.current_id = 1000;
        before = environment.commands;
        receive (fixture.modem, 2, "+EIMSPDN: \"reject\",38,\"ims\"");
        receive (fixture.modem, 2, "+EIMSPDN: \"reject\",38,\"ims\"");
        g_assert_true (ims_dbus_get (fixture.modem)->cleanup_pending);
        g_assert_cmpuint (g_queue_get_length (&api_environment.locks), ==, 1);
        g_assert_cmpuint (environment.commands, ==, before);
        if (outcome == 1) {
            api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
            api_authorizations (2);
            g_assert_cmpuint (g_queue_get_length (&api_environment.locks), ==, 2);
        } else if (outcome == 2) {
            pecm30_ims_dispose (fixture.modem);
            pecm30_ims_setup (fixture.modem);
        }
        mm_base_modem_operation_unlock (fixture.modem, 1000);
        if (outcome < 2) {
            api_commands (before + 1);
            control_finish_stop (fixture.modem, TRUE);
            if (outcome == 1) {
                api_wait (&shutdown);
                g_assert_no_error (shutdown.error);
            }
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_false (environment.configuration_record);
            g_assert_false (environment.lease_record);
        } else {
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_cmpuint (environment.commands, ==, before);
            g_assert_true (environment.configuration_record);
            g_assert_true (environment.lease_record);
        }
        g_assert_false (ims_dbus_get (fixture.modem)->cleanup_pending);
        g_assert_false (api_environment.locked);
        api_result_clear (&activation);
        api_result_clear (&shutdown);
        api_fixture_end (&fixture);
    }
}

static void
api_recreate_orphan (ApiFixture *fixture)
{
    ApiResult activation = { 0 };

    api_configure_pending (fixture, &activation);
    receive (fixture->modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_result_clear (&activation);
    pecm30_ims_dispose (fixture->modem);
    pecm30_ims_setup (fixture->modem);
}

static void
test_api_recovery_is_authorized_and_shutdown_joins_the_same_proof (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult denied = { 0 };
    ApiResult recovery = { 0 };
    ApiResult shutdown = { 0 };
    guint before;

    api_recreate_orphan (&fixture);
    before = environment.commands;
    api_environment.authorize = FALSE;
    api_call (&fixture, "Recover", NULL, &denied);
    api_wait (&denied);
    g_assert_nonnull (denied.error);
    g_assert_cmpuint (environment.commands, ==, before);
    api_environment.authorize = TRUE;
    ((FixtureModem *) fixture.modem)->state = MM_MODEM_STATE_ENABLED;
    api_call (&fixture, "Recover", NULL, &recovery);
    api_commands (before + 1);
    api_call (&fixture, "PrepareShutdown", NULL, &shutdown);
    api_authorizations (4);
    g_assert_cmpuint (api_environment.lock_calls, ==, 2);
    g_assert_true (ims_dbus_get (fixture.modem)->quiescing);
    reply ("+CIREG: 2,1,5");
    control_finish_stop (fixture.modem, FALSE);
    api_wait (&recovery);
    api_wait (&shutdown);
    g_assert_no_error (recovery.error);
    g_assert_no_error (shutdown.error);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 2);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    api_result_clear (&denied);
    api_result_clear (&recovery);
    api_result_clear (&shutdown);
    api_fixture_end (&fixture);
}

static void
test_api_recovery_does_not_cancel_or_adopt_a_live_start (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult activation = { 0 };
    ApiResult recovery = { 0 };
    guint before;

    api_configure_pending (&fixture, &activation);
    before = environment.commands;
    api_call (&fixture, "Recover", NULL, &recovery);
    api_wait (&recovery);
    g_assert_nonnull (recovery.error);
    g_assert_false (activation.done);
    g_assert_cmpuint (environment.commands, ==, before);
    receive (fixture.modem, 2, "+CIREGU: 1,5");
    api_wait (&activation);
    g_assert_no_error (activation.error);
    api_stop_registered (&fixture);
    api_result_clear (&activation);
    api_result_clear (&recovery);
    api_fixture_end (&fixture);
}

static void
test_api_recovery_waiting_for_native_lock_cannot_touch_a_replacement (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult recovery = { 0 };
    guint before;

    api_recreate_orphan (&fixture);
    before = environment.commands;
    api_environment.locked = TRUE;
    api_environment.current_id = 1000;
    api_call (&fixture, "Recover", NULL, &recovery);
    api_authorizations (2);
    pecm30_ims_dispose (fixture.modem);
    pecm30_ims_setup (fixture.modem);
    mm_base_modem_operation_unlock (fixture.modem, 1000);
    api_wait (&recovery);
    g_assert_nonnull (recovery.error);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    api_result_clear (&recovery);
    api_fixture_end (&fixture);
}

static void
test_api_recovery_uncertain_boundary_and_failed_read_never_report_cleanup (void)
{
    for (guint unknown = 0; unknown < 2; unknown++) {
        ApiFixture fixture = api_fixture ();
        ApiResult recovery = { 0 };
        guint before;

        api_recreate_orphan (&fixture);
        before = environment.commands;
        if (unknown)
            environment.notification_busy = TRUE;
        api_call (&fixture, "Recover", NULL, &recovery);
        if (!unknown) {
            api_commands (before + 1);
            reply (NULL);
        }
        api_wait (&recovery);
        g_assert_nonnull (recovery.error);
        g_assert_cmpuint (environment.commands, ==, before + !unknown);
        g_assert_true (environment.configuration_record);
        g_assert_true (environment.lease_record);
        g_assert_false (api_environment.locked);
        api_result_clear (&recovery);
        api_fixture_end (&fixture);
    }
}

static void
test_api_configuration_query_is_authorized_serialized_and_once (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult inspection = { 0 };
    ApiResult blocked = { 0 };

    api_environment.authorize = FALSE;
    api_call (&fixture, "InspectConfiguration", NULL, &inspection);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&inspection);
    inspection = (ApiResult) { 0 };
    api_environment.authorize = TRUE;
    api_call (&fixture, "InspectConfiguration", NULL, &inspection);
    api_commands (1);
    g_assert_true (api_environment.locked);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, 0), ==, "+ECFGGET=\"report_eimsreginfo_urc\"");
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &blocked);
    api_wait (&blocked);
    g_assert_nonnull (blocked.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    reply ("+ECFGGET:\"report_eimsreginfo_urc\",\"1\"");
    api_wait (&inspection);
    g_assert_no_error (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    g_assert_true (ims_get (fixture.modem)->configuration_known);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_false (status_boolean (fixture.modem, "registered"));
    api_result_clear (&inspection);
    inspection = (ApiResult) { 0 };
    api_call (&fixture, "InspectConfiguration", NULL, &inspection);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (environment.commands, ==, 1);
    api_result_clear (&inspection);
    api_result_clear (&blocked);
    api_fixture_end (&fixture);
}

static void
test_api_configuration_failure_retains_faulted_leases_and_unlocks (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        ApiFixture fixture = api_fixture ();
        ApiResult inspection = { 0 };

        environment.configuration_record = environment.lease_record = TRUE;
        ims_control_get (fixture.modem)->mode = IMS_CONTROL_FAULTED;
        api_call (&fixture, "InspectConfiguration", NULL, &inspection);
        api_commands (1);
        reply (failure ? "+ECFGGET:\"other_key\",\"1\"" : NULL);
        api_wait (&inspection);
        g_assert_nonnull (inspection.error);
        g_assert_false (api_environment.locked);
        g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
        g_assert_true (environment.configuration_record);
        g_assert_true (environment.lease_record);
        g_assert_cmpint (ims_control_get (fixture.modem)->mode, ==, IMS_CONTROL_FAULTED);
        g_assert_false (ims_get (fixture.modem)->configuration_known);
        g_assert_cmpuint (environment.commands, ==, 1);
        api_result_clear (&inspection);
        api_fixture_end (&fixture);
    }
}

static void
test_api_sms_policy_is_authorized_and_waits_for_its_async_value (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult inspection = { 0 };
    ApiResult blocked = { 0 };

    api_environment.authorize = FALSE;
    api_call (&fixture, "InspectSmsPolicy", NULL, &inspection);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (api_environment.lock_calls, ==, 0);
    api_result_clear (&inspection);
    inspection = (ApiResult) { 0 };
    api_environment.authorize = TRUE;
    api_call (&fixture, "InspectSmsPolicy", NULL, &inspection);
    api_commands (1);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, 0), ==, "+EPVSGET=\"ipol_ims_no_voice_sup_sms_enable\"");
    reply ("");
    receive (fixture.modem, 2, "+EPVSGET: \"sms_over_ip\",\"1\"");
    g_assert_true (api_environment.locked);
    g_assert_false (inspection.done);
    g_assert_false (ims_get (fixture.modem)->sms_policy.known);
    api_call (&fixture, "Start", g_variant_new ("(s)", "sms"), &blocked);
    api_wait (&blocked);
    g_assert_nonnull (blocked.error);
    receive (fixture.modem, 1, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"0\"");
    api_wait (&inspection);
    g_assert_no_error (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    g_assert_true (ims_get (fixture.modem)->sms_policy.known);
    g_assert_false (ims_get (fixture.modem)->sms_policy.enabled);
    g_assert_false (ims_get (fixture.modem)->provisioning.known);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_false (status_boolean (fixture.modem, "registered"));
    g_assert_cmpuint (environment.commands, ==, 1);
    api_result_clear (&inspection);
    api_result_clear (&blocked);
    api_fixture_end (&fixture);
}

static void
test_api_sms_policy_missing_value_times_out_without_unlocking_early_or_recovery (void)
{
    ApiFixture fixture = api_fixture ();
    ApiResult inspection = { 0 };
    guint deadline;

    environment.configuration_record = environment.lease_record = TRUE;
    ims_control_get (fixture.modem)->mode = IMS_CONTROL_FAULTED;
    api_call (&fixture, "InspectSmsPolicy", NULL, &inspection);
    api_commands (1);
    reply ("");
    g_assert_true (api_environment.locked);
    deadline = ims_get (fixture.modem)->sms_policy.deadline;
    g_source_remove (deadline);
    ims_provisioning_timeout (ims_get (fixture.modem)->sms_policy.task);
    api_wait (&inspection);
    g_assert_nonnull (inspection.error);
    g_assert_false (api_environment.locked);
    g_assert_cmpuint (api_environment.unlock_calls, ==, 1);
    g_assert_false (ims_get (fixture.modem)->sms_policy.known);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    g_assert_cmpint (ims_control_get (fixture.modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_cmpuint (environment.commands, ==, 1);
    api_result_clear (&inspection);
    api_fixture_end (&fixture);
}

int
main (int argc, char **argv)
{
    gint result;

    g_test_init (&argc, &argv, NULL);
    private_bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (private_bus);
    g_test_add_func ("/pecm30/ims-api/modem-property", test_ims_property);
    g_test_add_func ("/pecm30/ims-api/readonly-sms-policy", test_api_sms_policy_is_authorized_and_waits_for_its_async_value);
    g_test_add_func ("/pecm30/ims-api/sms-policy-timeout-not-recovery", test_api_sms_policy_missing_value_times_out_without_unlocking_early_or_recovery);
    g_test_add_func ("/pecm30/ims-api/readonly-configuration", test_api_configuration_query_is_authorized_serialized_and_once);
    g_test_add_func ("/pecm30/ims-api/configuration-failure-not-recovery", test_api_configuration_failure_retains_faulted_leases_and_unlocks);
    g_test_add_func ("/pecm30/ims-api/passive-export", test_api_status_is_exported_and_never_touches_hardware);
    g_test_add_func ("/pecm30/ims-api/eregrt-passive", test_api_eregrt_is_not_a_registration_deadline_or_success);
    g_test_add_func ("/pecm30/ims-api/stop-conflict-terminal", test_api_stop_contradiction_waits_for_last_inflight_terminal);
    g_test_add_func ("/pecm30/ims-api/authorization-and-profile", test_api_denied_requests_and_bad_profiles_never_acquire_the_modem);
    g_test_add_func ("/pecm30/ims-api/start-and-stop", test_api_start_registration_and_stop_use_real_controller_callbacks);
    g_test_add_func ("/pecm30/ims-api/bearer-terminals", test_api_start_waits_for_bearer_terminals);
    g_test_add_func ("/pecm30/ims-api/selection-history", test_api_selection_history);
    g_test_add_func ("/pecm30/ims-api/submission-fence", test_api_submission_fence);
    g_test_add_func ("/pecm30/ims-api/delayed-registration", test_api_delayed_registration_keeps_lock_through_readback);
    g_test_add_func ("/pecm30/ims-api/stop-cancels-start", test_api_authorized_stop_cancels_a_start_without_deadlocking_the_lock);
    g_test_add_func ("/pecm30/ims-api/denied-stop-cannot-cancel", test_api_denied_stop_cannot_cancel_an_authorized_start);
    g_test_add_func ("/pecm30/ims-api/stop-before-start-authorization", test_api_stop_wins_before_the_start_authorization_arrives);
    g_test_add_func ("/pecm30/ims-api/stop-before-lock", test_api_queued_start_is_cancelled_before_the_native_lock_is_granted);
    g_test_add_func ("/pecm30/ims-api/replaced-owner", test_api_object_replacement_during_authorization_or_lock_wait);
    g_test_add_func ("/pecm30/ims-api/state-gate", test_api_state_is_rechecked_after_authorization_and_lock);
    g_test_add_func ("/pecm30/ims-api/read-only-refresh", test_api_refresh_is_authorized_serialized_and_not_an_activation);
    g_test_add_func ("/pecm30/ims-api/read-only-provisioning", test_api_provisioning_is_authorized_and_waits_for_value_before_unlock);
    g_test_add_func ("/pecm30/ims-api/stop-during-readonly-readiness", test_api_stop_during_readiness_keeps_lock_until_readonly_callback);
    g_test_add_func ("/pecm30/ims-api/readonly-transport-inspection", test_api_readonly_transport_is_authorized_and_never_activates);
    g_test_add_func ("/pecm30/ims-api/request-bound", test_api_request_queue_is_bounded_without_blocking_cached_status);
    g_test_add_func ("/pecm30/ims-api/queued-completion-stop-race", test_api_group_retains_lock_when_start_completion_was_already_queued);
    g_test_add_func ("/pecm30/ims-api/cleanup-failure-not-cancellation-success", test_api_failed_cleanup_is_not_hidden_as_a_successful_cancellation);
    g_test_add_func ("/pecm30/ims-api/denied-shutdown", test_api_denied_shutdown_cannot_fence_or_cancel);
    g_test_add_func ("/pecm30/ims-api/shutdown-reserved-slot-and-fence", test_api_shutdown_reserved_slot_fences_pending_and_future_starts);
    g_test_add_func ("/pecm30/ims-api/shutdown-inspection-fence", test_api_shutdown_fences_inspections);
    g_test_add_func ("/pecm30/ims-api/coalesced-shutdown-lifecycles", test_api_coalesced_shutdown_waiters_share_proof_and_keep_the_lock);
    g_test_add_func ("/pecm30/ims-api/real-busctl-schema", test_api_real_busctl_json_schema_after_native_shutdown);
    g_test_add_func ("/pecm30/ims-api/orphan-notification-prevents-shutdown", test_api_shutdown_refuses_unowned_notification_intent);
    g_test_add_func ("/pecm30/ims-api/network-reject-cleanup-lock", test_api_post_registration_reject_cleanup_uses_native_lock_and_generation);
    g_test_add_func ("/pecm30/ims-api/shutdown-during-first-read", test_api_shutdown_during_first_read_does_not_claim_subscription_off);
    g_test_add_func ("/pecm30/ims-api/authorized-recovery-and-shutdown", test_api_recovery_is_authorized_and_shutdown_joins_the_same_proof);
    g_test_add_func ("/pecm30/ims-api/recovery-cannot-adopt-live-start", test_api_recovery_does_not_cancel_or_adopt_a_live_start);
    g_test_add_func ("/pecm30/ims-api/recovery-lock-owner-replacement", test_api_recovery_waiting_for_native_lock_cannot_touch_a_replacement);
    g_test_add_func ("/pecm30/ims-api/recovery-unknown-boundary-or-read", test_api_recovery_uncertain_boundary_and_failed_read_never_report_cleanup);
    g_test_add_func ("/pecm30/ims-api/eireg-cached-diagnostics", test_api_eireg_is_cached_diagnostics_not_registration_or_hardware_access);
    g_test_add_func ("/pecm30/ims-api/vops-cached-indication", test_api_vops_indication_is_passive_and_visible);
    result = g_test_run ();
    g_test_dbus_down (private_bus);
    g_object_unref (private_bus);
    return result;
}
