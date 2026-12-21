#include <gio/gio.h>
#include <libmm-glib.h>
#include <stdarg.h>
#include "pecm30-radio-recovery.h"

typedef GObject MMBaseModem;
typedef GObject MMIfaceModem3gpp;
typedef GObject MMIfaceModem;
typedef GObject MMPortSerialAt;
typedef GObject MMIfacePortAt;
typedef GObject MMBearerList;
G_DEFINE_AUTOPTR_CLEANUP_FUNC (MMBearerList, g_object_unref)

typedef struct {
    void (*register_in_network) (MMIfaceModem3gpp *, const gchar *, GCancellable *, GAsyncReadyCallback, gpointer);
    gboolean (*register_in_network_finish) (MMIfaceModem3gpp *, GAsyncResult *, GError **);
} MMIfaceModem3gppInterface;

typedef struct {
    void (*command) (MMIfaceModem *, const gchar *, guint, GAsyncReadyCallback, gpointer);
    const gchar *(*command_finish) (MMIfaceModem *, GAsyncResult *, GError **);
} MMIfaceModemInterface;

#define PECM30_RADIO_DATA "pecm30-radio-control-ports"
#define MM_IFACE_MODEM_BEARER_LIST "bearer-list"
#define MM_IFACE_MODEM_3GPP_DBUS_SKELETON "3gpp-skeleton"
#define MM_IFACE_MODEM_DBUS_SKELETON "modem-skeleton"
#define MM_BASE_MODEM(value) ((MMBaseModem *) (value))
#define MM_IFACE_MODEM_3GPP(value) ((MMIfaceModem3gpp *) (value))
#define MM_IFACE_PORT_AT(value) ((MMIfacePortAt *) (value))
#define mm_obj_info(...) ((void) 0)
#define mm_obj_warn(...) ((void) 0)

static struct {
    gboolean bearer, data_module, network_interface, missing_exceptions, has_exception;
    MMModem3gppRegistrationState registration;
    MMModemState state;
    MMModemPowerState power;
    gboolean missing_modem, missing_3gpp;
    gint64 now;
    GObject *network;
    guint commands, registrations;
    GCancellable *cancellable;
    MMBaseModem *pending_modem;
    GAsyncReadyCallback pending_callback;
    gpointer pending_task;
    const gchar *response;
    GError *at_error;
    gboolean completed, success;
    GError *error;
    const gchar *expected_command;
    guint expected_timeout;
    guint parent_commands;
} environment;

static void
test_object_get (GObject *object, const gchar *property, ...)
{
    va_list arguments;

    va_start (arguments, property);
    while (property) {
        GObject **destination = va_arg (arguments, GObject **);

        if (!g_strcmp0 (property, MM_IFACE_MODEM_BEARER_LIST))
            *destination = environment.bearer ? g_object_new (G_TYPE_OBJECT, NULL) : NULL;
        else if (!g_strcmp0 (property, MM_IFACE_MODEM_3GPP_DBUS_SKELETON) && !environment.missing_3gpp) {
            *destination = G_OBJECT (mm_gdbus_modem3gpp_skeleton_new ());
            mm_gdbus_modem3gpp_set_registration_state (MM_GDBUS_MODEM3GPP (*destination), environment.registration);
        }
        else if (!g_strcmp0 (property, MM_IFACE_MODEM_DBUS_SKELETON) && !environment.missing_modem) {
            *destination = G_OBJECT (mm_gdbus_modem_skeleton_new ());
            mm_gdbus_modem_set_state (MM_GDBUS_MODEM (*destination), environment.state);
            mm_gdbus_modem_set_power_state (MM_GDBUS_MODEM (*destination), environment.power);
        }
        else if (environment.missing_modem || environment.missing_3gpp)
            *destination = NULL;
        else
            g_assert_not_reached ();
        property = va_arg (arguments, const gchar *);
    }
    va_end (arguments);
}

static gchar **
mm_bearer_list_get_paths (MMBearerList *bearers)
{
    gchar **paths = g_new0 (gchar *, 2);

    paths[0] = g_strdup ("/unexpected/bearer");
    return paths;
}

static gboolean
test_file_test (const gchar *path, GFileTest flags)
{
    if (!g_strcmp0 (path, "/sys/module/pecm30_dpmaif"))
        return environment.data_module;
    g_assert_cmpstr (path, ==, "/sys/class/net/ccmni0");
    return environment.network_interface;
}

static gboolean
test_get_contents (const gchar *path, gchar **contents, gsize *length, GError **error)
{
    g_assert_cmpstr (path, ==, "/sys/module/pecm30_md_loader/parameters/md_exceptions");
    if (environment.missing_exceptions)
        return FALSE;
    *contents = g_strdup (environment.has_exception ? "1\n" : "0\n");
    return TRUE;
}

static gint64 test_monotonic_time (void) { return environment.now; }

static void
mm_base_modem_at_command_full (MMBaseModem *modem, MMIfacePortAt *port, const gchar *command,
                               guint timeout, gboolean cached, gboolean raw, GCancellable *cancellable,
                               GAsyncReadyCallback callback, gpointer user_data)
{
    g_assert_true (port == environment.network);
    g_assert_cmpstr (command, ==, environment.expected_command ? environment.expected_command : "+EOPS=0");
    g_assert_cmpuint (timeout, ==, environment.expected_timeout ? environment.expected_timeout : 60);
    g_assert_false (cached);
    g_assert_false (raw);
    g_assert_null (environment.pending_task);
    environment.commands++;
    environment.cancellable = cancellable;
    environment.pending_modem = modem;
    environment.pending_callback = callback;
    environment.pending_task = user_data;
}

static const gchar *
mm_base_modem_at_command_full_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    if (environment.at_error)
        *error = g_error_copy (environment.at_error);
    return environment.response;
}

static gboolean
mm_iface_modem_3gpp_register_in_network_finish (MMIfaceModem3gpp *modem, GAsyncResult *result, GError **error)
{
    return TRUE;
}

static void
mm_iface_modem_3gpp_register_in_network (MMIfaceModem3gpp *modem, const gchar *operator_id,
                                        gboolean force, guint timeout,
                                        GAsyncReadyCallback callback, gpointer user_data)
{
    g_assert_null (operator_id);
    g_assert_true (force);
    g_assert_cmpuint (timeout, ==, 90);
    environment.registrations++;
    callback (modem, NULL, user_data);
}

#define g_object_get test_object_get
#define g_file_test test_file_test
#define g_file_get_contents test_get_contents
#define g_get_monotonic_time test_monotonic_time
#include "radio-actual.inc"

static void
command_completed (GObject *modem, GAsyncResult *result, gpointer user_data)
{
    const gchar *response = native_network_command_finish (modem, result, &environment.error);

    environment.success = response != NULL;
    if (response)
        g_assert_cmpstr (response, ==, environment.response);
    environment.completed = TRUE;
}

static void
parent_command (MMIfaceModem *modem, const gchar *command, guint timeout,
                GAsyncReadyCallback callback, gpointer user_data)
{
    environment.parent_commands++;
    callback (modem, NULL, user_data);
}

static const gchar *parent_finish (MMIfaceModem *modem, GAsyncResult *result, GError **error)
{
    return environment.response;
}

static void
completed (GObject *modem, GAsyncResult *result, gpointer user_data)
{
    environment.success = register_in_network_finish (modem, result, &environment.error);
    environment.completed = TRUE;
}

static void
drain (void)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
reply (void)
{
    GAsyncReadyCallback callback = environment.pending_callback;
    gpointer task = environment.pending_task;

    environment.pending_task = NULL;
    callback (environment.pending_modem, NULL, task);
    drain ();
}

static void
test_registration (void)
{
    for (guint scenario = 0; scenario < 11; scenario++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();
        Pecm30Radio ports = { .network = network };
        MMIfaceModem3gppInterface interface = {};

        environment = (typeof (environment)) { .network = network, .response = "OK" };
        if (scenario != 1)
            g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
        if (scenario == 2)
            ports.changing = TRUE;
        environment.bearer = scenario == 3;
        environment.data_module = scenario == 4;
        environment.network_interface = scenario == 5;
        if (scenario == 6)
            g_cancellable_cancel (cancellable);
        pecm30_radio_3gpp_iface_init (&interface);
        interface.register_in_network (modem, scenario == 7 ? "46000" : NULL, cancellable, completed, NULL);
        if (scenario >= 1 && scenario <= 7) {
            drain ();
            g_assert_true (environment.completed);
            g_assert_false (environment.success);
            g_assert_nonnull (environment.error);
            g_assert_cmpuint (environment.commands, ==, 0);
        } else {
            g_assert_true (ports.changing);
            g_assert_true (environment.cancellable == cancellable);
            g_assert_false (environment.completed);
            if (scenario == 8) {
                environment.response = NULL;
                environment.at_error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "AT timeout");
            } else if (scenario == 9)
                environment.response = NULL;
            else if (scenario == 10)
                g_cancellable_cancel (cancellable);
            reply ();
            g_assert_false (ports.changing);
            g_assert_true (environment.completed);
            g_assert_cmpuint (environment.commands, ==, 1);
            g_assert_cmpint (environment.success, ==, scenario == 0);
        }
        g_clear_error (&environment.error);
        g_clear_error (&environment.at_error);
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
    }
}

static void
test_policy (void)
{
    Pecm30RadioRecovery policy = {};
    gint64 second = G_USEC_PER_SEC;

    g_assert_false (pecm30_radio_recovery_step (&policy, second, FALSE, TRUE, TRUE));
    g_assert_false (pecm30_radio_recovery_step (&policy, 180 * second, FALSE, TRUE, TRUE));
    g_assert_true (pecm30_radio_recovery_step (&policy, 181 * second, FALSE, TRUE, TRUE));
    g_assert_false (pecm30_radio_recovery_step (&policy, 540 * second, FALSE, TRUE, TRUE));
    g_assert_true (pecm30_radio_recovery_step (&policy, 541 * second, FALSE, TRUE, TRUE));
    g_assert_false (pecm30_radio_recovery_step (&policy, 1260 * second, FALSE, TRUE, TRUE));
    g_assert_true (pecm30_radio_recovery_step (&policy, 1261 * second, FALSE, TRUE, TRUE));
    g_assert_false (pecm30_radio_recovery_step (&policy, 10000 * second, FALSE, TRUE, TRUE));
    g_assert_false (pecm30_radio_recovery_step (&policy, 10001 * second, TRUE, FALSE, TRUE));
    g_assert_cmpint (policy.lost_since, ==, 0);
    g_assert_cmpuint (policy.attempts, ==, 3);
    g_assert_false (pecm30_radio_recovery_step (&policy, 20000 * second, FALSE, TRUE, TRUE));
    for (guint scenario = 0; scenario < 3; scenario++) {
        policy = (Pecm30RadioRecovery) {};
        g_assert_false (pecm30_radio_recovery_step (&policy, second, FALSE, TRUE, TRUE));
        g_assert_false (pecm30_radio_recovery_step (&policy, 1000 * second, scenario == 0,
                                                  scenario != 1, scenario != 2));
        g_assert_cmpuint (policy.attempts, ==, 0);
        g_assert_cmpint (policy.lost_since, ==, 0);
        g_assert_false (pecm30_radio_recovery_step (&policy, 1001 * second, FALSE, TRUE, TRUE));
    }
}

static void
test_native_commands (void)
{
    const gchar *commands[] = { "+COPS=2", "+COPS?", "+CEREG?", "+CGATT?", "+EOPS=0", "AT" };
    MMIfaceModemInterface parent = { .command = parent_command, .command_finish = parent_finish };

    parent_modem_iface = &parent;
    for (guint scenario = 0; scenario < 11; scenario++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30Radio ports = { .network = network };
        const gchar *value = commands[scenario < 6 ? scenario : 0];
        g_autofree gchar *command = g_strdup_printf ("AT%s", value);

        environment = (typeof (environment)) { .network = network, .response = "OK",
            .expected_command = value, .expected_timeout = 30 };
        if (scenario != 6)
            g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
        ports.changing = scenario == 7;
        environment.bearer = scenario == 8;
        environment.data_module = scenario == 9;
        environment.network_interface = scenario == 10;
        native_network_command (modem, command, 30, command_completed, NULL);
        if (scenario < 5) {
            g_assert_cmpint (ports.changing, ==, scenario == 0 || scenario == 4);
            reply ();
            g_assert_true (environment.success);
            g_assert_false (ports.changing);
        } else if (scenario == 5) {
            drain ();
            g_assert_true (environment.success);
            g_assert_cmpuint (environment.parent_commands, ==, 1);
            g_assert_cmpuint (environment.commands, ==, 0);
        } else {
            drain ();
            g_assert_false (environment.success);
            g_assert_nonnull (environment.error);
            g_assert_cmpuint (environment.commands, ==, 0);
        }
        g_assert_true (environment.completed);
        g_clear_error (&environment.error);
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
    }
    parent_modem_iface = NULL;
}

static void
test_recovery_guards (void)
{
    for (guint scenario = 0; scenario < 16; scenario++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30Radio ports = { .network = network };
        gboolean allowed = scenario == 0 || scenario == 9 || scenario == 14;

        g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
        environment = (typeof (environment)) { .now = G_USEC_PER_SEC,
            .registration = MM_MODEM_3GPP_REGISTRATION_STATE_SEARCHING,
            .state = MM_MODEM_STATE_ENABLED, .power = MM_MODEM_POWER_STATE_ON,
            .network = network, .response = "+COPS: 0", .expected_command = "+COPS?", .expected_timeout = 5 };
        environment.bearer = scenario == 1;
        environment.data_module = scenario == 2;
        environment.network_interface = scenario == 3;
        environment.missing_exceptions = scenario == 4;
        environment.has_exception = scenario == 5;
        ports.changing = scenario == 6;
        if (scenario == 7)
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_DENIED;
        if (scenario == 8)
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_HOME;
        if (scenario == 9)
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_UNKNOWN;
        if (scenario == 10)
            environment.state = MM_MODEM_STATE_DISABLED;
        if (scenario == 11)
            environment.power = MM_MODEM_POWER_STATE_LOW;
        environment.missing_modem = scenario == 12;
        environment.missing_3gpp = scenario == 13;
        if (scenario == 14)
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_IDLE;
        if (scenario == 15)
            environment.state = MM_MODEM_STATE_DISABLING;
        pecm30_radio_recovery_check (modem);
        environment.now = 1000 * G_USEC_PER_SEC;
        pecm30_radio_recovery_check (modem);
        g_assert_cmpuint (environment.registrations, ==, 0);
        g_assert_cmpuint (environment.commands, ==, allowed);
        if (allowed) {
            g_assert_true (ports.recovery_probe_pending);
            g_assert_cmpuint (ports.recovery.attempts, ==, 0);
            pecm30_radio_recovery_check (modem);
            g_assert_cmpuint (environment.commands, ==, 1);
            reply ();
            g_assert_cmpuint (environment.registrations, ==, 1);
        }
        g_assert_false (ports.recovery_probe_pending);
        g_assert_false (ports.recovery_pending);
        if (allowed) {
            environment.now += G_USEC_PER_SEC;
            pecm30_radio_recovery_check (modem);
            g_assert_cmpuint (environment.registrations, ==, 1);
        }
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
    }
}

static void
test_recovery_selection_races (void)
{
    for (guint scenario = 0; scenario < 21; scenario++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30Radio ports = { .network = network };
        Pecm30Radio replacement = { .recovery_pending = TRUE, .recovery_probe_pending = TRUE };

        environment = (typeof (environment)) { .now = G_USEC_PER_SEC,
            .registration = MM_MODEM_3GPP_REGISTRATION_STATE_UNKNOWN,
            .state = MM_MODEM_STATE_ENABLED, .power = MM_MODEM_POWER_STATE_ON,
            .network = network, .response = "+COPS: 0,0,\"China Mobile\",11",
            .expected_command = "+COPS?", .expected_timeout = 5 };
        g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
        pecm30_radio_recovery_check (modem);
        environment.now = 181 * G_USEC_PER_SEC;
        pecm30_radio_recovery_check (modem);
        g_assert_true (ports.recovery_probe_pending);
        g_assert_cmpuint (ports.recovery.attempts, ==, 0);
        if (scenario == 0)
            environment.response = "+COPS: 2";
        if (scenario == 1)
            environment.response = "+COPS: 1,2,\"46000\",7";
        if (scenario == 2)
            environment.response = "+COPS: 4,2,\"46000\",7";
        if (scenario == 3)
            environment.response = "+COPS: 0junk";
        if (scenario == 4)
            environment.at_error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "COPS query timed out");
        if (scenario == 5)
            environment.response = NULL;
        environment.bearer = scenario == 6;
        environment.data_module = scenario == 7;
        environment.network_interface = scenario == 8;
        if (scenario == 9)
            environment.state = MM_MODEM_STATE_DISABLED;
        if (scenario == 10)
            environment.power = MM_MODEM_POWER_STATE_LOW;
        if (scenario == 11) {
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_HOME;
            environment.state = MM_MODEM_STATE_REGISTERED;
        }
        if (scenario == 12)
            g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
        if (scenario == 13)
            g_object_set_data (modem, PECM30_RADIO_DATA, &replacement);
        if (scenario == 14)
            environment.now += 16 * G_USEC_PER_SEC;
        if (scenario == 15)
            environment.now = G_USEC_PER_SEC;
        ports.changing = scenario == 16;
        if (scenario == 17)
            environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_DENIED;
        environment.has_exception = scenario == 18;
        environment.missing_exceptions = scenario == 19;
        reply ();
        g_assert_cmpuint (environment.registrations, ==, scenario == 20);
        g_assert_cmpuint (ports.recovery.attempts, ==, scenario == 20);
        g_assert_true (replacement.recovery_pending);
        g_assert_true (replacement.recovery_probe_pending);
        if (scenario != 12 && scenario != 13)
            g_assert_false (ports.recovery_probe_pending);
        g_clear_error (&environment.at_error);
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
    }
}

static void
test_recovery_operator_intent (void)
{
    const gchar *automatic[] = { "+COPS: 0", "\r\n+COPS: 0\r\n", "+COPS: 0,2,\"46000\",7",
        "+COPS: 0,0,\"China Mobile\",11", "+COPS: 0,2,46000,7", "+COPS: 0,0,\"\"" };
    const gchar *other[] = { NULL, "", "+COPS: 2", "+COPS: 1,2,\"46000\",7",
        "+COPS: 4,2,\"46000\",7", "+COPS: 00", "+COPS: 0junk", "+COPS: 0\r\nOK",
        "+COPS: 0\r\n+COPS: 2", "+COPS: 0,2,\"46000", "+COPS: 0,9,\"46000\",7" };

    for (guint index = 0; index < G_N_ELEMENTS (automatic); index++)
        g_assert_true (pecm30_radio_recovery_automatic (automatic[index]));
    for (guint index = 0; index < G_N_ELEMENTS (other); index++)
        g_assert_false (pecm30_radio_recovery_automatic (other[index]));
}

static void
test_recovery_probe_serialization (void)
{
    g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    Pecm30Radio ports = { .network = network, .recovery_probe_pending = TRUE };

    g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
    environment = (typeof (environment)) { .network = network, .response = "OK" };
    register_in_network (modem, NULL, cancellable, completed, NULL);
    drain ();
    g_assert_true (environment.completed);
    g_assert_false (environment.success);
    g_assert_error (environment.error, MM_CORE_ERROR, MM_CORE_ERROR_IN_PROGRESS);
    g_clear_error (&environment.error);
    for (guint index = 0; index < 2; index++) {
        environment.completed = FALSE;
        native_network_command (modem, index == 0 ? "AT+COPS=2" : "AT+EOPS=0", 30, command_completed, NULL);
        drain ();
        g_assert_true (environment.completed);
        g_assert_false (environment.success);
        g_assert_error (environment.error, MM_CORE_ERROR, MM_CORE_ERROR_IN_PROGRESS);
        g_clear_error (&environment.error);
    }
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_true (ports.recovery_probe_pending);
    g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/radio/actual-registration", test_registration);
    g_test_add_func ("/radio/bounded-policy", test_policy);
    g_test_add_func ("/radio/actual-recovery-guards", test_recovery_guards);
    g_test_add_func ("/radio/actual-native-debug-command-route", test_native_commands);
    g_test_add_func ("/radio/actual-recovery-selection-races", test_recovery_selection_races);
    g_test_add_func ("/radio/recovery-operator-intent", test_recovery_operator_intent);
    g_test_add_func ("/radio/actual-recovery-probe-serialization", test_recovery_probe_serialization);
    return g_test_run ();
}
