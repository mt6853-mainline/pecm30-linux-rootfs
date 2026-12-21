#include <gio/gio.h>
#include "pecm30-ims-protocol.h"
#include "pecm30-apn-protocol.h"
#ifdef PECM30_TEST_IMS_REAL_LEASE
#include "pecm30-ims-control-lease.h"
#include "pecm30-ims-notify-lease.h"
#endif

typedef GObject MMBaseModem;
typedef GObject MMPort;
typedef GObject MMPortSerialAt;
typedef GObject MMIfaceModem3gpp;
typedef struct {
    void (*disable) (MMBaseModem *, GCancellable *, GAsyncReadyCallback, gpointer);
    gboolean (*disable_finish) (MMBaseModem *, GAsyncResult *, GError **);
} MMBaseModemClass;
typedef void (*MMPortSerialAtUnsolicitedMsgFn) (MMPortSerialAt *, GMatchInfo *, MMBaseModem *);

#define MM_IS_PORT_SERIAL_AT(object) G_IS_OBJECT (object)
#define MM_PORT_SERIAL_AT(object) ((MMPortSerialAt *) (object))
#define MM_IFACE_PORT_AT(object) ((GObject *) (object))
#define MM_BASE_MODEM(object) ((MMBaseModem *) (object))
#define MM_IFACE_MODEM_3GPP(object) ((MMIfaceModem3gpp *) (object))
#define MM_MOBILE_EQUIPMENT_ERROR (g_quark_from_static_string ("synthetic-mobile-error"))
#define MM_MESSAGE_ERROR (g_quark_from_static_string ("synthetic-message-error"))
#define mm_obj_warn(...) ((void) 0)

static struct {
    GObject *ports[6];
    GRegex *regex[6];
    MMPortSerialAtUnsolicitedMsgFn handlers[6];
    GTask *command[3];
    GAsyncReadyCallback callback[3];
    gpointer user_data[3];
    GPtrArray *wire;
    guint commands;
    gboolean completed;
    gboolean updated;
    GError *error;
    gboolean lease_record;
    gboolean lease_locked;
    gboolean lease_valid;
    const gchar *binding;
    const gchar *lease_binding;
    gboolean configuration_record;
    gboolean configuration_locked;
    gboolean configuration_valid;
    const gchar *configuration_binding;
    guint parent_shutdowns;
    gboolean sms_submit_active;
    gchar notification_transaction[37];
    gchar configuration_transaction[37];
    guint configuration_original;
    gboolean notification_busy;
    gboolean configuration_busy;
    gboolean change_generation_at_notification_claim;
    gboolean transport_ready;
    gboolean apn_uncertain;
    gboolean apn_fail;
    gboolean apn_hold;
    gboolean apn_other_busy;
    guint apn_preparations;
    GTask *apn_task;
} environment;

static const gchar *port_names[] = { "gsmtty1", "gsmtty2", "gsmtty5", "gsmtty45", "gsmtty44", "gsmtty58" };

#define mm_base_modem_peek_port_primary(modem) (environment.ports[0])
#define mm_base_modem_peek_port_secondary(modem) (environment.ports[3])
#define mm_port_serial_at_enable_unsolicited_msg_handler(port, regex, enable) ((void) 0)

static MMPort *
mm_base_modem_peek_port (MMBaseModem *modem, const gchar *name)
{
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++)
        if (g_str_equal (name, port_names[index]))
            return environment.ports[index];
    return NULL;
}

static void
mm_port_serial_at_add_unsolicited_msg_handler (MMPortSerialAt *port, GRegex *regex,
    MMPortSerialAtUnsolicitedMsgFn callback, gpointer user_data, GDestroyNotify destroy)
{
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        if (port != environment.ports[index])
            continue;
        g_clear_pointer (&environment.regex[index], g_regex_unref);
        environment.regex[index] = g_regex_ref (regex);
        environment.handlers[index] = callback;
        return;
    }
    g_assert_not_reached ();
}

static void
mm_base_modem_at_command_full (MMBaseModem *modem, GObject *port, const gchar *command, guint timeout,
    gboolean cached, gboolean raw, GCancellable *cancellable, GAsyncReadyCallback callback, gpointer user_data)
{
    guint slot = port == environment.ports[2] ? 0 : port == environment.ports[3] ? 2 : 1;

    g_assert_null (environment.command[slot]);
    if (slot == 0) {
        g_assert_true (g_str_equal (command, "+CIREG?") || g_str_equal (command, "+EMDVER?") ||
                       g_str_equal (command, "+EMULTIIMS?") || g_str_equal (command, "+CIREP?") ||
                       g_str_equal (command, "+EPVSGET=\"sms_over_ip\"") ||
                       g_str_equal (command, "+EPVSGET=\"ipol_ims_no_voice_sup_sms_enable\"") ||
                       g_str_equal (command, "+ECFGGET=\"report_eimsreginfo_urc\"") ||
                       g_str_has_prefix (command, "+CIREG=") || g_str_equal (command, "+EIMSRCS=0,0") ||
                       g_str_has_prefix (command, "+EIMSCFG="));
        if (strchr (command, '=') && !g_str_has_prefix (command, "+EPVSGET=") && !g_str_has_prefix (command, "+ECFGGET=")) {
#ifdef PECM30_TEST_IMS_REAL_LEASE
            g_assert_true (pecm30_ims_control_intent_pending (NULL));
#else
            g_assert_true (environment.configuration_record);
            g_assert_true (environment.configuration_locked);
#endif
        }
    }
    else if (slot == 2) {
        g_assert_true (environment.configuration_record && environment.lease_record);
        g_assert_true (environment.configuration_busy);
        g_assert_true (g_str_equal (command, "+EIFCONFIG=3") ||
                       g_regex_match_simple ("\\A\\+EIF=(100|900),\"ipadd\",2,\"20:01:0D:B8:00:53:00:01:(?:00:){7}01/64\",0\\z", command, G_REGEX_RAW, 0) ||
                       g_regex_match_simple ("\\A\\+EIF=(100|900),\"ip(add|del)\",2,\"FE:80:(?:00:){13}AF\"\\z", command, G_REGEX_RAW, 0) ||
                       g_regex_match_simple ("\\A\\+EIF=(100|900),\"ifst\",(\"up\",2|\"down\",0)\\z", command, G_REGEX_RAW, 0));
    } else if (port == environment.ports[0]) {
        g_assert_true (environment.configuration_record && environment.lease_record && environment.configuration_busy);
        g_assert_cmpstr (command, ==, "+EMDRSRA=1");
    } else {
        g_assert_true (port == environment.ports[5]);
        if (g_str_equal (command, "+EMDVER?")) {
            g_assert_false (environment.configuration_record);
            g_assert_false (environment.lease_record);
        } else {
            g_assert_true (g_str_has_prefix (command, "+EIMSPDN=") || g_str_has_prefix (command, "+EIMSPDIS="));
#ifdef PECM30_TEST_IMS_REAL_LEASE
            g_assert_true (pecm30_ims_notify_intent_pending (NULL));
#else
            g_assert_true (environment.lease_record);
            g_assert_true (environment.lease_locked);
#endif
        }
    }
    g_assert_cmpuint (timeout, ==, 5);
    g_assert_false (cached);
    g_assert_false (raw);
    g_assert_null (cancellable);
    environment.commands++;
    environment.command[slot] = g_task_new (modem, NULL, NULL, NULL);
    environment.callback[slot] = callback;
    environment.user_data[slot] = user_data;
    g_ptr_array_add (environment.wire, g_strdup (command));
}

static const gchar *
mm_base_modem_at_command_full_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    if (g_task_had_error (G_TASK (result))) {
        g_task_propagate_boolean (G_TASK (result), error);
        return NULL;
    }
    return g_task_get_task_data (G_TASK (result));
}

gboolean pecm30_ims_refresh_finish (MMBaseModem *, GAsyncResult *, GError **);

#ifndef PECM30_TEST_IMS_REAL_LEASE
typedef struct {
    gchar *binding;
    gboolean recorded;
    gchar *transaction;
    guint original;
    gboolean busy;
} Pecm30ImsNotifyLease;

static gchar *
pecm30_ims_notify_binding_load (GError **error)
{
    if (environment.change_generation_at_notification_claim)
        environment.binding = "changed-during-notification-claim";
    return g_strdup (environment.binding);
}

static Pecm30ImsNotifyLease *
pecm30_ims_notify_lease_open (const gchar *binding, guint target, GError **error)
{
    Pecm30ImsNotifyLease *lease;

    g_assert_cmpuint (target, ==, 1);
    if (environment.lease_locked || (environment.lease_record && g_strcmp0 (binding, environment.lease_binding))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_BUSY, "synthetic lease conflict");
        return NULL;
    }
    lease = g_new0 (Pecm30ImsNotifyLease, 1);
    lease->binding = g_strdup (binding);
    lease->recorded = environment.lease_record;
    if (lease->recorded && environment.notification_transaction[0])
        lease->transaction = g_strdup (environment.notification_transaction);
    environment.lease_locked = TRUE;
    lease->busy = environment.notification_busy;
    return lease;
}

static gboolean
pecm30_ims_notify_lease_existing (Pecm30ImsNotifyLease *lease)
{
    return lease->recorded;
}

static gboolean
pecm30_ims_notify_lease_validate (Pecm30ImsNotifyLease *lease, const gchar *binding, GError **error)
{
    if (!environment.lease_valid || !environment.lease_locked || g_strcmp0 (binding, lease->binding) ||
        lease->recorded != environment.lease_record || (lease->recorded &&
        (g_strcmp0 (lease->transaction, environment.notification_transaction[0] ? environment.notification_transaction : NULL) ||
         lease->busy != environment.notification_busy))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "synthetic lease identity changed");
        return FALSE;
    }
    return TRUE;
}

static gboolean
pecm30_ims_notify_lease_prepare (Pecm30ImsNotifyLease *lease, guint original, const gchar *transaction, GError **error)
{
    g_assert_false (lease->recorded);
    g_assert_cmpuint (original, ==, 0);
    g_assert_true (g_uuid_string_is_valid (transaction));
    lease->transaction = g_strdup (transaction);
    lease->original = original;
    return TRUE;
}

static gint
pecm30_ims_notify_lease_original (Pecm30ImsNotifyLease *lease)
{
    return lease->transaction ? (gint) lease->original : -1;
}

static const gchar *
pecm30_ims_notify_lease_transaction (Pecm30ImsNotifyLease *lease)
{
    return lease->transaction;
}

static gboolean
pecm30_ims_notify_lease_busy (Pecm30ImsNotifyLease *lease)
{
    return !lease->transaction || lease->busy;
}

static gboolean
pecm30_ims_notify_lease_mark_busy (Pecm30ImsNotifyLease *lease, const gchar *binding, gboolean busy, GError **error)
{
    if (!pecm30_ims_notify_lease_validate (lease, binding, error))
        return FALSE;
    g_assert_nonnull (lease->transaction);
    lease->busy = environment.notification_busy = busy;
    return TRUE;
}

static gboolean
pecm30_ims_notify_lease_claim (Pecm30ImsNotifyLease *lease, const gchar *binding, GError **error)
{
    if (!pecm30_ims_notify_lease_validate (lease, binding, error))
        return FALSE;
    lease->recorded = TRUE;
    environment.lease_record = TRUE;
    environment.lease_binding = environment.binding;
    g_strlcpy (environment.notification_transaction, lease->transaction ? lease->transaction : "", sizeof (environment.notification_transaction));
    return TRUE;
}

static gboolean
pecm30_ims_notify_lease_remove (Pecm30ImsNotifyLease *lease, const gchar *binding, GError **error)
{
    if (!pecm30_ims_notify_lease_validate (lease, binding, error))
        return FALSE;
    g_assert_true (lease->recorded);
    lease->recorded = FALSE;
    environment.lease_record = FALSE;
    return TRUE;
}

static void
pecm30_ims_notify_lease_free (Pecm30ImsNotifyLease *lease)
{
    if (!lease)
        return;
    environment.lease_locked = FALSE;
    g_free (lease->binding);
    g_free (lease->transaction);
    g_free (lease);
}

typedef struct {
    gchar *binding;
    gboolean recorded;
    gchar *transaction;
    guint original;
    gboolean busy;
} Pecm30ImsControlLease;

static gchar *
pecm30_ims_control_binding_load (GError **error)
{
    return g_strdup (environment.binding);
}

static Pecm30ImsControlLease *
pecm30_ims_control_lease_open (const gchar *binding, guint target, GError **error)
{
    Pecm30ImsControlLease *lease;

    g_assert_cmpuint (target, ==, 1);
    if (environment.configuration_locked || (environment.configuration_record && g_strcmp0 (binding, environment.configuration_binding))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_BUSY, "synthetic configuration lease conflict");
        return NULL;
    }
    lease = g_new0 (Pecm30ImsControlLease, 1);
    lease->binding = g_strdup (binding);
    lease->recorded = environment.configuration_record;
    if (lease->recorded && environment.configuration_transaction[0])
        lease->transaction = g_strdup (environment.configuration_transaction);
    lease->original = environment.configuration_original;
    lease->busy = environment.configuration_busy;
    environment.configuration_locked = TRUE;
    return lease;
}

static gboolean
pecm30_ims_control_lease_existing (Pecm30ImsControlLease *lease)
{
    return lease->recorded;
}

static gboolean
pecm30_ims_control_lease_validate (Pecm30ImsControlLease *lease, const gchar *binding, GError **error)
{
    if (!environment.configuration_valid || !environment.configuration_locked || g_strcmp0 (binding, lease->binding) ||
        lease->recorded != environment.configuration_record || (lease->recorded &&
        (g_strcmp0 (lease->transaction, environment.configuration_transaction[0] ? environment.configuration_transaction : NULL) ||
         lease->busy != environment.configuration_busy))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "synthetic configuration lease identity changed");
        return FALSE;
    }
    return TRUE;
}

static gboolean
pecm30_ims_control_lease_prepare (Pecm30ImsControlLease *lease, guint original, const gchar *transaction, GError **error)
{
    g_assert_false (lease->recorded);
    g_assert_cmpuint (original, <=, 2);
    g_assert_true (g_uuid_string_is_valid (transaction));
    lease->transaction = g_strdup (transaction);
    lease->original = original;
    return TRUE;
}

static gint
pecm30_ims_control_lease_original (Pecm30ImsControlLease *lease)
{
    return lease->transaction ? (gint) lease->original : -1;
}

static const gchar *
pecm30_ims_control_lease_transaction (Pecm30ImsControlLease *lease)
{
    return lease->transaction;
}

static gboolean
pecm30_ims_control_lease_busy (Pecm30ImsControlLease *lease)
{
    return !lease->transaction || lease->busy;
}

static gboolean
pecm30_ims_control_lease_mark_busy (Pecm30ImsControlLease *lease, const gchar *binding, gboolean busy, GError **error)
{
    if (!pecm30_ims_control_lease_validate (lease, binding, error))
        return FALSE;
    g_assert_nonnull (lease->transaction);
    lease->busy = environment.configuration_busy = busy;
    return TRUE;
}

static gboolean
pecm30_ims_control_lease_claim (Pecm30ImsControlLease *lease, const gchar *binding, GError **error)
{
    if (!pecm30_ims_control_lease_validate (lease, binding, error))
        return FALSE;
    lease->recorded = TRUE;
    environment.configuration_record = TRUE;
    environment.configuration_binding = environment.binding;
    g_strlcpy (environment.configuration_transaction, lease->transaction ? lease->transaction : "", sizeof (environment.configuration_transaction));
    environment.configuration_original = lease->original;
    return TRUE;
}

static gboolean
pecm30_ims_control_lease_remove (Pecm30ImsControlLease *lease, const gchar *binding, GError **error)
{
    if (!pecm30_ims_control_lease_validate (lease, binding, error))
        return FALSE;
    g_assert_true (lease->recorded);
    lease->recorded = environment.configuration_record = FALSE;
    return TRUE;
}

static void
pecm30_ims_control_lease_free (Pecm30ImsControlLease *lease)
{
    if (!lease)
        return;
    environment.configuration_locked = FALSE;
    g_free (lease->binding);
    g_free (lease->transaction);
    g_free (lease);
}

static gboolean
pecm30_ims_control_intent_pending (GError **error)
{
    return environment.configuration_record;
}

static gboolean
pecm30_ims_notify_intent_pending (GError **error)
{
    return environment.lease_record;
}
#endif

static gboolean
pecm30_ims_transport_ready (GError **error)
{
    if (!environment.transport_ready)
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED, "synthetic MUX cold anchor unavailable");
    return environment.transport_ready;
}

void pecm30_ims_control_setup (MMBaseModem *);
void pecm30_ims_control_dispose (MMBaseModem *);
void pecm30_ims_control_receive (MMBaseModem *, const gchar *);
void pecm30_ims_control_bearer_failed (MMBaseModem *, const GError *);
void pecm30_ims_control_bearer_drained (MMBaseModem *);
GVariant *pecm30_ims_control_snapshot (MMBaseModem *);
guint pecm30_ims_control_filter_services (MMBaseModem *, guint);
gboolean pecm30_ims_control_needs_stop (MMBaseModem *);
void pecm30_ims_control_interface (MMBaseModem *, gpointer, const gchar *);
void pecm30_ims_dbus_setup (MMBaseModem *);
void pecm30_ims_dbus_dispose (MMBaseModem *);
gboolean pecm30_ims_dbus_schedule_owned_stop (MMBaseModem *);

#ifndef PECM30_TEST_IMS_DBUS
void pecm30_ims_dbus_setup (MMBaseModem *modem) {}
void pecm30_ims_dbus_dispose (MMBaseModem *modem) {}
gboolean pecm30_ims_dbus_schedule_owned_stop (MMBaseModem *modem) { return FALSE; }
#endif

typedef struct _Pecm30ImsBearerRecovery Pecm30ImsBearerRecovery;
void pecm30_ims_bearer_enable_owned (MMBaseModem *, const gchar *, const gchar *, GAsyncReadyCallback, gpointer);

static void pecm30_apn_setup (MMBaseModem *modem) {}

static void
pecm30_apn_abort (MMBaseModem *modem, const GError *error)
{
    GTask *task = g_steal_pointer (&environment.apn_task);

    environment.apn_uncertain = TRUE;
    if (task) {
        g_task_return_error (task, g_error_copy (error));
        g_object_unref (task);
    }
}

static void
pecm30_apn_dispose (MMBaseModem *modem)
{
    if (environment.apn_task) {
        g_autoptr(GError) error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_CANCELLED, "synthetic APN disposal");

        pecm30_apn_abort (modem, error);
    }
}

static gboolean
pecm30_apn_quiet (MMBaseModem *modem, GError **error)
{
    if (environment.apn_uncertain || environment.apn_task || environment.apn_other_busy) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_PENDING, "synthetic APN unlock is unproved");
        return FALSE;
    }
    return TRUE;
}

static void
pecm30_apn_prepare (MMBaseModem *modem, Pecm30ApnProfile profile,
                    GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *task = g_task_new (modem, NULL, callback, user_data);

    g_assert_cmpuint (profile, ==, PECM30_APN_IMS);
#ifdef PECM30_TEST_IMS_REAL_LEASE
    g_assert_true (pecm30_ims_control_intent_pending (NULL));
#else
    g_assert_true (environment.configuration_record);
#endif
    environment.apn_preparations++;
    g_task_set_task_data (task, g_strdup (environment.binding), g_free);
    if (environment.apn_hold) {
        g_assert_null (environment.apn_task);
        environment.apn_task = task;
        return;
    }
    if (environment.apn_fail) {
        environment.apn_uncertain = TRUE;
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_FAILED, "synthetic APN preparation fault");
    } else
        g_task_return_boolean (task, TRUE);
    g_object_unref (task);
}

static gchar *
pecm30_apn_prepare_finish_binding (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    if (!g_task_propagate_boolean (G_TASK (result), error))
        return NULL;
    return g_strdup (g_task_get_task_data (G_TASK (result)));
}

static GVariant *pecm30_apn_snapshot (MMBaseModem *modem) { return NULL; }
static gboolean pecm30_sms_submit_quiet (MMBaseModem *modem) { return !environment.sms_submit_active; }
gboolean pecm30_ims_control_submit_allowed (MMBaseModem *modem, gpointer owner);

#include "ims-bearer-actual.inc"
#include "ims-actual.inc"
#include "ims-control-actual.inc"
#include "ims-shutdown-actual.inc"

static void
fixture_parent_disable (MMBaseModem *modem, GCancellable *cancellable,
                         GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *task = g_task_new (modem, cancellable, callback, user_data);

    g_assert_false (pecm30_ims_control_needs_stop (modem));
    environment.parent_shutdowns++;
    g_task_return_boolean (task, TRUE);
    g_object_unref (task);
}

static gboolean
fixture_parent_disable_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static void
completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_refresh_finish (modem, result, &environment.error);
}

static void
prerequisites_completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_probe_prerequisites_finish (modem, result, &environment.error);
}

static GObject *
start (void)
{
#ifdef PECM30_TEST_IMS_DBUS
    GObject *modem = fixture_dbus_modem_new ();
#else
    GObject *modem = g_object_new (G_TYPE_OBJECT, NULL);
#endif

    memset (&environment, 0, sizeof (environment));
    environment.wire = g_ptr_array_new_with_free_func (g_free);
    environment.binding = "fixture-modem-generation";
    environment.lease_valid = TRUE;
    environment.configuration_valid = TRUE;
    environment.transport_ready = TRUE;
    {
        static MMBaseModemClass parent = { .disable = fixture_parent_disable, .disable_finish = fixture_parent_disable_finish };

        ims_parent_modem_class = &parent;
    }
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++)
        environment.ports[index] = g_object_new (G_TYPE_OBJECT, NULL);
    pecm30_ims_setup (modem);
    g_assert_cmpuint (environment.commands, ==, 0);
    return modem;
}

static void
stop (GObject *modem)
{
    g_assert_null (environment.command[2]);
    g_assert_null (environment.command[0]);
    g_assert_null (environment.command[1]);
    pecm30_ims_dispose (modem);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_object_unref (modem);
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        g_object_unref (environment.ports[index]);
        g_clear_pointer (&environment.regex[index], g_regex_unref);
    }
    g_clear_error (&environment.error);
    g_ptr_array_unref (environment.wire);
}

static void
receive (GObject *modem, guint port, const gchar *line)
{
    g_autofree gchar *wire = g_strdup_printf ("\r\n%s\r\n", line);
    g_autoptr(GMatchInfo) match = NULL;

    g_assert_true (g_regex_match (environment.regex[port], wire, 0, &match));
    g_assert_nonnull (environment.handlers[port]);
    environment.handlers[port] (environment.ports[port], match, modem);
}

static gboolean
status_boolean (GObject *modem, const gchar *name)
{
    g_autoptr(GVariant) snapshot = pecm30_ims_snapshot (modem);
    gboolean value;

    g_assert_true (g_variant_lookup (snapshot, name, "b", &value));
    return value;
}

static void
reply_before_dispatch (guint slot, const gchar *response)
{
    GTask *task = g_steal_pointer (&environment.command[slot]);

    if (response) {
        g_task_set_task_data (task, g_strdup (response), g_free);
        g_task_return_boolean (task, TRUE);
    } else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "synthetic timeout");
    environment.callback[slot] (g_task_get_source_object (task), G_ASYNC_RESULT (task), environment.user_data[slot]);
    g_object_unref (task);
}

static void
reply_on (guint slot, const gchar *response)
{
    reply_before_dispatch (slot, response);
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
reply (const gchar *response)
{
    reply_on (0, response);
}

static void
test_registration_protocol (void)
{
    Pecm30ImsRegistration registration;
    const gchar *bad[] = { "+CIREG: 3,1,5", "+CIREG: 0,2,5", "+CIREG: 0,1,100000000", "+CIREG: 0,1,\"5",
                          "+CIREG: 0,1,5\"", "+CIREG: 0,1,5\r\nOK", "+CIREG: 0,1,GG", "OK" };

    g_assert_true (pecm30_ims_registration_parse ("+CIREG: 0,0,0", TRUE, &registration));
    g_assert_false (registration.registered);
    g_assert_true (pecm30_ims_registration_parse ("+CIREG: 2,1,FFFFFFFF", TRUE, &registration));
    g_assert_cmpuint (registration.capabilities, ==, G_MAXUINT32);
    g_assert_true (pecm30_ims_registration_parse ("+CIREGU: 1,\"5\"", FALSE, &registration));
    g_assert_cmpuint (registration.capabilities, ==, 5);
    g_assert_cmpint (registration.reporting_mode, ==, -1);
    g_assert_true (pecm30_ims_registration_parse ("+CIREGU: 1", FALSE, &registration));
    g_assert_false (registration.capabilities_present);
    for (guint index = 0; index < G_N_ELEMENTS (bad); index++) {
        registration.reporting_mode = 77;
        g_assert_false (pecm30_ims_registration_parse (bad[index], TRUE, &registration));
        g_assert_cmpint (registration.reporting_mode, ==, 77);
    }
    g_assert_false (pecm30_ims_registration_parse ("+CIREGU: 0,1,5", FALSE, &registration));
}

static void
test_prerequisite_protocol_from_actual_modem (void)
{
    guint number = 77;
    Pecm30ImsVops vops = { 0 };
    const gchar *invalid_versions[] = {
        "OK", "+EMDVER: \"IMS over 3gpp\",\"3", "+EMDVER: \"IMS over 3gpp\",\"-1\"",
        "+EMDVER: \"IMS over 3gpp\",2147483648", "+EMDVER: \"IMS over 3gpp\",3,1",
        "+EMDVER: \"IMS over 3gpp\",3\n+EMDVER: \"IMS over 3gpp\",3",
        "+EMDVER: \"5G_SUPPORTED\",1", "+EMDVER: \"IMS over 3gpp\",3\nOK",
    };
    const gchar *invalid_counts[] = { "OK", "+EMULTIIMS: 0", "+EMULTIIMS: -1", "+EMULTIIMS: 2147483648", "+EMULTIIMS: 2,1" };
    const gchar *invalid_vops[] = { "OK", "+CIREP: 2,1", "+CIREP: 1,2", "+CIREP: 1,1,2", "+CIREPI: 1", "+CIREP: 1,1\nOK" };

    g_assert_true (pecm30_ims_feature_version_parse (
        "\r\n+EMDVER: \"IMS_TEST_MODE\",\"1\"\r\n+EMDVER: \"IMS over 3gpp\",\"3\"\r\n", &number));
    g_assert_cmpuint (number, ==, 3);
    g_assert_true (pecm30_ims_feature_version_parse ("+EMDVER: IMS over 3gpp,2", &number));
    g_assert_cmpuint (number, ==, 2);
    for (guint index = 0; index < G_N_ELEMENTS (invalid_versions); index++) {
        number = 77;
        g_assert_false (pecm30_ims_feature_version_parse (invalid_versions[index], &number));
        g_assert_cmpuint (number, ==, 77);
    }
    g_assert_true (pecm30_ims_multi_count_parse ("+EMULTIIMS: 2", &number));
    g_assert_cmpuint (number, ==, 2);
    for (guint index = 0; index < G_N_ELEMENTS (invalid_counts); index++) {
        number = 77;
        g_assert_false (pecm30_ims_multi_count_parse (invalid_counts[index], &number));
        g_assert_cmpuint (number, ==, 77);
    }
    g_assert_true (pecm30_ims_vops_parse ("+CIREP: 1,1", &vops));
    g_assert_true (vops.supported);
    g_assert_false (vops.non_3gpp_present);
    g_assert_true (pecm30_ims_vops_parse ("+CIREP: 0,0,1", &vops));
    g_assert_false (vops.supported);
    g_assert_true (vops.non_3gpp_present);
    g_assert_true (vops.non_3gpp_supported);
    for (guint index = 0; index < G_N_ELEMENTS (invalid_vops); index++) {
        vops.reporting_mode = 77;
        g_assert_false (pecm30_ims_vops_parse (invalid_vops[index], &vops));
        g_assert_cmpuint (vops.reporting_mode, ==, 77);
    }
}

static const gchar *prerequisite_responses[] = {
    "+EMDVER: \"IMS over 3gpp\",\"3\"\n+EMDVER: \"IMS SUBMARINE\",\"1\"",
    "+EMULTIIMS: 2", "+CIREP: 1,1",
};

static void
provisioning_completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_inspect_provisioning_finish (modem, result, &environment.error);
}

static void
test_provisioning_protocol_rejects_non_boolean_or_unrelated_values (void)
{
    const gchar *valid[] = { "+EPVSGET: \"sms_over_ip\",\"1\"", "+EPVSGET: sms_over_ip,0",
                             "+EPVSGET:\t\"sms_over_ip\" , 1\t" };
    const gchar *invalid[] = { NULL, "", "+EPVSGET: \"sms_over_ip\",\"2\"",
                               "+EPVSGET: \"sms_over_ip\",\"-1\"", "+EPVSGET: \"other_key\",\"1\"",
                               "+EPVSGET: \"sms_over_ip\",\"1\",0", "+EPVSGET: \"sms_over_ip\",\"\"",
                               "+EPVSGET: \"sms_over_ip\",\"1", "+EPVSGET: \"sms_over_ip\",\"1\"\nOK" };
    gboolean enabled;

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        g_assert_true (pecm30_ims_sms_provision_parse (valid[index], &enabled));
        g_assert_cmpint (enabled, ==, index != 1);
    }
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++)
        g_assert_false (pecm30_ims_sms_provision_parse (invalid[index], &enabled));
}

static void
test_provisioning_requires_terminal_and_asynchronous_value (void)
{
    for (guint early = 0; early < 2; early++) {
        GObject *modem = start ();

        receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"0\"");
        pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, 0), ==, "+EPVSGET=\"sms_over_ip\"");
        if (early)
            receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"1\"");
        g_assert_false (environment.completed);
        reply ("");
        if (!early) {
            g_assert_false (environment.completed);
            g_assert_false (ims_get (modem)->provisioning.known);
            receive (modem, 2, "+EPVSGET: \"sms_over_ip\",\"1\"");
            while (g_main_context_iteration (NULL, FALSE)) {}
        }
        g_assert_true (environment.completed);
        g_assert_true (environment.updated);
        g_assert_no_error (environment.error);
        g_assert_true (ims_get (modem)->provisioning.known);
        g_assert_true (ims_get (modem)->provisioning.enabled);
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_assert_cmpuint (environment.commands, ==, 1);
        stop (modem);
    }
}

static void
test_provisioning_timeout_ignores_late_or_malformed_notifications (void)
{
    GObject *modem = start ();
    guint deadline;

    pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
    reply ("");
    receive (modem, 0, "+EPVSGET: \"another_key\",\"1\"");
    receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"2\"");
    g_assert_false (environment.completed);
    deadline = ims_get (modem)->provisioning.deadline;
    g_assert_cmpuint (deadline, >, 0);
    g_source_remove (deadline);
    ims_provisioning_timeout (ims_get (modem)->provisioning.task);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_false (ims_get (modem)->provisioning.known);
    receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"1\"");
    g_assert_false (ims_get (modem)->provisioning.known);
    g_assert_cmpuint (environment.commands, ==, 1);
    stop (modem);
}

static void
test_provisioning_error_conflict_or_changed_state_never_becomes_known (void)
{
    for (guint scenario = 0; scenario < 5; scenario++) {
        GObject *modem = start ();

        pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
        receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"1\"");
        if (scenario == 2)
            receive (modem, 2, "+EPVSGET: \"sms_over_ip\",\"0\"");
        if (scenario == 3)
            receive (modem, 0, "+CIREGU: 0");
        if (scenario == 4) {
            pecm30_ims_dispose (modem);
            pecm30_ims_setup (modem);
        }
        reply (scenario == 0 ? NULL : scenario == 1 ? "+EPVSGET: sms_over_ip,1" : "");
        g_assert_true (environment.completed);
        g_assert_false (environment.updated);
        g_assert_nonnull (environment.error);
        g_assert_false (ims_get (modem)->provisioning.known);
        g_assert_cmpuint (environment.commands, ==, 1);
        stop (modem);
    }
}

static void
test_provisioning_excludes_other_native_command_owners (void)
{
    GObject *modem = start ();
    g_autoptr(GError) error = NULL;

    pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
    g_assert_false (pecm30_ims_command_claim (modem, modem, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PENDING);
    pecm30_ims_refresh (modem, completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    environment.completed = FALSE;
    reply ("");
    receive (modem, 0, "+EPVSGET: sms_over_ip,0");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_no_error (environment.error);
    g_assert_true (ims_get (modem)->provisioning.known);
    g_assert_false (ims_get (modem)->provisioning.enabled);
    g_clear_error (&error);
    g_assert_true (pecm30_ims_command_claim (modem, modem, &error));
    pecm30_ims_command_release (modem, modem);
    stop (modem);
}

static void
test_provisioning_dispose_cancels_notification_deadline (void)
{
    GObject *modem = start ();
    guint deadline;

    pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
    reply ("");
    deadline = ims_get (modem)->provisioning.deadline;
    g_assert_nonnull (g_main_context_find_source_by_id (NULL, deadline));
    pecm30_ims_dispose (modem);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_null (g_main_context_find_source_by_id (NULL, deadline));
    pecm30_ims_setup (modem);
    receive (modem, 0, "+EPVSGET: sms_over_ip,1");
    g_assert_false (ims_get (modem)->provisioning.known);
    stop (modem);
}

static void
test_provisioning_unavailable_port_or_busy_owner_never_falls_back (void)
{
    for (guint missing_port = 0; missing_port < 2; missing_port++) {
        GObject *modem = start ();
        GObject *port = environment.ports[2];
        g_autoptr(GError) error = NULL;

        if (missing_port)
            environment.ports[2] = NULL;
        else
            g_assert_true (pecm30_ims_command_claim (modem, modem, &error));
        pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_assert_false (ims_get (modem)->provisioning.attempted);
        g_assert_cmpuint (environment.commands, ==, 0);
        environment.ports[2] = port;
        pecm30_ims_command_release (modem, modem);
        stop (modem);
    }
}

static void
transport_completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_probe_transport_finish (modem, result, &environment.error);
}

static void
test_readonly_transport_observation_never_creates_activation_or_intent (void)
{
    GObject *modem = start ();

    pecm30_ims_probe_transport (modem, transport_completed, NULL);
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_nonnull (environment.command[0]);
    g_assert_null (environment.command[1]);
    reply (prerequisite_responses[0]);
    g_assert_false (environment.completed);
    g_assert_false (ims_get (modem)->transport_known);
    g_assert_cmpuint (environment.commands, ==, 2);
    reply_on (1, prerequisite_responses[0]);
    g_assert_true (environment.completed);
    g_assert_true (environment.updated);
    g_assert_no_error (environment.error);
    g_assert_true (ims_get (modem)->transport_known);
    g_assert_false (ims_get (modem)->transport_pending);
    g_assert_cmpuint (ims_get (modem)->transport_version, ==, 3);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_PASSIVE);
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_null (ims_get (modem)->command_owner);
    stop (modem);
}

static void
test_readonly_transport_failure_generation_or_timeout_is_not_cached (void)
{
    for (guint scenario = 0; scenario < 6; scenario++) {
        GObject *modem = start ();

        pecm30_ims_probe_transport (modem, transport_completed, NULL);
        reply (prerequisite_responses[0]);
        if (scenario == 3)
            environment.transport_ready = FALSE;
        else if (scenario == 4)
            environment.binding = "different-modem-generation";
        else if (scenario == 5) {
            pecm30_ims_dispose (modem);
            pecm30_ims_setup (modem);
        }
        reply_on (1, scenario == 0 || scenario == 4 ? NULL : scenario == 1 ? "" :
                      scenario == 2 ? "+EMDVER: \"IMS over 3gpp\",\"2\"" : prerequisite_responses[0]);
        g_assert_true (environment.completed);
        g_assert_false (environment.updated);
        g_assert_nonnull (environment.error);
        g_assert_false (ims_get (modem)->transport_known);
        g_assert_false (ims_get (modem)->transport_pending);
        g_assert_null (ims_get (modem)->command_owner);
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        g_assert_cmpuint (environment.commands, ==, 2);
        stop (modem);
    }
}

static void
test_readonly_transport_refuses_legacy_anchor_busy_or_orphan_without_commands (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        GObject *modem = start ();
        g_autoptr(GError) error = NULL;

        if (scenario == 0)
            environment.transport_ready = FALSE;
        else if (scenario == 1)
            g_assert_true (pecm30_ims_command_claim (modem, modem, &error));
        else
            environment.lease_record = TRUE;
        pecm30_ims_probe_transport (modem, transport_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_nonnull (environment.error);
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_false (ims_get (modem)->transport_known);
        if (scenario == 1) {
            g_assert_true (ims_get (modem)->command_owner == modem);
            pecm30_ims_command_release (modem, modem);
        }
        g_assert_cmpint (environment.lease_record, ==, scenario == 2);
        stop (modem);
    }
}

static void
test_vops_indication_is_not_registration (void)
{
    GObject *modem = start ();

    pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    g_assert_true (status_boolean (modem, "vops-supported"));
    for (guint port = 0; port < G_N_ELEMENTS (port_names); port++) {
        receive (modem, port, "+CIREPI: 0,1");
        g_assert_false (status_boolean (modem, "vops-supported"));
        receive (modem, port, "+CIREPI: 1,2");
        receive (modem, port, "+CIREPI: 1,0,1");
        g_assert_false (status_boolean (modem, "vops-supported"));
        receive (modem, port, "+CIREPI: 1,0");
        g_assert_true (status_boolean (modem, "vops-supported"));
        g_assert_false (status_boolean (modem, "registration-known"));
        g_assert_false (status_boolean (modem, "voice-available"));
        g_assert_false (status_boolean (modem, "sms-available"));
    }
    g_assert_cmpuint (environment.commands, ==, 3);
    stop (modem);
}

static void
test_vops_indication_wins_only_over_older_queries (void)
{
    GObject *modem = start ();
    gboolean value = TRUE;
    const gchar *invalid[] = { NULL, "", "+CIREPI:", "+CIREPI: -1", "+CIREPI: 0,", "+CIREPI: 0,0,0",
                               "+CIREPI: 0,2", "+CIREPI: 0\r\nOK", "+CIREPI: 00", "+CIREP: 0,0" };

    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        g_assert_false (pecm30_ims_vops_indication_parse (invalid[index], &value));
        g_assert_true (value);
    }
    g_assert_false (pecm30_ims_vops_indication_parse ("+CIREPI: 0", NULL));
    g_assert_true (pecm30_ims_vops_indication_parse ("+CIREPI:\t0 \t, 1 ", &value));
    g_assert_false (value);
    for (guint index = 0; index < 2; index++) {
        g_autoptr(GVariant) snapshot = NULL;
        guint64 at_query, latest;

        pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
        reply (prerequisite_responses[0]);
        reply (prerequisite_responses[1]);
        if (!index)
            receive (modem, 1, "+CIREPI: 0");
        reply ("+CIREP: 1,1,1");
        g_assert_true (environment.updated);
        g_assert_cmpint (status_boolean (modem, "vops-supported"), ==, index);
        g_assert_cmpint (ims_get (modem)->vops.non_3gpp_present, ==, index);
        g_assert_false (status_boolean (modem, "vops-last-indication"));
        snapshot = pecm30_ims_snapshot (modem);
        g_assert_true (g_variant_lookup (snapshot, "vops-query-indication-revision", "t", &at_query));
        g_assert_true (g_variant_lookup (snapshot, "vops-indication-revision", "t", &latest));
        g_assert_cmpuint (at_query, ==, index);
        g_assert_cmpuint (latest, ==, 1);
    }
    receive (modem, 1, "+CIREPI: 0");
    g_assert_false (status_boolean (modem, "vops-supported"));
    g_autoptr(GVariant) snapshot = pecm30_ims_snapshot (modem);
    guint64 at_query, latest;
    g_assert_true (g_variant_lookup (snapshot, "vops-query-indication-revision", "t", &at_query));
    g_assert_true (g_variant_lookup (snapshot, "vops-indication-revision", "t", &latest));
    g_assert_cmpuint (at_query, ==, 1);
    g_assert_cmpuint (latest, ==, 2);
    stop (modem);
}

static void
test_prerequisite_readback_is_atomic_and_not_registration (void)
{
    GObject *modem = start ();
    g_autoptr(GVariant) snapshot = NULL;
    guint number;

    pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
    g_assert_true (status_boolean (modem, "prerequisites-pending"));
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++) {
        g_assert_false (status_boolean (modem, "prerequisites-known"));
        g_assert_cmpstr (g_ptr_array_index (environment.wire, index), ==, prerequisite_commands[index]);
        reply (prerequisite_responses[index]);
    }
    g_assert_true (environment.completed);
    g_assert_true (environment.updated);
    g_assert_no_error (environment.error);
    g_assert_true (status_boolean (modem, "prerequisites-known"));
    g_assert_false (status_boolean (modem, "prerequisites-pending"));
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_false (status_boolean (modem, "voice-available"));
    g_assert_false (status_boolean (modem, "sms-available"));
    snapshot = pecm30_ims_snapshot (modem);
    g_assert_true (g_variant_lookup (snapshot, "feature-version", "u", &number));
    g_assert_cmpuint (number, ==, 3);
    g_assert_true (g_variant_lookup (snapshot, "multi-ims-count", "u", &number));
    g_assert_cmpuint (number, ==, 2);
    g_assert_true (status_boolean (modem, "vops-supported"));
    g_assert_cmpuint (environment.commands, ==, 3);
    stop (modem);
}

static void
test_prerequisite_failure_never_updates_partially_or_retries (void)
{
    for (guint stage = 0; stage < G_N_ELEMENTS (prerequisite_responses); stage++) {
        for (guint timeout = 0; timeout < 2; timeout++) {
            GObject *modem = start ();

            pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
            for (guint index = 0; index < stage; index++)
                reply (prerequisite_responses[index]);
            reply (timeout ? NULL : "OK");
            g_assert_true (environment.completed);
            g_assert_false (environment.updated);
            if (timeout)
                g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            else
                g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
            g_assert_false (status_boolean (modem, "prerequisites-known"));
            g_assert_false (status_boolean (modem, "prerequisites-pending"));
            g_assert_cmpuint (environment.commands, ==, stage + 1);
            stop (modem);
        }
    }
}

static void
test_prerequisite_stale_or_disposed_owner_never_continues (void)
{
    for (guint stage = 0; stage < G_N_ELEMENTS (prerequisite_responses); stage++) {
        for (guint replacement = 0; replacement < 2; replacement++) {
            GObject *modem = start ();

            pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
            for (guint index = 0; index < stage; index++)
                reply (prerequisite_responses[index]);
            if (replacement) {
                pecm30_ims_dispose (modem);
                pecm30_ims_setup (modem);
            } else
                receive (modem, 1, "+CIREGU: 0");
            reply (prerequisite_responses[stage]);
            g_assert_false (environment.updated);
            if (replacement)
                g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            else
                g_assert_no_error (environment.error);
            g_assert_false (status_boolean (modem, "prerequisites-known"));
            g_assert_false (status_boolean (modem, "prerequisites-pending"));
            g_assert_cmpuint (environment.commands, ==, stage + 1);
            stop (modem);
        }
    }
}

static void
test_prerequisite_port_is_shared_exclusively_without_fallback (void)
{
    GObject *modem = start ();
    GObject *port;

    pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
    pecm30_ims_refresh (modem, completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    port = g_steal_pointer (&environment.ports[2]);
    reply (prerequisite_responses[0]);
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&environment.error);
    environment.ports[2] = port;
    pecm30_ims_refresh (modem, completed, NULL);
    pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    reply ("+CIREG: 0,0,0");
    g_assert_cmpuint (environment.commands, ==, 2);
    g_assert_true (environment.updated);
    stop (modem);
}

static void
test_configuration_masks (void)
{
    Pecm30ImsConfig config = { .version = 2, .volte = TRUE, .vonr = TRUE, .sms = TRUE, .enabled = TRUE };
    g_autoptr(GError) error = NULL;
    g_autofree gchar *command = pecm30_ims_config_command (&config, &error);

    g_assert_no_error (error);
    g_assert_cmpstr (command, ==, "+EIMSCFG=3,0,0,0,1,1");
    g_clear_pointer (&command, g_free);
    config.vilte = config.vinr = TRUE;
    command = pecm30_ims_config_command (&config, &error);
    g_assert_cmpstr (command, ==, "+EIMSCFG=3,3,0,0,1,1");
    config.version = 1;
    g_assert_null (pecm30_ims_config_command (&config, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_NOT_SUPPORTED);
    g_clear_error (&error);
    config.version = 2;
    config.volte = FALSE;
    g_assert_null (pecm30_ims_config_command (&config, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
}

static void
test_passive_ports_and_capabilities (void)
{
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        GObject *modem = start ();

        g_assert_false (status_boolean (modem, "registration-known"));
        receive (modem, index, "+CIREGU: 1,5");
        g_assert_true (status_boolean (modem, "registered"));
        g_assert_true (status_boolean (modem, "voice-available"));
        g_assert_true (status_boolean (modem, "sms-available"));
        g_assert_false (status_boolean (modem, "video-available"));
        receive (modem, index, "+CIREGU: 1");
        g_assert_false (status_boolean (modem, "capabilities-known"));
        receive (modem, index, "+CIREGU: 0,5");
        g_assert_false (status_boolean (modem, "voice-available"));
        g_assert_false (status_boolean (modem, "sms-available"));
        pecm30_ims_setup (modem);
        g_assert_cmpuint (environment.commands, ==, 0);
        stop (modem);
    }
}

static void
test_registration_reports_protocol_is_strict_and_redacts_strings (void)
{
    const gchar *valid[] = {
        "+ESIPREGINFO: 1,\"private,subscriber\",\"\",REGISTER,200,\"private-reason\",\"private-peer\"",
        "+EIMSREGURI: -2147483648,\"sip:private@example.invalid\",2147483647",
        "+EIMSREGRESP: 0,\"sip:private@example.invalid\",403,\"private-reason\"",
        "+EIMSUI: 1",
    };
    const gchar *invalid[] = {
        NULL, "", "+EIMS: 1", "+EIMSUI: +1", "+EIMSUI: -", "+EIMSUI: 1,0",
        "+EIMSUI: 2147483648", "+EIMSUI: -2147483649", "+EIMSUI: 999999999999999999999999",
        "+EIMSREGURI: 1,\"private\"", "+EIMSREGURI: 1,\"private\",1,0",
        "+EIMSREGURI: 1,\"private\",\"1\"", "+EIMSREGURI: 1,\"private,1",
        "+EIMSREGURI: 1,,1", "+EIMSREGRESP: 0,private,403",
        "+EIMSREGRESP: 0,private,403,\"reason\"tail", "+EIMSREGRESP: 0,private,403,\"reason\",0",
        "+ESIPREGINFO: 1,private,peer,REGISTER,200,reason", "+ESIPREGINFO: 1,private,peer,REGISTER,200,reason,last,extra",
        "+EIMSUI: 1\r\n+EIMCFLAG: 0", "+EIMSREGURI: 1,\"bad\001text\",1",
    };

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        Pecm30ImsRegistrationReport report;

        g_assert_true (pecm30_ims_registration_report_parse (valid[index], &report));
        g_assert_cmpuint (report.kind, ==, index);
        g_assert_cmpuint (report.integer_count, ==, index == PECM30_IMS_REPORT_UI ? 1 : 2);
        if (index == PECM30_IMS_REPORT_URI) {
            g_assert_cmpint (report.integers[0], ==, G_MININT);
            g_assert_cmpint (report.integers[1], ==, G_MAXINT);
        }
    }
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        Pecm30ImsRegistrationReport report = { .kind = PECM30_IMS_REPORT_COUNT, .integers = { 17, 23 }, .integer_count = 42 };

        g_assert_false (pecm30_ims_registration_report_parse (invalid[index], &report));
        g_assert_cmpuint (report.kind, ==, PECM30_IMS_REPORT_COUNT);
        g_assert_cmpint (report.integers[0], ==, 17);
        g_assert_cmpint (report.integers[1], ==, 23);
        g_assert_cmpuint (report.integer_count, ==, 42);
    }
    {
        g_autofree gchar *oversized = g_strnfill (513, 'x');
        g_autofree gchar *line = g_strdup_printf ("+EIMSREGRESP: 1,\"%s\",200,\"\"", oversized);
        Pecm30ImsRegistrationReport report;

        g_assert_false (pecm30_ims_registration_report_parse (line, &report));
    }
}

static void
test_registration_reports_are_passive_private_and_owner_scoped (void)
{
    GObject *modem = start ();

    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        g_autoptr(GVariant) snapshot = NULL;
        g_autoptr(GVariant) reports = NULL;
        g_autoptr(GVariant) response = NULL;
        g_autofree gchar *printed = NULL;
        const gchar *source_port;
        gint integer;

        receive (modem, index, "+ESIPREGINFO: 1,\"private-subscriber\",\"peer\",REGISTER,200,\"private-reason\",\"\"");
        receive (modem, index, "+EIMSREGURI: 1,\"private-subscriber\",1");
        receive (modem, index, "+EIMSREGRESP: 1,\"private-subscriber\",200,\"private-reason\"");
        receive (modem, index, "+EIMSUI: 1");
        receive (modem, index, "+EIMSREGRESP: 1,\"private\",999999999999999,\"bad\"");
        g_assert_cmpuint (ims_get (modem)->report_revision, ==, (index + 1) * 4);
        g_assert_cmpuint (ims_get (modem)->revision, ==, 0);
        g_assert_cmpuint (ims_get (modem)->engine, ==, IMS_ENGINE_UNKNOWN);
        g_assert_false (status_boolean (modem, "registration-known"));
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (status_boolean (modem, "sms-available"));
        g_assert_false (status_boolean (modem, "voice-available"));
        snapshot = pecm30_ims_snapshot (modem);
        reports = g_variant_lookup_value (snapshot, "registration-reports", G_VARIANT_TYPE_VARDICT);
        response = g_variant_lookup_value (reports, "EIMSREGRESP", G_VARIANT_TYPE_VARDICT);
        g_assert_true (g_variant_lookup (response, "source-port", "&s", &source_port));
        g_assert_cmpstr (source_port, ==, port_names[index]);
        g_assert_true (g_variant_lookup (response, "integer-2", "i", &integer));
        g_assert_cmpint (integer, ==, 200);
        printed = g_variant_print (snapshot, TRUE);
        g_assert_null (strstr (printed, "private-subscriber"));
        g_assert_null (strstr (printed, "private-reason"));
    }
    pecm30_ims_refresh (modem, completed, NULL);
    receive (modem, 2, "+EIMSREGRESP: 1,\"private\",200,\"\"");
    reply ("+CIREG: 2,0,0");
    g_assert_true (environment.updated);
    g_assert_no_error (environment.error);
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    g_assert_cmpuint (ims_get (modem)->report_revision, ==, 0);
    for (guint index = 0; index < PECM30_IMS_REPORT_COUNT; index++)
        g_assert_cmpuint (ims_get (modem)->reports[index].revision, ==, 0);
    stop (modem);
}

static void
test_eireg_protocol_matches_original_layout_and_captured_extension (void)
{
    const gchar *valid[] = {
        "+EIREG: 0,0,0,0,0,10,0",
        "+EIREG: 0,0,0,0,0,10,0,4",
        "+EIREG: 1,0,-2147483648,2147483647,-1,10,0,4",
        "+EIREG:\t0 , 0,0,0,0,10,0\t",
    };
    const gchar *invalid[] = {
        "+EIREG: 0,0,0,0,0,10", "+EIREG: 0,0,0,0,0,10,0,",
        "+EIREG: 0,0,0,0,0,10,0,4,1", "+EIREG: 0,0,0,0,0,10,0,\"private\"",
        "+EIREG: 0,0,0,0,0,10,0,2147483648", "+EIREG: 0,0,0,-2147483649,0,10,0",
        "+EIREG: 0,0,0,+1,0,10,0", "+EIREG: 0,0,,0,0,10,0",
        "+EIREG: 0,0,0,0,0,10,0,4\r\n+EIMCFLAG: 0",
        "+EIREG: 0,0,0,0,0,10,0,4private", "+EIREG: 0,0,0,0,0,10,0,999999999999999999999999",
    };

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        Pecm30ImsRegistrationReport report;

        g_assert_true (pecm30_ims_registration_report_parse (valid[index], &report));
        g_assert_cmpuint (report.kind, ==, PECM30_IMS_REPORT_EIREG);
        g_assert_cmpuint (report.integer_count, ==, index == 0 || index == 3 ? 7 : 8);
        g_assert_cmpint (report.integers[5], ==, 10);
        if (index == 2) {
            g_assert_cmpint (report.integers[2], ==, G_MININT);
            g_assert_cmpint (report.integers[3], ==, G_MAXINT);
        }
    }
    g_assert_false (pecm30_ims_registration_report_parse (valid[0], NULL));
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        Pecm30ImsRegistrationReport report = { .kind = PECM30_IMS_REPORT_COUNT, .integers = { 17, 23 }, .integer_count = 42 };

        g_assert_false (pecm30_ims_registration_report_parse (invalid[index], &report));
        g_assert_cmpuint (report.kind, ==, PECM30_IMS_REPORT_COUNT);
        g_assert_cmpuint (report.integer_count, ==, 42);
        g_assert_cmpint (report.integers[0], ==, 17);
        g_assert_cmpint (report.integers[1], ==, 23);
    }
}

static void
test_eireg_is_diagnostic_only_and_owner_scoped (void)
{
    GObject *modem = start ();

    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        for (guint extension = 0; extension < 2; extension++) {
            g_autoptr(GVariant) snapshot = NULL;
            g_autoptr(GVariant) reports = NULL;
            g_autoptr(GVariant) response = NULL;
            const gchar *source_port;
            guint count;
            gint integer;

            receive (modem, index, extension ? "+EIREG: 0,0,0,0,0,10,0" : "+EIREG: 1,0,0,0,0,10,0,4");
            receive (modem, index, "+EIREG: 0,0,0,0,0,10,0,4,1");
            g_assert_cmpuint (ims_get (modem)->report_revision, ==, index * 2 + extension + 1);
            g_assert_cmpuint (ims_get (modem)->revision, ==, 0);
            g_assert_cmpuint (ims_get (modem)->engine, ==, IMS_ENGINE_UNKNOWN);
            g_assert_false (status_boolean (modem, "registration-known"));
            g_assert_false (status_boolean (modem, "registered"));
            g_assert_false (status_boolean (modem, "voice-available"));
            g_assert_false (status_boolean (modem, "sms-available"));
            g_assert_false (status_boolean (modem, "reject-known"));
            snapshot = pecm30_ims_snapshot (modem);
            reports = g_variant_lookup_value (snapshot, "registration-reports", G_VARIANT_TYPE_VARDICT);
            response = g_variant_lookup_value (reports, "EIREG", G_VARIANT_TYPE_VARDICT);
            g_assert_true (g_variant_lookup (response, "source-port", "&s", &source_port));
            g_assert_cmpstr (source_port, ==, port_names[index]);
            g_assert_true (g_variant_lookup (response, "field-count", "u", &count));
            g_assert_cmpuint (count, ==, extension ? 7 : 8);
            g_assert_true (g_variant_lookup (response, "rat", "i", &integer));
            g_assert_cmpint (integer, ==, 10);
            g_assert_true (g_variant_lookup (response, "deregistration-cause", "i", &integer));
            g_assert_cmpint (integer, ==, 0);
            g_assert_cmpint (g_variant_lookup (response, "extension-1", "i", &integer), ==, !extension);
            g_assert_false (g_variant_lookup (response, "slot", "i", &integer));
        }
    }
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    pecm30_ims_refresh (modem, completed, NULL);
    receive (modem, 2, "+EIREG: 1,0,1,0,0,10,0");
    reply ("+CIREG: 2,0,0");
    g_assert_true (environment.updated);
    g_assert_no_error (environment.error);
    g_assert_false (status_boolean (modem, "registered"));
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    g_assert_cmpuint (ims_get (modem)->reports[PECM30_IMS_REPORT_EIREG].revision, ==, 0);
    stop (modem);
}

static void
test_eireg_access_hint_is_report_local (void)
{
    static const struct {
        const gchar *line;
        const gchar *hint;
    } cases[] = {
        { "+EIREG: 1,0,0,0,0,0,0,2", "lte" },
        { "+EIREG: 0,0,0,0,0,10,0,4", NULL },
        { "+EIREG: 1,0,0,0,0,5,0,2", "nr" },
        { "+EIREG: 0,0,0,0,0,5,0,3", NULL },
        { "+EIREG: 1,0,0,0,0,5,0", NULL },
        { "+EIREG: 1,0,0,0,0,5,0,4", NULL },
        { "+EIREG: 1,1,0,0,0,5,0,2", NULL },
        { "+EIREG: 0,0,0,0,0,5,0,2", NULL },
        { "+EIREG: 1,0,0,0,0,10,0,2", NULL },
        { "+EIREG: 1,0,0,0,0,14,0,2", NULL },
        { "+EIREG: 1,0,0,0,0,-1,0,2", NULL },
    };
    GObject *modem = start ();

    for (guint index = 0; index < G_N_ELEMENTS (cases); index++) {
        g_autoptr(GVariant) snapshot = NULL;
        g_autoptr(GVariant) reports = NULL;
        g_autoptr(GVariant) response = NULL;
        const gchar *hint = NULL;

        receive (modem, 2, cases[index].line);
        snapshot = pecm30_ims_snapshot (modem);
        reports = g_variant_lookup_value (snapshot, "registration-reports", G_VARIANT_TYPE_VARDICT);
        response = g_variant_lookup_value (reports, "EIREG", G_VARIANT_TYPE_VARDICT);
        g_assert_cmpint (g_variant_lookup (response, "reported-access-hint", "&s", &hint), ==, cases[index].hint != NULL);
        g_assert_cmpstr (hint, ==, cases[index].hint);
        g_assert_cmpuint (ims_get (modem)->report_revision, ==, index + 1);
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (status_boolean (modem, "voice-available"));
        g_assert_false (status_boolean (modem, "sms-available"));
    }
    g_assert_cmpuint (environment.commands, ==, 0);
    stop (modem);
}

static void
test_eregrt_timers_are_passive_and_strict (void)
{
    GObject *modem = start ();
    Pecm30ImsRegistrationReport parsed = {0};
    const gchar *bad[] = { "+EREGRT: 1,2,3", "+EREGRT: 1,2,3,4,5", "+EREGRT: 1,2147483648,0,0",
                           "+EREGRT: 1,2,3,\"4\"", "+EREGRT: 1,2,3,4\r\n+CIREGU: 1,5" };

    for (guint index = 0; index < G_N_ELEMENTS (bad); index++)
        g_assert_false (pecm30_ims_registration_report_parse (bad[index], &parsed));
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        ImsRegistrationReport *report = &ims_get (modem)->reports[PECM30_IMS_REPORT_EREGRT];

        receive (modem, index, "+EREGRT: 1, 72, 0, -1");
        receive (modem, index, "+EREGRT: 1,2,3,4,5");
        g_assert_cmpuint (report->revision, ==, index + 1);
        g_assert_cmpstr (report->source_port, ==, port_names[index]);
        g_assert_cmpuint (report->report.integer_count, ==, 4);
        g_assert_cmpint (report->report.integers[1], ==, 72);
        g_assert_cmpint (report->report.integers[3], ==, -1);
    }
    g_assert_cmpuint (ims_get (modem)->revision, ==, 0);
    g_assert_false (status_boolean (modem, "registration-known"));
    g_assert_cmpuint (environment.commands, ==, 0);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    g_assert_cmpuint (ims_get (modem)->reports[PECM30_IMS_REPORT_EREGRT].revision, ==, 0);
    stop (modem);
}

static void
test_engine_is_not_registration (void)
{
    GObject *modem = start ();

    receive (modem, 2, "+EIMS: 1");
    receive (modem, 2, "+EIMCFLAG: 1");
    g_assert_false (status_boolean (modem, "registered"));
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 2, "+EIMS: 0");
    g_assert_false (status_boolean (modem, "registration-known"));
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 2, "+EIMCFLAG: 0");
    g_assert_false (status_boolean (modem, "registered"));
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 2, "+EIMSDEREG");
    g_assert_false (status_boolean (modem, "registered"));
    stop (modem);
}

static void
record_data_eif (MMPortSerialAt *port, GMatchInfo *match, MMBaseModem *owner)
{
    g_autofree gchar *line = g_match_info_fetch (match, 0);
    guint count = GPOINTER_TO_UINT (g_object_get_data (owner, "received"));

    g_assert_true (port == environment.ports[0] || port == environment.ports[3] || port == environment.ports[4]);
    g_assert_true (g_str_has_prefix (line, "\r\n+EIF:"));
    g_assert_true (g_str_has_suffix (line, "\r\n"));
    g_object_set_data (owner, "received", GUINT_TO_POINTER (count + 1));
}

static void
test_netagent_selection (void)
{
    GObject *modem = start ();
    Pecm30Ims *ims = ims_get (modem);
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GObject) other = g_object_new (G_TYPE_OBJECT, NULL);
    GObject *ports[] = { environment.ports[0], environment.ports[3], environment.ports[4] };
    g_autoptr(GVariant) status = NULL;
    g_autofree gchar *printed = NULL;
    const gchar *up = "+EIF: 100, ifup, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0";
    const gchar *next = "+EIF: 900, ifup, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0";

    receive (modem, 1, "+EDRETRY: \"ims\"");
    pecm30_ims_selection_begin (modem);
    receive (modem, 4, up);
    receive (modem, 0, "+EDRETRY: \"ims\"");
    receive (modem, 4, up);
    g_assert_cmpuint (ims->netagent_requests, ==, 0);
    receive (modem, 1, "+EDRETRY: \"ims\"");
    receive (modem, 3, up);
    receive (modem, 4, "+EIF: 100, ifup, 2, FE:80:00:01, 0");
    receive (modem, 4, "+EIF: 100, ifup, 1, 192.0.2.1, 0");
    g_assert_cmpuint (ims->netagent_requests, ==, 0);
    receive (modem, 4, up);
    g_assert_cmpuint (ims->netagent_open, ==, 100);
    receive (modem, 4, "+EIF: 100, ifdown, 0");
    receive (modem, 1, "+EDRETRY: \"\"");
    receive (modem, 4, next);
    g_assert_cmpuint (ims->netagent_open, ==, 0);
    receive (modem, 1, "+EDRETRY: \"ims\"");
    receive (modem, 4, next);
    g_assert_cmpuint (ims->netagent_open, ==, 900);
    receive (modem, 4, "+EIF: 900, ifdown, 0");
    g_assert_cmpuint (ims->netagent_open, ==, 0);
    g_assert_false (ims->netagent_conflict);
    g_assert_cmpuint (ims->netagent_requests, ==, 2);
    g_assert_cmpuint (ims->netagent_downs, ==, 2);
    status = pecm30_ims_snapshot (modem);
    printed = g_variant_print (status, TRUE);
    g_assert_nonnull (strstr (printed, "interface-up-request"));
    g_assert_null (strstr (printed, "FE:80"));
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_true (pecm30_ims_data_attach (modem, owner, ports, record_data_eif));
    g_assert_false (pecm30_ims_data_attach (modem, other, ports, record_data_eif));
    pecm30_ims_data_detach (modem, other);
    receive (modem, 4, up);
    receive (modem, 3, "+EIF: 100, mtu, 1440");
    receive (modem, 0, "+EIF: 100, ifup, 1, 192.0.2.1, 0");
    receive (modem, 1, up);
    g_assert_cmpuint (GPOINTER_TO_UINT (g_object_get_data (owner, "received")), ==, 3);
    g_assert_cmpuint (ims->netagent_requests, ==, 2);
    environment.ports[4] = g_object_new (G_TYPE_OBJECT, NULL);
    receive (modem, 4, next);
    g_assert_cmpuint (GPOINTER_TO_UINT (g_object_get_data (owner, "received")), ==, 3);
    pecm30_ims_data_detach (modem, owner);
    g_assert_false (pecm30_ims_data_attach (modem, owner, ports, record_data_eif));
    g_object_unref (environment.ports[4]);
    environment.ports[4] = ports[2];
    g_assert_true (pecm30_ims_data_attach (modem, owner, ports, record_data_eif));
    g_clear_object (&owner);
    receive (modem, 4, up);
    receive (modem, 4, "+EIF: 900, ifdown, 0");
    g_assert_true (ims->netagent_conflict);
    g_assert_cmpuint (ims->netagent_open, ==, 100);
    g_assert_cmpuint (environment.commands, ==, 0);
    stop (modem);
}

static void
test_selection_observation_ports (void)
{
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++) {
        GObject *modem = start ();
        g_autoptr(GVariant) status = NULL;
        g_autoptr(GVariant) observations = NULL;
        g_autoptr(GVariant) selected = NULL;
        g_autofree gchar *printed = NULL;
        const gchar *port;
        guint64 revision;

        receive (modem, index, "+EAPNINFO: EAPNSET, \"ims\", \"ims\", 1, 0, 0, \"IPv4v6\", \"IPv4v6\", 0");
        receive (modem, index, "+EAPNINFO: EAPNSET, \"private-apn\", \"ims\", 1, 0, 0, \"IPv4v6\", \"IPv4v6\", 0");
        receive (modem, index, "+EAPNINFO: EPDN, \"at\", 1, 4, \"IPv4v6\", 100, 20, 16, 21, 0");
        receive (modem, index, "+EAPNINFO: ERROR");
        receive (modem, index, "+EAPNINFO: EAPNACT=0,\"private-apn\",1,1,\"at\",0,0,\"IP\",0,0,0,0,0");
        receive (modem, index, "+EAPNINFO: EAPNACT=1,\"private-apn\",\"test\",1,\"at\",0,0,\"IP\",0,0,0,0,0,0,-1");
        g_assert_false (g_regex_match (environment.regex[index], "\r\n+EAPNSET: type rejected\r\n", 0, NULL));
        g_assert_false (g_regex_match (environment.regex[index], "\r\n+EAPNINFO: EAPNSET, \"ims\", \"ims\"\r\n", 0, NULL));
        g_assert_false (g_regex_match (environment.regex[index], "\r\n+EAPNINFO: EAPNSET, \"ims\", \"ims\", 1, 0, 0, \"IP\", \"IP\", 0, 1\r\n", 0, NULL));
        g_assert_false (g_regex_match (environment.regex[index], "\r\n+EAPNINFO: 0,\"unknown\"\r\n", 0, NULL));
        g_assert_cmpuint (ims_get (modem)->revision, ==, 0);
        status = pecm30_ims_snapshot (modem);
        observations = g_variant_lookup_value (status, "selection-reports", G_VARIANT_TYPE_VARDICT);
        g_assert_nonnull (observations);
        g_assert_true (g_variant_lookup (observations, "revision", "t", &revision));
        g_assert_cmpuint (revision, ==, 6);
        for (guint kind = 0; kind < 6; kind++) {
            static const gchar *keys[] = { "apn-ims-pair", "apn-other", "apn-epdn", "apn-error", "apn-act-0", "apn-act-1" };
            g_autoptr(GVariant) event = g_variant_lookup_value (observations, keys[kind], G_VARIANT_TYPE_VARDICT);
            gboolean fresh = TRUE;

            g_assert_nonnull (event);
            g_assert_true (g_variant_lookup (event, "revision", "t", &revision));
            g_assert_cmpuint (revision, ==, kind + 1);
            g_assert_true (g_variant_lookup (event, "since-start", "b", &fresh));
            g_assert_false (fresh);
        }
        selected = g_variant_lookup_value (observations, "apn-ims-pair", G_VARIANT_TYPE_VARDICT);
        g_assert_true (g_variant_lookup (selected, "revision", "t", &revision));
        g_assert_cmpuint (revision, ==, 1);
        g_assert_true (g_variant_lookup (selected, "source-port", "&s", &port));
        g_assert_cmpstr (port, ==, port_names[index]);
        printed = g_variant_print (status, TRUE);
        g_assert_null (strstr (printed, "private-apn"));
        g_assert_null (strstr (printed, "IPv4v6"));
        g_assert_false (status_boolean (modem, "registration-known"));
        g_assert_false (status_boolean (modem, "reject-known"));
        g_assert_cmpuint (environment.commands, ==, 0);
        stop (modem);
    }
}

static void
test_pdn_protocol_and_state (void)
{
    GObject *modem = start ();
    Pecm30ImsPdn pdn;
    const gchar *bad[] = { "+EIMSPDN: \"notify\",1,1,\"ims\"", "+EIMSPDN: \"notify\",1,0,\"ims\",2",
                          "+EIMSPDN: \"notify\",-1,1,\"ims\",2", "+EIMSPDN: \"notify\",2147483648,1,\"ims\",2",
                          "+EIMSPDN: \"reject\",-1,\"ims\"", "+EIMSPDN: \"init\",0" };

    for (guint index = 0; index < G_N_ELEMENTS (bad); index++)
        g_assert_false (pecm30_ims_pdn_parse (bad[index], &pdn));
    receive (modem, 5, "+EIMSPDN: \"notify\",11,1,\"ims\",2");
    pdn = *(Pecm30ImsPdn *) g_hash_table_lookup (ims_get (modem)->bearers, "ims");
    g_assert_cmpuint (pdn.aid, ==, 11);
    g_assert_true (pdn.active);
    g_assert_cmpint (pdn.interface_id, ==, 2);
    g_assert_false (status_boolean (modem, "registered"));
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 5, "+EIMSPDN: \"notify\",12,0,\"ims\"");
    pdn = *(Pecm30ImsPdn *) g_hash_table_lookup (ims_get (modem)->bearers, "ims");
    g_assert_cmpuint (pdn.aid, ==, 12);
    g_assert_false (pdn.active);
    g_assert_false (status_boolean (modem, "registration-known"));
    receive (modem, 5, "+EIMSPDN: \"reject\",38,\"ims\"");
    g_assert_true (status_boolean (modem, "reject-known"));
    receive (modem, 2, "+CIREGU: 1,5");
    receive (modem, 5, "+EIMSPDN: \"init\"");
    g_assert_false (status_boolean (modem, "registration-known"));
    g_assert_false (status_boolean (modem, "reject-known"));
    g_assert_cmpuint (g_hash_table_size (ims_get (modem)->bearers), ==, 0);
    g_assert_cmpuint (environment.commands, ==, 0);
    stop (modem);
}

static void
test_refresh_and_urc_race (void)
{
    GObject *modem = start ();

    pecm30_ims_refresh (modem, completed, NULL);
    reply ("+CIREG: 2,1,5");
    g_assert_true (environment.updated);
    g_assert_true (status_boolean (modem, "registered"));
    pecm30_ims_refresh (modem, completed, NULL);
    receive (modem, 1, "+CIREGU: 0");
    reply ("+CIREG: 2,1,5");
    g_assert_no_error (environment.error);
    g_assert_false (environment.updated);
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
test_refresh_error_and_owner_replacement (void)
{
    GObject *modem = start ();

    pecm30_ims_refresh (modem, completed, NULL);
    reply (NULL);
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&environment.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_false (status_boolean (modem, "registration-known"));
    pecm30_ims_refresh (modem, completed, NULL);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    reply ("+CIREG: 2,1,5");
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_false (status_boolean (modem, "registered"));
    stop (modem);
}

static void
test_busy_invalid_reply_and_dispose (void)
{
    GObject *modem = start ();

    pecm30_ims_refresh (modem, completed, NULL);
    pecm30_ims_refresh (modem, completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    reply ("+CIREG: 0,1,5\r\nOK");
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
    g_clear_error (&environment.error);
    g_assert_false (status_boolean (modem, "registration-known"));
    pecm30_ims_dispose (modem);
    g_assert_null (pecm30_ims_snapshot (modem));
    for (guint index = 0; index < G_N_ELEMENTS (port_names); index++)
        g_assert_null (environment.handlers[index]);
    stop (modem);
}

static void
test_bearer_table_is_bounded_without_confirmations (void)
{
    GObject *modem = start ();

    for (guint index = 0; index < 17; index++) {
        g_autofree gchar *line = g_strdup_printf ("+EIMSPDN: \"notify\",%u,1,\"test%u\",2", index, index);

        receive (modem, 5, line);
    }
    g_assert_cmpuint (g_hash_table_size (ims_get (modem)->bearers), ==, 16);
    g_assert_false (status_boolean (modem, "registered"));
    g_assert_cmpuint (environment.commands, ==, 0);
    stop (modem);
}

typedef struct {
    gboolean done;
    gboolean success;
    GError *error;
} BearerResult;

static void
bearer_done (GObject *modem, GAsyncResult *result, BearerResult *operation)
{
    operation->done = TRUE;
    operation->success = pecm30_ims_bearer_operation_finish (modem, result, &operation->error);
}

static void
bearer_enable (GObject *modem)
{
    BearerResult operation = { 0 };

    pecm30_ims_bearer_enable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",1");
    reply_on (1, "");
    g_assert_true (operation.done);
    g_assert_true (operation.success);
    g_assert_no_error (operation.error);
}

static void
bearer_disable (GObject *modem)
{
    BearerResult operation = { 0 };

    pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",0");
    reply_on (1, "");
    g_assert_true (operation.done);
    g_assert_true (operation.success);
    g_assert_no_error (operation.error);
}

static void
test_pcscf_request_protocol (void)
{
    Pecm30ImsPcscfRequest request = { 0 };
    Pecm30ImsPdn pdn = { .kind = PECM30_IMS_PDN_NOTIFY, .aid = 11 };
    g_autofree gchar *command = NULL;
    const gchar *bad[] = { "+EIMSPDIS: 2147483648,0,1,\"ccmni0\"", "+EIMSPDIS: 1,2,1,\"ccmni0\"",
                          "+EIMSPDIS: 1,0,-1,\"ccmni0\"", "+EIMSPDIS: 1,0,1,\"ccmni0\"\r\nOK",
                          "+EIMSPDIS: 1,0,1,\"ccmni0;AT+EIMS=1\"", "+EIMSPDIS: 1,0,1,\"ccmni0",
                          "+EIMSPDIS: 1,0,1,\"ccmni0\",0" };

    g_assert_true (pecm30_ims_pcscf_parse ("+EIMSPDIS: 17,0,2,\"ccmni0\"", &request));
    command = pecm30_ims_pcscf_default_command (&request);
    g_assert_cmpstr (command, ==, "+EIMSPDIS=17,2,0");
    g_assert_cmpstr (request.interface_id, ==, "ccmni0");
    g_assert_true (pecm30_ims_pcscf_parse ("+EIMSPDIS: 18,1,1,2", &request));
    g_assert_true (request.emergency);
    g_assert_cmpstr (request.interface_id, ==, "2");
    for (guint index = 0; index < G_N_ELEMENTS (bad); index++) {
        request.transaction = 99;
        g_assert_false (pecm30_ims_pcscf_parse (bad[index], &request));
        g_assert_cmpuint (request.transaction, ==, 99);
    }
    g_clear_pointer (&command, g_free);
    command = pecm30_ims_pdn_confirm_command (&pdn);
    g_assert_cmpstr (command, ==, "+EIMSPDN=\"confirm\",11,0");
    pdn.kind = PECM30_IMS_PDN_INIT;
    g_assert_null (pecm30_ims_pdn_confirm_command (&pdn));
}

static void
test_bearer_passive_and_explicit_subscription (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };

    receive (modem, 5, "+EIMSPDIS: 1,0,2,\"ccmni0\"");
    receive (modem, 5, "+EIMSPDN: \"notify\",11,1,\"ims\",2");
    g_assert_cmpuint (environment.commands, ==, 0);
    pecm30_ims_bearer_enable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    receive (modem, 1, "+EIMSPDN: \"init\"");
    receive (modem, 1, "+EIMSPDN: \"notify\",12,1,\"ims\",2");
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_false (operation.done);
    reply_on (1, "");
    g_assert_true (operation.success);
    g_assert_cmpuint (environment.commands, ==, 2);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, 1), ==, "+EIMSPDN=\"confirm\",12,0");
    receive (modem, 5, "+EIMSPDN: \"notify\",12,1,\"ims\",2");
    g_assert_cmpuint (environment.commands, ==, 2);
    receive (modem, 5, "+EIMSPDIS: 18,0,2,\"ccmni0\"");
    reply_on (1, "");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, 2), ==, "+EIMSPDIS=18,2,0");
    reply_on (1, "");
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 2);
    g_assert_false (status_boolean (modem, "registered"));
    bearer_disable (modem);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_PASSIVE);
    stop (modem);
}

static void
test_bearer_md_address_lists (void)
{
    const gchar *valid[] = {
        "0,0",
        "1,192.0.2.5,0",
        "0,1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.1",
        "1,192.0.2.5,1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.1",
        "2,192.0.2.5,192.0.2.255,2,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.2",
        "6,192.0.2.1,192.0.2.2,192.0.2.3,192.0.2.4,192.0.2.5,192.0.2.6,0",
        "0,6,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.1,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.2,"
        "0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.3,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.4,"
        "0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.5,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.6",
    };
    GObject *modem = start ();

    bearer_enable (modem);
    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        const gchar *type = index == 2 ? "emergency" : "ims";
        g_autofree gchar *line = g_strdup_printf ("+EIMSPDN: \"notify\", %u, 1, \"%s\",2,%s", 21 + index, type, valid[index]);
        g_autofree gchar *confirmation = g_strdup_printf ("+EIMSPDN=\"confirm\",%u,0", 21 + index);
        g_autoptr(GVariant) status = NULL;
        g_autofree gchar *text = NULL;
        guint before = environment.commands;

        receive (modem, 1, line);
        g_test_message ("MD layout %u: new confirmations=%u", index, environment.commands - before);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, before), ==, confirmation);
        receive (modem, 5, line);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        reply_on (1, "");
        g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, index + 1);
        g_assert_false (status_boolean (modem, "registered"));
        status = pecm30_ims_snapshot (modem);
        text = g_variant_print (status, TRUE);
        g_assert_null (strstr (text, "192.0.2."));
        g_assert_null (strstr (text, "32.1.13.184."));
    }
    bearer_disable (modem);
    stop (modem);
}

static void
test_bearer_malformed_address_lists (void)
{
    const gchar *invalid[] = {
        "", "0", "0,0,", "0,,0", "0,0,1", "-1,0", "1,0", "01,192.0.2.1,0", "0,1", "0,0;AT",
        "1,192.0.2,0", "1,192.0.2.1.1,0", "1,192.0.2.256,0", "1,192.0.2.000,0", "1,192.0.2.-1,0",
        "2,192.0.2.1,0", "0,1,2001:db8::1", "0,1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.1",
        "0,1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.1.2", "0,1,32.1.13.184.0.0.0.0.0.0.0.0.0.0.0.256",
        "7,0.0.0.1,0.0.0.2,0.0.0.3,0.0.0.4,0.0.0.5,0.0.0.6,0.0.0.7,0",
        "0,4,255.255.255.255.255.255.255.255.255.255.255.255.255.255.255.1,"
        "255.255.255.255.255.255.255.255.255.255.255.255.255.255.255.2,"
        "255.255.255.255.255.255.255.255.255.255.255.255.255.255.255.3,"
        "255.255.255.255.255.255.255.255.255.255.255.255.255.255.255.4",
    };
    GObject *modem = start ();
    Pecm30ImsPdn pdn = { .aid = 101 };

    bearer_enable (modem);
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        g_autofree gchar *line = g_strconcat ("+EIMSPDN: \"notify\", 21, 1, \"ims\",2,", invalid[index], NULL);

        g_assert_false (pecm30_ims_pdn_parse (line, &pdn));
        g_assert_cmpuint (pdn.aid, ==, 101);
        receive (modem, 1, line);
    }
    g_assert_false (pecm30_ims_pdn_parse ("+EIMSPDN: \"notify\",21,0,\"ims\",2,0,0", &pdn));
    g_assert_false (pecm30_ims_pdn_parse ("+EIMSPDN: \"notify\",21,1,\"unknown\",2,0,0", &pdn));
    g_assert_false (pecm30_ims_pdn_parse (NULL, &pdn));
    g_assert_false (pecm30_ims_pdn_parse ("+EIMSPDN: \"init\"", NULL));
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_cmpuint (g_hash_table_size (ims_get (modem)->bearers), ==, 0);
    bearer_disable (modem);
    stop (modem);
}

static void
test_bearer_address_conflict (void)
{
    GObject *modem = start ();

    bearer_enable (modem);
    receive (modem, 1, "+EIMSPDN: \"notify\", 21, 1, \"ims\",2,1,192.0.2.1,0");
    receive (modem, 5, "+EIMSPDN: \"notify\", 21, 1, \"ims\",2,1,192.0.2.2,0");
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    reply_on (1, "");
    g_assert_cmpuint (environment.commands, ==, 2);
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 0);
    stop (modem);
}

static void
test_bearer_epoch_barrier_and_redelivery (void)
{
    GObject *modem = start ();

    bearer_enable (modem);
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
    receive (modem, 5, "+EIMSPDN: \"notify\",2,1,\"ims\",2");
    receive (modem, 5, "+EIMSPDN: \"init\"");
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",3");
    reply_on (1, "");
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 0);
    g_assert_cmpuint (environment.commands, ==, 3);
    reply_on (1, "");
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 1);
    g_assert_cmpuint (ims_bearer_get (modem)->discarded, ==, 2);
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",3");
    reply_on (1, "");
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 2);
    bearer_disable (modem);
    stop (modem);
}

static void
test_bearer_timeout_has_no_retry_or_false_unsubscribe (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };

    bearer_enable (modem);
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
    receive (modem, 5, "+EIMSPDIS: 18,0,2,\"ccmni0\"");
    reply_on (1, NULL);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    receive (modem, 5, "+EIMSPDN: \"notify\",2,1,\"ims\",2");
    pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (operation.done);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&operation.error);
    g_assert_true (ims_bearer_get (modem)->notification_mode_uncertain);
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
test_bearer_conflicting_transactions_fail_closed (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        GObject *modem = start ();

        bearer_enable (modem);
        if (scenario == 0) {
            receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
            receive (modem, 5, "+EIMSPDN: \"notify\",1,0,\"ims\"");
        } else {
            receive (modem, 5, "+EIMSPDIS: 18,0,2,\"ccmni0\"");
            receive (modem, 5, "+EIMSPDIS: 18,0,3,\"ccmni0\"");
        }
        g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
        reply_on (1, "");
        g_assert_cmpuint (environment.commands, ==, 2);
        g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 0);
        stop (modem);
    }
}

static void
test_bearer_ack_queue_bound (void)
{
    GObject *modem = start ();

    bearer_enable (modem);
    for (guint index = 0; index < 33; index++) {
        g_autofree gchar *line = g_strdup_printf ("+EIMSPDN: \"notify\",%u,1,\"ims\",2", index);

        receive (modem, 5, line);
    }
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    g_assert_cmpuint (g_queue_get_length (&ims_bearer_get (modem)->replies), ==, 31);
    reply_on (1, "");
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
test_bearer_dispose_never_revives_an_old_owner (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };
    BearerResult reacquire = { 0 };

    pecm30_ims_bearer_enable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    reply_on (1, "");
    g_assert_true (operation.done);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&operation.error);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_PASSIVE);
    g_assert_false (ims_bearer_get (modem)->write_pending);
    g_assert_cmpuint (environment.commands, ==, 1);
    g_assert_true (environment.lease_record);
    pecm30_ims_bearer_enable (modem, (GAsyncReadyCallback) bearer_done, &reacquire);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (reacquire.error, G_IO_ERROR, G_IO_ERROR_EXISTS);
    g_clear_error (&reacquire.error);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    g_assert_cmpuint (environment.commands, ==, 1);
    stop (modem);
}

static void
test_bearer_stop_drains_existing_ack (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };

    bearer_enable (modem);
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
    pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    g_assert_false (operation.done);
    receive (modem, 5, "+EIMSPDN: \"notify\",2,1,\"ims\",2");
    reply_on (1, "");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, 2), ==, "+EIMSPDN=\"onoff\",0");
    reply_on (1, "");
    g_assert_true (operation.success);
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 1);
    g_assert_cmpuint (ims_bearer_get (modem)->discarded, ==, 1);
    stop (modem);
}

static void
test_bearer_and_registration_use_independent_ports (void)
{
    GObject *modem = start ();

    bearer_enable (modem);
    receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
    pecm30_ims_refresh (modem, completed, NULL);
    g_assert_nonnull (environment.command[0]);
    g_assert_nonnull (environment.command[1]);
    reply ("+CIREG: 2,0,0");
    reply_on (1, "");
    g_assert_true (environment.updated);
    g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 1);
    bearer_disable (modem);
    stop (modem);
}

static void
test_bearer_lease_changes_block_all_further_writes (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        GObject *modem = start ();

        bearer_enable (modem);
        receive (modem, 5, "+EIMSPDN: \"notify\",1,1,\"ims\",2");
        if (scenario == 0)
            environment.lease_valid = FALSE;
        else
            environment.binding = "replaced-modem-generation";
        reply_on (1, "");
        g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
        g_assert_cmpuint (ims_bearer_get (modem)->acknowledged, ==, 0);
        g_assert_cmpuint (environment.commands, ==, 2);
        g_assert_true (environment.lease_record);
        stop (modem);
    }
}

static void
test_passive_disable_and_missing_channel_do_not_create_proof (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };
    BearerResult enable = { 0 };
    GObject *port = g_steal_pointer (&environment.ports[5]);

    pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    pecm30_ims_bearer_enable (modem, (GAsyncReadyCallback) bearer_done, &enable);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED);
    g_assert_error (enable.error, G_IO_ERROR, G_IO_ERROR_NOT_SUPPORTED);
    g_clear_error (&operation.error);
    g_clear_error (&enable.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.lease_record);
    environment.ports[5] = port;
    stop (modem);
}

static void
test_failed_unsubscribe_keeps_durable_intent (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };

    bearer_enable (modem);
    pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
    reply_on (1, NULL);
    g_assert_true (operation.done);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&operation.error);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    g_assert_true (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
control_done (GObject *modem, GAsyncResult *result, BearerResult *operation)
{
    operation->done = TRUE;
    operation->success = pecm30_ims_control_operation_finish (modem, result, &operation->error);
}

static void
shutdown_done (GObject *modem, GAsyncResult *result, BearerResult *operation)
{
    operation->done = TRUE;
    operation->success = disable_with_ims_finish (modem, result, &operation->error);
}

static Pecm30ImsConfig
control_profile (void)
{
    return (Pecm30ImsConfig) { .version = 999, .volte = TRUE, .vonr = TRUE, .sms = TRUE, .enabled = TRUE };
}

static void
test_submission_disable_interlock (void)
{
    GObject *modem = start ();
    BearerResult first = { 0 };
    BearerResult second = { 0 };

    g_assert_true (pecm30_ims_command_claim (modem, &first, NULL));
    g_assert_false (pecm30_ims_submit_allowed (modem));
    pecm30_ims_command_release (modem, &first);
    g_assert_true (pecm30_ims_submit_allowed (modem));
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &first);
    g_assert_false (pecm30_ims_submit_allowed (modem));
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &second);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (first.done && first.success);
    g_assert_error (second.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
    g_assert_true (pecm30_ims_submit_allowed (modem));
    g_clear_error (&second.error);
    stop (modem);
}

static void
test_control_submission_overlap (void)
{
    for (guint phase = 0; phase < 3; phase++) {
        GObject *modem = start ();
        BearerResult operation = { 0 };
        Pecm30ImsConfig profile = control_profile ();

        environment.sms_submit_active = TRUE;
        if (phase == 0)
            pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &operation);
        else if (phase == 1)
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &operation);
        else
            disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &operation);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
        g_assert_false (environment.configuration_record || environment.lease_record);
        g_assert_true (operation.done && !operation.success);
        g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_clear_error (&operation.error);
        stop (modem);
    }
}

static void
control_start_to_config_command (GObject *modem, BearerResult *operation)
{
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, operation);
    g_assert_false (environment.configuration_record);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    reply_on (1, prerequisite_responses[0]);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",1");
    reply_on (1, "");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG=2");
    reply ("");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSRCS=0,0");
    reply ("");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSCFG=3,0,0,0,1,1");
    g_assert_cmpuint (ims_control_get (modem)->config.version, ==, 3);
    g_assert_false (operation->done);
}

static void
test_control_replaced_port (void)
{
    for (guint phase = 0; phase < 3; phase++) {
        GObject *modem = start ();
        BearerResult operation = { 0 };
        guint index = phase == 0 ? 2 : 5;
        GObject *original = environment.ports[index];
        guint before;

        if (phase == 2) {
            bearer_enable (modem);
            pecm30_ims_bearer_disable (modem, (GAsyncReadyCallback) bearer_done, &operation);
        } else
            control_start_to_config_command (modem, &operation);
        before = environment.commands;
        environment.ports[index] = g_object_new (G_TYPE_OBJECT, NULL);
        reply_on (phase == 2 ? 1 : 0, "");
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (operation.done && !operation.success);
        g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        g_assert_true (environment.lease_record);
        if (phase == 2)
            g_assert_true (environment.notification_busy);
        else
            g_assert_true (environment.configuration_record && environment.configuration_busy);
        g_clear_error (&operation.error);
        g_object_unref (environment.ports[index]);
        environment.ports[index] = original;
        stop (modem);
    }
}

static void
control_register (GObject *modem, BearerResult *operation)
{
    control_start_to_config_command (modem, operation);
    reply ("");
    reply ("+CIREG: 2,1,5");
    g_assert_true (operation->done);
    g_assert_true (operation->success);
    g_assert_no_error (operation->error);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_REGISTERED);
}

static void
control_reach_apn (GObject *modem, BearerResult *operation)
{
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, operation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    reply_on (1, prerequisite_responses[0]);
    g_assert_cmpuint (environment.apn_preparations, ==, 1);
    g_assert_true (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 5);
}

static void
test_control_apn_failure_keeps_config_intent_without_activation (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };

    environment.apn_fail = TRUE;
    control_reach_apn (modem, &operation);
    g_assert_true (operation.done);
    g_assert_false (operation.success);
    g_assert_nonnull (operation.error);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_false (ims_control_get (modem)->configuration_attempted);
    g_assert_false (ims_control_get (modem)->report_attempted);
    g_assert_false (status_boolean (modem, "registered"));
    g_clear_error (&operation.error);
    stop (modem);
}

static void
test_control_stop_during_apn_waits_without_subscribing (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult shutdown = { 0 };
    GTask *task;

    environment.apn_hold = TRUE;
    control_reach_apn (modem, &activation);
    g_assert_true (ims_control_get (modem)->apn_pending);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
    g_assert_false (shutdown.done);
    g_assert_cmpuint (environment.commands, ==, 5);
    task = g_steal_pointer (&environment.apn_task);
    g_task_return_boolean (task, TRUE);
    g_object_unref (task);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (shutdown.done && shutdown.success);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 5);
    g_assert_false (ims_control_get (modem)->configuration_attempted);
    g_clear_error (&activation.error);
    stop (modem);
}

static void
test_control_deadline_aborts_apn_without_blind_cleanup (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };
    ImsControlContext *context;

    environment.apn_hold = TRUE;
    control_reach_apn (modem, &operation);
    context = ims_control_context_new (ims_control_get (modem));
    ims_control_cancel_deadline (ims_control_get (modem));
    ims_control_deadline (context);
    ims_control_context_free (context);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_assert_null (environment.apn_task);
    g_assert_true (environment.apn_uncertain);
    g_assert_true (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 5);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_clear_error (&operation.error);
    stop (modem);
}

static void
test_control_apn_unknown_blocks_start_and_recovery_before_at (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult recovery = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    environment.apn_uncertain = TRUE;
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (activation.done);
    g_assert_nonnull (activation.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (recovery.done);
    g_assert_nonnull (recovery.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.configuration_record);
    g_clear_error (&activation.error);
    g_clear_error (&recovery.error);
    stop (modem);
}

static void
test_control_competing_apn_before_claim_is_retryable (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult shutdown = { 0 };
    BearerResult retry = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    environment.apn_other_busy = TRUE;
    reply_on (1, prerequisite_responses[0]);
    g_assert_true (activation.done && !activation.success);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_STOPPED);
    g_assert_false (environment.configuration_record || environment.lease_record);
    g_assert_cmpuint (environment.apn_preparations, ==, 0);
    g_assert_cmpuint (environment.commands, ==, 5);
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (shutdown.done && !shutdown.success);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_STOPPED);
    environment.apn_other_busy = FALSE;
    control_register (modem, &retry);
    g_clear_error (&activation.error);
    g_clear_error (&shutdown.error);
    stop (modem);
}

static void
test_control_own_apn_receipt_survives_competing_transaction (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    GTask *task;

    environment.apn_hold = TRUE;
    control_reach_apn (modem, &activation);
    task = g_steal_pointer (&environment.apn_task);
    g_task_return_boolean (task, TRUE);
    g_object_unref (task);
    environment.apn_other_busy = TRUE;
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_PREPARING);
    g_assert_true (ims_control_get (modem)->bearer_pending);
    reply_on (1, "");
    reply ("");
    reply ("");
    reply ("");
    reply ("+CIREG: 2,1,5");
    g_assert_true (activation.success);
    g_assert_true (environment.apn_other_busy);
    stop (modem);
}

static void
control_finish_stop (GObject *modem, gboolean event_before_ack)
{
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSCFG=0,0,0,0,0,0");
    if (event_before_ack)
        receive (modem, 1, "+EIMCFLAG: 0");
    reply ("");
    if (!event_before_ack) {
        g_assert_null (environment.command[0]);
        receive (modem, 1, "+EIMCFLAG: 0");
    }
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
    reply ("+CIREG: 2,0,0");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG=0");
    reply ("");
    reply ("+CIREG: 0,0,0");
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",0");
    reply_on (1, "");
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_true (ims_control_get (modem)->off_proved);
    g_assert_false (pecm30_ims_control_needs_stop (modem));
}

static void
control_fire_deadline (GObject *modem)
{
    ImsControl *control = ims_control_get (modem);
    ImsControlContext *context = ims_control_context_new (control);

    ims_control_cancel_deadline (control);
    ims_control_deadline (context);
    ims_control_context_free (context);
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
test_control_stop_with_foreign_apn_busy_does_not_fault_or_disable (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 }, shutdown = { 0 }, retry = { 0 };

    control_register (modem, &activation);
    environment.apn_other_busy = TRUE;
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);
    receive (modem, 1, "+EIMCFLAG: 0");
    reply ("");
    reply ("+CIREG: 2,0,0");
    reply ("");
    reply ("+CIREG: 0,0,0");
    reply_on (1, "");
    g_assert_true (shutdown.done && !shutdown.success);
    g_assert_nonnull (shutdown.error);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_STOPPED);
    g_assert_false (environment.configuration_record || environment.lease_record);
    g_assert_true (environment.apn_other_busy);
    environment.apn_other_busy = FALSE;
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &retry);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (retry.done && retry.success);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
    g_clear_error (&shutdown.error);
    stop (modem);
}

static void
test_control_disable_rechecks_apn_after_cleanup_callback (void)
{
    GObject *modem = start ();
    BearerResult shutdown = { 0 };
    GTask *inner = g_task_new (modem, NULL, NULL, NULL);
    GTask *outer = g_task_new (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);

    g_task_return_boolean (inner, TRUE);
    environment.apn_other_busy = TRUE;
    ims_before_modem_disable_ready (modem, G_ASYNC_RESULT (inner), outer);
    g_object_unref (inner);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
    g_clear_error (&shutdown.error);
    stop (modem);
}

static void
reject_on (guint slot, GQuark domain, gint code)
{
    GTask *task = g_steal_pointer (&environment.command[slot]);

    g_task_return_new_error (task, domain, code, "synthetic command rejection");
    environment.callback[slot] (g_task_get_source_object (task), G_ASYNC_RESULT (task), environment.user_data[slot]);
    g_object_unref (task);
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
test_control_passive_stop_never_means_engine_off (void)
{
    GObject *modem = start ();
    BearerResult operation = { 0 };
    BearerResult shutdown = { 0 };

    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &operation);
    disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (operation.success);
    g_assert_true (shutdown.success);
    g_assert_false (ims_control_get (modem)->off_proved);
    g_assert_false (environment.configuration_record);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
    stop (modem);
}

static void
test_control_full_registration_and_ordered_stop (void)
{
    for (guint event_before_ack = 0; event_before_ack < 2; event_before_ack++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult deactivation = { 0 };

        g_assert_true (pecm30_ims_submit_allowed (modem));
        control_register (modem, &activation);
        g_assert_true (pecm30_ims_submit_allowed (modem));
        receive (modem, 1, "+CIREGU: 0");
        g_assert_false (pecm30_ims_submit_allowed (modem));
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
        receive (modem, 1, "+CIREGU: 1,5");
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_REGISTERED);
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
        g_assert_false (deactivation.done);
        g_assert_false (pecm30_ims_submit_allowed (modem));
        control_finish_stop (modem, event_before_ack);
        g_assert_true (pecm30_ims_submit_allowed (modem));
        g_assert_true (deactivation.done);
        g_assert_true (deactivation.success);
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_STOPPED);
        for (guint index = 0; index < environment.wire->len; index++)
            g_assert_false (g_str_has_prefix (g_ptr_array_index (environment.wire, index), "+EIMS="));
        stop (modem);
    }
}

static void
test_control_configuration_ack_is_not_registration (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };

    control_start_to_config_command (modem, &activation);
    reply ("");
    reply ("+CIREG: 2,0,0");
    receive (modem, 2, "+EIMCFLAG: 1");
    receive (modem, 2, "+CIREGU: 1");
    g_assert_false (activation.done);
    receive (modem, 2, "+CIREGU: 1,1");
    g_assert_false (activation.done);
    receive (modem, 2, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (activation.success);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    control_finish_stop (modem, TRUE);
    stop (modem);
}

static void
test_control_registration_timeout_rolls_back_once (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };

    control_start_to_config_command (modem, &activation);
    reply ("");
    reply ("+CIREG: 2,0,0");
    receive (modem, 2, "+ESIPREGINFO: 1,\"private\",\"\",REGISTER,200,\"\",\"\"");
    receive (modem, 2, "+EIMSREGRESP: 1,\"private\",200,\"\"");
    receive (modem, 2, "+EIMSREGURI: 1,\"private\",1");
    receive (modem, 2, "+EIMSUI: 1");
    receive (modem, 2, "+EIREG: 1,0,1,0,0,10,0,4");
    g_assert_false (activation.done);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
    g_assert_false (status_boolean (modem, "registered"));
    control_fire_deadline (modem);
    g_assert_false (activation.done);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_STOPPING);
    control_finish_stop (modem, FALSE);
    g_assert_true (activation.done);
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&activation.error);
    stop (modem);
}

static void
test_control_missing_off_event_retains_intent_and_blocks_adoption (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };
    BearerResult reacquire = { 0 };
    Pecm30ImsConfig profile = control_profile ();
    guint before;

    control_register (modem, &activation);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    reply ("");
    receive (modem, 2, "+EIMSREGRESP: 1,\"private\",200,\"\"");
    receive (modem, 2, "+EIMSREGURI: 1,\"private\",0");
    receive (modem, 2, "+EIMSUI: 0");
    receive (modem, 2, "+EIREG: 0,0,0,0,0,10,0,4");
    g_assert_false (deactivation.done);
    g_assert_false (ims_control_get (modem)->off_seen);
    g_assert_false (ims_control_get (modem)->off_proved);
    before = environment.commands;
    control_fire_deadline (modem);
    g_assert_error (deactivation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&deactivation.error);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    receive (modem, 2, "+EIREG: 0,0,0,0,0,10,0");
    g_assert_false (ims_control_get (modem)->off_proved);
    g_assert_cmpuint (environment.commands, ==, before);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &reacquire);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    g_assert_error (reacquire.error, G_IO_ERROR, G_IO_ERROR_EXISTS);
    g_clear_error (&reacquire.error);
    g_assert_cmpuint (environment.commands, ==, before + 4);
    g_assert_true (environment.configuration_record);
    stop (modem);
}

static void
test_control_pending_timeout_never_writes_after_late_result (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    guint before;

    control_start_to_config_command (modem, &activation);
    before = environment.commands;
    control_fire_deadline (modem);
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&activation.error);
    reply ("");
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    stop (modem);
}

static void
test_control_definite_rejection_and_unknown_timeout_differ (void)
{
    for (guint synchronized = 0; synchronized < 2; synchronized++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        guint before;

        control_start_to_config_command (modem, &activation);
        before = environment.commands;
        reject_on (0, synchronized ? MM_MOBILE_EQUIPMENT_ERROR : G_IO_ERROR, synchronized ? 100 : G_IO_ERROR_TIMED_OUT);
        if (synchronized) {
            g_assert_cmpuint (environment.commands, ==, before + 1);
            control_finish_stop (modem, TRUE);
            g_assert_error (activation.error, MM_MOBILE_EQUIPMENT_ERROR, 100);
        } else {
            g_assert_cmpuint (environment.commands, ==, before);
            g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_assert_true (environment.configuration_record);
        }
        g_clear_error (&activation.error);
        stop (modem);
    }
}

static void
test_control_generation_or_record_change_prevents_followup (void)
{
    for (guint generation = 0; generation < 2; generation++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        guint before;

        control_start_to_config_command (modem, &activation);
        before = environment.commands;
        if (generation)
            environment.binding = "replaced-modem-generation";
        else
            environment.configuration_valid = FALSE;
        reject_on (0, MM_MOBILE_EQUIPMENT_ERROR, 100);
        g_assert_false (activation.success);
        g_assert_nonnull (activation.error);
        g_clear_error (&activation.error);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (environment.configuration_record);
        stop (modem);
    }
}

static void
test_control_disposed_owner_cannot_configure_a_new_owner (void)
{
    for (guint configured = 0; configured < 2; configured++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        Pecm30ImsConfig profile = control_profile ();
        guint before;

        if (configured)
            control_start_to_config_command (modem, &activation);
        else
            pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
        before = environment.commands;
        pecm30_ims_dispose (modem);
        pecm30_ims_setup (modem);
        reply (configured ? "" : prerequisite_responses[0]);
        g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_clear_error (&activation.error);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_PASSIVE);
        g_assert_cmpint (environment.configuration_record, ==, configured);
        stop (modem);
    }
}

static void
test_control_notification_fault_invalidates_active_controller (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    guint before;

    control_register (modem, &activation);
    receive (modem, 5, "+EIMSPDN: \"notify\",15,1,\"ims\",2");
    before = environment.commands;
    reply_on (1, NULL);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    stop (modem);
}

static void
test_control_shutdown_precedes_ereg_and_never_fakes_release (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult shutdown = { 0 };

        control_register (modem, &activation);
        disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);
        g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
        if (failure) {
            reply ("");
            control_fire_deadline (modem);
            g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_clear_error (&shutdown.error);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
            g_assert_true (environment.configuration_record);
        } else {
            control_finish_stop (modem, TRUE);
            g_assert_true (shutdown.success);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
        }
        stop (modem);
    }
}

static void
control_fire_recheck (GObject *modem)
{
    ImsControl *control = ims_control_get (modem);
    guint id = control->registration_recheck;
    GSource *timer;

    g_assert_cmpuint (id, !=, 0);
    timer = g_main_context_find_source_by_id (NULL, id);
    g_assert_nonnull (timer);
    g_source_set_ready_time (timer, 0);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_null (g_main_context_find_source_by_id (NULL, id));
    g_assert_cmpuint (control->registration_recheck, ==, 0);
}

static void
test_control_late_registration_has_bounded_readback (void)
{
    for (guint registered = 0; registered < 2; registered++) {
        GObject *modem = start ();
        ImsControl *control = ims_control_get (modem);
        BearerResult activation = { 0 }, shutdown = { 0 };
        guint before, deadline;

        control_start_to_config_command (modem, &activation);
        reply ("");
        receive (modem, 2, "+EIREG: 0,0,0,0,0,10,0,4");
        reply ("+CIREG: 2,0,0");
        before = environment.commands;
        deadline = control->deadline;
        for (guint index = 0; index < 2; index++) {
            g_assert_false (activation.done);
            g_assert_cmpuint (control->deadline, ==, deadline);
            control_fire_recheck (modem);
            g_assert_cmpuint (environment.commands, ==, before + index + 1);
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG?");
            g_assert_cmpuint (control->registration_rechecks_sent, ==, index + 1);
            if (!index) {
                receive (modem, 2, "+CIREGU: 0");
                reply ("+CIREG: 2,1,5");
                g_assert_false (status_boolean (modem, "registered"));
            } else
                reply (registered ? "+CIREG: 2,1,5" : "+CIREG: 2,1,1");
        }
        g_assert_cmpuint (control->registration_recheck, ==, 0);
        g_assert_cmpuint (environment.apn_preparations, ==, 1);
        g_assert_cmpint (activation.success, ==, registered);
        if (registered) {
            g_assert_cmpuint (control->deadline, ==, 0);
            g_assert_true (status_boolean (modem, "sms-available"));
            receive (modem, 2, "+CIREGU: 0");
            g_assert_cmpuint (control->registration_recheck, ==, 0);
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
        } else {
            g_assert_false (activation.done);
            g_assert_cmpuint (control->deadline, ==, deadline);
            control_fire_deadline (modem);
        }
        control_finish_stop (modem, FALSE);
        if (registered)
            g_assert_true (shutdown.success);
        else {
            g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_clear_error (&activation.error);
        }
        stop (modem);
    }
}

static void
test_control_recheck_never_outlives_start (void)
{
    for (guint action = 0; action < 5; action++) {
        GObject *modem = start ();
        ImsControl *control = ims_control_get (modem);
        BearerResult activation = { 0 }, shutdown = { 0 };
        guint timer, before;

        control_start_to_config_command (modem, &activation);
        reply ("");
        reply ("+CIREG: 2,0,0");
        timer = control->registration_recheck;
        before = environment.commands;
        g_assert_cmpuint (timer, !=, 0);
        if (action == 0) {
            receive (modem, 2, "+CIREGU: 1,5");
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_true (activation.success);
            g_assert_null (g_main_context_find_source_by_id (NULL, timer));
        } else if (action == 1) {
            GSource *deadline = g_main_context_find_source_by_id (NULL, control->deadline);

            g_source_set_ready_time (deadline, g_get_monotonic_time () + 6 * G_USEC_PER_SEC);
            control_fire_recheck (modem);
            g_assert_cmpuint (environment.commands, ==, before);
        } else if (action == 2)
            control_fire_recheck (modem);
        else if (action == 3) {
            pecm30_ims_control_dispose (modem);
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_null (g_main_context_find_source_by_id (NULL, timer));
            g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            g_clear_error (&activation.error);
            g_assert_cmpuint (environment.commands, ==, before);
            stop (modem);
            continue;
        }
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
        if (action == 2) {
            receive (modem, 2, "+CIREGU: 1,5");
            g_assert_cmpuint (environment.commands, ==, before + 1);
            g_assert_false (activation.done);
            reply ("+CIREG: 2,1,5");
        }
        g_assert_null (g_main_context_find_source_by_id (NULL, timer));
        control_finish_stop (modem, TRUE);
        g_assert_true (shutdown.success);
        if (action) {
            g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            g_clear_error (&activation.error);
        }
        stop (modem);
    }
}

static void
test_control_voice_withdrawal_before_enable (void)
{
    const gchar *responses[] = { "+CIREP: 1,1", "+CIREG: 0,0,0", prerequisite_responses[0], "", "", "" };

    for (guint phase = 0; phase < G_N_ELEMENTS (responses); phase++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        Pecm30ImsConfig profile = control_profile ();
        guint before;

        pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
        reply (prerequisite_responses[0]);
        reply (prerequisite_responses[1]);
        for (guint index = 0; index < phase; index++)
            reply_on (index == 2 || index == 3, responses[index]);
        before = environment.commands;
        receive (modem, 1, "+CIREPI: 0,1");
        receive (modem, 2, "+CIREPI: 1,0");
        g_assert_false (activation.done);
        g_assert_cmpuint (environment.commands, ==, before);
        reply_on (phase == 2 || phase == 3, responses[phase]);
        if (phase >= 4) {
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG=0");
            reply ("");
            reply ("+CIREG: 0,0,0");
        }
        if (phase >= 3) {
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",0");
            reply_on (1, "");
        }
        g_assert_true (activation.done);
        g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_NOT_SUPPORTED);
        g_clear_error (&activation.error);
        g_assert_false (environment.configuration_record || environment.lease_record);
        g_assert_false (ims_control_get (modem)->configuration_attempted);
        g_assert_cmpuint (environment.apn_preparations, ==, phase >= 3 ? 1 : 0);
        for (guint index = 0; index < environment.wire->len; index++)
            g_assert_false (g_str_has_prefix (g_ptr_array_index (environment.wire, index), "+EIMSCFG="));
        stop (modem);
    }
}

static void
test_control_vops_withdrawal_during_apn_waits_for_receipt (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    GTask *task;

    environment.apn_hold = TRUE;
    control_reach_apn (modem, &activation);
    receive (modem, 1, "+CIREPI: 0");
    g_assert_false (activation.done);
    g_assert_true (environment.configuration_record);
    task = g_steal_pointer (&environment.apn_task);
    g_task_return_boolean (task, TRUE);
    g_object_unref (task);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_NOT_SUPPORTED);
    g_clear_error (&activation.error);
    g_assert_false (environment.configuration_record || environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 5);
    stop (modem);
}

static void
test_control_vops_loss_does_not_cancel_sms_or_modify_active_registration (void)
{
    for (guint sms_only = 0; sms_only < 2; sms_only++) {
        GObject *modem = start ();
        BearerResult activation = { 0 }, shutdown = { 0 };
        guint before;

        if (sms_only) {
            Pecm30ImsConfig profile = { .enabled = TRUE, .sms = TRUE };

            pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
            reply (prerequisite_responses[0]);
            reply (prerequisite_responses[1]);
            receive (modem, 1, "+CIREPI: 0,0");
            reply ("+CIREP: 1,0");
            reply ("+CIREG: 0,0,0");
            reply_on (1, prerequisite_responses[0]);
            reply_on (1, "");
            reply ("");
            reply ("");
        } else
            control_start_to_config_command (modem, &activation);
        receive (modem, 1, "+CIREPI: 0,0");
        reply ("");
        reply (sms_only ? "+CIREG: 2,1,4" : "+CIREG: 2,1,5");
        g_assert_true (activation.success);
        before = environment.commands;
        receive (modem, 1, "+CIREPI: 0");
        g_assert_true (status_boolean (modem, "registered"));
        g_assert_true (status_boolean (modem, "sms-available"));
        g_assert_false (ims_control_get (modem)->off_proved);
        g_assert_cmpuint (environment.commands, ==, before);
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
        control_finish_stop (modem, TRUE);
        g_assert_true (shutdown.success);
        stop (modem);
    }
}

static void
test_registration_indications_never_confirm_start_or_stop (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 }, shutdown = { 0 };
    guint before;

    control_start_to_config_command (modem, &activation);
    reply ("");
    before = environment.commands;
    receive (modem, 1, "+EIRS: 0");
    receive (modem, 1, "+EIREG: 0,0,0,0,0,10,0,4");
    reply ("+CIREG: 2,0,0");
    receive (modem, 1, "+CIREPI: 1,0");
    receive (modem, 1, "+EIRS: 1,2");
    g_assert_cmpuint (ims_get (modem)->report_revision, ==, 2);
    g_assert_cmpint (ims_get (modem)->reports[PECM30_IMS_REPORT_EIRS].report.integers[0], ==, 0);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_false (activation.done || status_boolean (modem, "registered"));
    receive (modem, 1, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (activation.success);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
    before = environment.commands;
    receive (modem, 1, "+EIDRS: 0");
    receive (modem, 1, "+EIREG: 0,0,0,0,0,10,0,3");
    receive (modem, 1, "+EIREG: 0,0,0,0,0,10,0,1");
    receive (modem, 1, "+EIDRS: 2147483648");
    g_assert_cmpuint (ims_get (modem)->report_revision, ==, 5);
    g_assert_cmpuint (ims_get (modem)->reports[PECM30_IMS_REPORT_EIDRS].revision, ==, 3);
    g_assert_false (shutdown.done || ims_control_get (modem)->off_seen || ims_control_get (modem)->off_proved);
    g_assert_cmpuint (environment.commands, ==, before);
    control_finish_stop (modem, FALSE);
    g_assert_true (shutdown.success);
    stop (modem);
}

static void
test_control_registration_waits_for_query_terminal (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult deactivation = { 0 };

        control_start_to_config_command (modem, &activation);
        reply ("");
        receive (modem, 2, "+CIREGU: 1,5");
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_false (activation.done);
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
        if (failure) {
            reject_on (0, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
            g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
            g_assert_true (environment.configuration_record);
            g_clear_error (&activation.error);
        } else {
            reply ("+CIREG: 2,0,0");
            g_assert_true (activation.success);
            g_assert_true (status_boolean (modem, "registered"));
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
            control_finish_stop (modem, TRUE);
            g_assert_true (deactivation.success);
        }
        stop (modem);
    }
}

static void
test_control_registration_query_does_not_override_newer_urc (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };

    control_start_to_config_command (modem, &activation);
    reply ("");
    receive (modem, 2, "+CIREGU: 0");
    reply ("+CIREG: 2,1,5");
    g_assert_false (activation.done);
    receive (modem, 2, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_true (activation.success);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    receive (modem, 2, "+EIMCFLAG: 0");
    reply ("");
    receive (modem, 2, "+CIREGU: 1,5");
    reply ("+CIREG: 2,0,0");
    g_assert_false (deactivation.success);
    g_assert_nonnull (deactivation.error);
    g_clear_error (&deactivation.error);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    stop (modem);
}

static void
test_control_registration_revokes_shutdown_through_unsubscribe (void)
{
    for (guint boundary = 0; boundary < 6; boundary++) {
        GObject *modem = start ();
        BearerResult activation = { 0 }, shutdown = { 0 };
        ImsControl *control = ims_control_get (modem);
        guint before;

        control_register (modem, &activation);
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
        receive (modem, 1, "+EIMCFLAG: 0");
        if (boundary >= 1)
            reply ("");
        if (boundary >= 2)
            reply ("+CIREG: 2,0,0");
        if (boundary >= 3)
            reply ("");
        if (boundary == 5) {
            receive (modem, 5, "+EIMSPDIS: 13,0,2,\"ccmni0\"");
            receive (modem, 5, "+EIMSPDIS: 14,0,2,\"ccmni0\"");
        }
        if (boundary >= 4)
            reply ("+CIREG: 0,0,0");
        before = environment.commands;
        receive (modem, 3, "+CIREGU: 1,5");
        receive (modem, 4, "+CIREGU: 0");
        receive (modem, 1, "+EIMCFLAG: 0");
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_false (shutdown.done);
        if (boundary < 4) {
            receive (modem, 5, "+EIMSPDIS: 15,0,2,\"ccmni0\"");
            reply (boundary == 1 ? "+CIREG: 2,0,0" : boundary == 3 ? "+CIREG: 0,0,0" : "");
        } else
            reply_on (1, "");
        g_assert_true (shutdown.done);
        g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_FAILED);
        g_clear_error (&shutdown.error);
        g_assert_cmpuint (control->mode, ==, IMS_CONTROL_FAULTED);
        g_assert_false (control->off_proved);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (environment.configuration_record && environment.lease_record);
        stop (modem);
    }
}

static void
test_control_off_readback_must_itself_report_unregistered (void)
{
    for (guint restoring = 0; restoring < 2; restoring++) {
        GObject *modem = start ();
        BearerResult activation = { 0 }, shutdown = { 0 };
        guint before;

        control_register (modem, &activation);
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
        reply ("");
        receive (modem, 1, "+EIMCFLAG: 0");
        if (restoring) {
            reply ("+CIREG: 2,0,0");
            reply ("");
        }
        before = environment.commands;
        receive (modem, 2, "+CIREGU: 0");
        reply (restoring ? "+CIREG: 0,1,5" : "+CIREG: 2,1,5");
        g_assert_true (shutdown.done);
        g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_FAILED);
        g_clear_error (&shutdown.error);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (environment.configuration_record && environment.lease_record);
        g_assert_false (ims_control_get (modem)->off_proved);
        stop (modem);
    }
}

static void
test_control_duplicate_off_does_not_repeat_readback (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 }, shutdown = { 0 };
    guint before;

    control_register (modem, &activation);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &shutdown);
    receive (modem, 2, "+CIREGU: 1,5");
    reply ("");
    receive (modem, 1, "+EIMCFLAG: 0");
    receive (modem, 2, "+EIMCFLAG: 0");
    reply ("+CIREG: 2,0,0");
    reply ("");
    receive (modem, 3, "+CIREGU: 0");
    reply ("+CIREG: 0,0,0");
    before = environment.commands;
    receive (modem, 1, "+EIMCFLAG: 0");
    reply_on (1, "");
    g_assert_true (shutdown.success);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (ims_control_get (modem)->off_proved);
    g_assert_false (environment.lease_record || environment.configuration_record);
    stop (modem);
}

static void
test_control_stop_during_pending_enable_waits_for_its_terminal (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };
    guint before;

    control_start_to_config_command (modem, &activation);
    before = environment.commands;
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    g_assert_cmpuint (environment.commands, ==, before);
    reply ("");
    control_finish_stop (modem, TRUE);
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&activation.error);
    g_assert_true (deactivation.success);
    stop (modem);
}

static void
test_control_prerequisites_and_shared_port_fail_before_intent (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_refresh (modem, completed, NULL);
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&activation.error);
    reply ("+CIREG: 0,0,0");
    activation = (BearerResult) { 0 };
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    reply ("+EMDVER: \"IMS over 3gpp\",\"1\"");
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_NOT_SUPPORTED);
    g_clear_error (&activation.error);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
test_control_engine_off_and_pdn_loss_invalidate_registration (void)
{
    const gchar *events[] = { "+EIMCFLAG: 0", "+EIMS: 0", "+EIMSDEREG", "+EIMSPDN: \"init\"", "+EIMSPDN: \"notify\",18,0,\"ims\"" };

    for (guint index = 0; index < G_N_ELEMENTS (events); index++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        guint before;

        control_register (modem, &activation);
        before = environment.commands;
        receive (modem, 2, events[index]);
        g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_WAIT_REGISTRATION);
        g_assert_false (ims_control_get (modem)->registration.registered);
        if (environment.command[1])
            reply_on (1, "");
        g_assert_cmpuint (environment.commands, <=, before + 1);
        g_assert_null (environment.command[0]);
        stop (modem);
    }
}

static void
test_control_current_owned_off_event_allows_idempotent_stop (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };

    control_register (modem, &activation);
    receive (modem, 2, "+EIMCFLAG: 0");
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    g_assert_true (ims_control_get (modem)->off_seen);
    reply ("");
    reply ("+CIREG: 2,0,0");
    reply ("");
    reply ("+CIREG: 0,0,0");
    reply_on (1, "");
    g_assert_true (deactivation.success);
    g_assert_true (ims_control_get (modem)->off_proved);
    g_assert_false (environment.configuration_record);
    stop (modem);
}

static void
test_control_foreign_registration_before_configuration_is_not_adopted (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    receive (modem, 2, "+CIREGU: 1,5");
    reply (prerequisite_responses[0]);
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_EXISTS);
    g_clear_error (&activation.error);
    g_assert_false (environment.configuration_record);
    g_assert_cmpuint (environment.commands, ==, 1);
    stop (modem);
}

static void
test_control_native_queries_are_exclusive_until_cleanup (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult duplicate = { 0 };
    BearerResult deactivation = { 0 };
    Pecm30ImsConfig profile = control_profile ();
    guint before;

    control_register (modem, &activation);
    before = environment.commands;
    pecm30_ims_refresh (modem, completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    pecm30_ims_probe_prerequisites (modem, prerequisites_completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &duplicate);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (duplicate.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&duplicate.error);
    g_assert_cmpuint (environment.commands, ==, before);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    control_finish_stop (modem, TRUE);
    pecm30_ims_refresh (modem, completed, NULL);
    reply ("+CIREG: 0,0,0");
    g_assert_true (environment.updated);
    g_assert_no_error (environment.error);
    stop (modem);
}

static void
test_control_pre_activation_rejection_restores_only_owned_changes (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    reply_on (1, prerequisite_responses[0]);
    reply_on (1, "");
    reply ("");
    reject_on (0, MM_MOBILE_EQUIPMENT_ERROR, 100);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG=0");
    reply ("");
    reply ("+CIREG: 0,0,0");
    reply_on (1, "");
    g_assert_error (activation.error, MM_MOBILE_EQUIPMENT_ERROR, 100);
    g_clear_error (&activation.error);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_false (ims_control_get (modem)->off_proved);
    for (guint index = 0; index < environment.wire->len; index++)
        g_assert_false (g_str_has_prefix (g_ptr_array_index (environment.wire, index), "+EIMSCFG="));
    stop (modem);
}

static void
test_control_stop_during_subscription_never_activates_ims (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    BearerResult deactivation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 0,0,0");
    reply_on (1, prerequisite_responses[0]);
    pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
    reply_on (1, "");
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EIMSPDN=\"onoff\",0");
    reply_on (1, "");
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&activation.error);
    g_assert_true (deactivation.success);
    g_assert_false (ims_control_get (modem)->off_proved);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_cmpuint (environment.commands, ==, 7);
    stop (modem);
}

static void
test_control_foreign_generation_urc_cannot_complete_registration (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    guint before;

    control_start_to_config_command (modem, &activation);
    reply ("");
    reply ("+CIREG: 2,0,0");
    before = environment.commands;
    environment.binding = "different-modem-generation";
    receive (modem, 2, "+CIREGU: 1,5");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_false (activation.success);
    g_assert_nonnull (activation.error);
    g_clear_error (&activation.error);
    g_assert_cmpuint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record);
    stop (modem);
}

static void
test_control_shutdown_cancellation_does_not_abandon_owned_cleanup (void)
{
    for (guint early = 0; early < 2; early++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult shutdown = { 0 };
        BearerResult deactivation = { 0 };
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();
        guint before;

        control_register (modem, &activation);
        before = environment.commands;
        if (early)
            g_cancellable_cancel (cancellable);
        disable_with_ims (modem, cancellable, (GAsyncReadyCallback) shutdown_done, &shutdown);
        if (early) {
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            g_assert_cmpuint (environment.commands, ==, before);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
            control_finish_stop (modem, TRUE);
        } else {
            g_cancellable_cancel (cancellable);
            g_assert_false (shutdown.done);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
            control_finish_stop (modem, TRUE);
            g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            g_assert_cmpuint (environment.parent_shutdowns, ==, 1);
        }
        g_clear_error (&shutdown.error);
        g_assert_false (environment.configuration_record);
        stop (modem);
    }
}

static void
test_control_passive_owner_cannot_bypass_orphan_intent_at_shutdown (void)
{
    for (guint notification = 0; notification < 2; notification++) {
        GObject *modem = start ();
        BearerResult shutdown = { 0 };

        environment.configuration_record = !notification;
        environment.configuration_binding = environment.binding;
        environment.lease_record = notification;
        environment.lease_binding = environment.binding;
        g_assert_true (pecm30_ims_control_needs_stop (modem));
        disable_with_ims (modem, NULL, (GAsyncReadyCallback) shutdown_done, &shutdown);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (shutdown.error, G_IO_ERROR, G_IO_ERROR_EXISTS);
        g_clear_error (&shutdown.error);
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_cmpuint (environment.parent_shutdowns, ==, 0);
        g_assert_true (environment.configuration_record || environment.lease_record);
        stop (modem);
    }
}

static void
test_control_v2_metadata_precedes_subscription_and_preserves_original_mode (void)
{
    for (guint original = 0; original < 3; original++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult deactivation = { 0 };
        Pecm30ImsConfig profile = control_profile ();
        g_autofree gchar *baseline = g_strdup_printf ("+CIREG: %u,0,0", original);

        pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
        for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
            reply (prerequisite_responses[index]);
        reply (baseline);
        reply_on (1, prerequisite_responses[0]);
        g_assert_true (environment.configuration_record);
        g_assert_cmpuint (environment.configuration_original, ==, original);
        g_assert_true (g_uuid_string_is_valid (environment.configuration_transaction));
        g_assert_cmpstr (environment.configuration_transaction, ==, environment.notification_transaction);
        g_assert_false (environment.configuration_busy);
        g_assert_true (environment.notification_busy);
        pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
        reply_on (1, "");
        reply_on (1, "");
        g_assert_true (deactivation.success);
        g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_clear_error (&activation.error);
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        stop (modem);
    }
}

static void
control_recreate_orphan (GObject *modem)
{
    BearerResult activation = { 0 };

    control_register (modem, &activation);
    g_assert_cmpstr (environment.configuration_transaction, ==, environment.notification_transaction);
    g_assert_false (environment.configuration_busy);
    g_assert_false (environment.notification_busy);
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    g_assert_false (environment.configuration_locked);
    g_assert_false (environment.lease_locked);
}

static void
test_control_orphan_recovery_is_cleanup_only_and_synchronizes_before_ack (void)
{
    GObject *modem = start ();
    BearerResult recovery = { 0 };
    guint before;

    control_recreate_orphan (modem);
    before = environment.commands;
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
    g_assert_cmpuint (environment.commands, ==, before + 1);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, before), ==, "+CIREG?");
    g_assert_true (ims_bearer_get (modem)->recovery_suspended);
    receive (modem, 5, "+EIMSPDN: \"notify\",18,1,\"ims\",4");
    g_assert_cmpuint (environment.commands, ==, before + 1);
    reply ("+CIREG: 2,1,5");
    g_assert_false (ims_bearer_get (modem)->recovery_suspended);
    g_assert_nonnull (environment.command[1]);
    reply_on (1, "");
    control_finish_stop (modem, FALSE);
    g_assert_true (recovery.done);
    g_assert_true (recovery.success);
    g_assert_no_error (recovery.error);
    for (guint index = before; index < environment.wire->len; index++) {
        const gchar *command = g_ptr_array_index (environment.wire, index);

        g_assert_cmpstr (command, !=, "+EIMSPDN=\"onoff\",1");
        g_assert_cmpstr (command, !=, "+EIMSCFG=3,0,0,0,1,1");
        g_assert_cmpstr (command, !=, "+CIREG=2");
    }
    stop (modem);
}

static void
test_control_recovery_refuses_missing_legacy_mismatched_or_uncertain_metadata (void)
{
    for (guint fault = 0; fault < 7; fault++) {
        GObject *modem = start ();
        BearerResult recovery = { 0 };
        guint before;

        control_recreate_orphan (modem);
        before = environment.commands;
        if (fault == 0)
            environment.configuration_record = FALSE;
        else if (fault == 1)
            environment.configuration_transaction[0] = '\0';
        else if (fault == 2)
            environment.notification_transaction[0] = '\0';
        else if (fault == 3)
            g_strlcpy (environment.notification_transaction, "11111111-1111-4111-8111-111111111111", sizeof (environment.notification_transaction));
        else if (fault == 4)
            environment.configuration_busy = TRUE;
        else if (fault == 5)
            environment.notification_busy = TRUE;
        else
            environment.configuration_valid = FALSE;
        pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (recovery.done);
        g_assert_false (recovery.success);
        g_assert_nonnull (recovery.error);
        g_clear_error (&recovery.error);
        g_assert_cmpuint (environment.commands, ==, before);
        g_assert_true (environment.configuration_record || environment.lease_record);
        stop (modem);
    }
}

static void
test_control_recovery_bad_sync_does_not_send_cleanup_or_queued_ack (void)
{
    for (guint timeout = 0; timeout < 2; timeout++) {
        GObject *modem = start ();
        BearerResult recovery = { 0 };
        guint before;

        control_recreate_orphan (modem);
        before = environment.commands;
        pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
        receive (modem, 5, "+EIMSPDN: \"notify\",18,1,\"ims\",4");
        reply (timeout ? NULL : "+CIREG: malformed");
        g_assert_true (recovery.done);
        g_assert_nonnull (recovery.error);
        g_clear_error (&recovery.error);
        g_assert_cmpuint (environment.commands, ==, before + 1);
        g_assert_cmpint (environment.configuration_busy, ==, timeout);
        g_assert_true (environment.configuration_record);
        g_assert_true (environment.lease_record);
        g_assert_true (ims_bearer_get (modem)->recovery_suspended);
        stop (modem);
    }
}

static void
test_control_recovery_requires_a_fresh_off_event_and_keeps_unproven_intent (void)
{
    GObject *modem = start ();
    BearerResult recovery = { 0 };
    guint before;

    control_recreate_orphan (modem);
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
    receive (modem, 1, "+EIMCFLAG: 0");
    reply ("+CIREG: 2,0,0");
    g_assert_false (ims_control_get (modem)->off_seen);
    reply ("");
    before = environment.commands;
    control_fire_deadline (modem);
    g_assert_true (recovery.done);
    g_assert_error (recovery.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&recovery.error);
    receive (modem, 1, "+EIMCFLAG: 0");
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    stop (modem);
}

static void
test_control_recovery_with_already_absent_notification_intent (void)
{
    GObject *modem = start ();
    BearerResult recovery = { 0 };
    guint before;

    control_recreate_orphan (modem);
    environment.lease_record = FALSE;
    before = environment.commands;
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
    reply ("+CIREG: 2,0,0");
    receive (modem, 1, "+EIMCFLAG: 0");
    reply ("");
    reply ("+CIREG: 2,0,0");
    reply ("");
    reply ("+CIREG: 0,0,0");
    g_assert_true (recovery.success);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    for (guint index = before; index < environment.wire->len; index++)
        g_assert_false (g_str_has_prefix (g_ptr_array_index (environment.wire, index), "+EIMSPDN="));
    stop (modem);
}

static void
test_control_recovery_fault_freezes_queued_ack_and_late_completion (void)
{
    GObject *modem = start ();
    BearerResult recovery = { 0 };
    guint before;

    control_recreate_orphan (modem);
    pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
    receive (modem, 5, "+EIMSPDN: \"notify\",18,1,\"ims\",4");
    receive (modem, 5, "+EIMSPDN: \"notify\",19,1,\"ims\",4");
    reply ("+CIREG: 2,1,5");
    g_assert_nonnull (environment.command[1]);
    reply ("");
    before = environment.commands;
    control_fire_deadline (modem);
    g_assert_true (recovery.done);
    g_assert_error (recovery.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&recovery.error);
    g_assert_cmpuint (ims_bearer_get (modem)->mode, ==, IMS_BEARER_FAULTED);
    reply_on (1, "");
    g_assert_cmpuint (environment.commands, ==, before);
    g_assert_true (environment.notification_busy);
    g_assert_true (environment.configuration_record);
    g_assert_true (environment.lease_record);
    stop (modem);
}

static void
test_control_notification_claim_cannot_cross_physical_generation (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    environment.change_generation_at_notification_claim = TRUE;
    reply ("+CIREG: 0,0,0");
    reply_on (1, prerequisite_responses[0]);
    g_assert_true (activation.done);
    g_assert_nonnull (activation.error);
    g_assert_nonnull (strstr (activation.error->message, "physical generation changed"));
    g_clear_error (&activation.error);
    g_assert_cmpuint (environment.commands, ==, 5);
    g_assert_true (environment.configuration_record);
    g_assert_false (environment.lease_record);
    stop (modem);
}

static void
test_control_cold_anchor_is_required_before_any_command (void)
{
    GObject *modem = start ();
    BearerResult activation = { 0 };
    Pecm30ImsConfig profile = control_profile ();

    environment.transport_ready = FALSE;
    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (activation.error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED);
    g_clear_error (&activation.error);
    g_assert_cmpuint (environment.commands, ==, 0);
    g_assert_false (environment.configuration_record);
    g_assert_false (environment.lease_record);
    g_assert_null (ims_get (modem)->command_owner);
    stop (modem);
}

static void
test_control_readiness_failure_or_stop_does_not_leave_an_intent (void)
{
    for (guint scenario = 0; scenario < 5; scenario++) {
        GObject *modem = start ();
        BearerResult activation = { 0 };
        BearerResult deactivation = { 0 };
        Pecm30ImsConfig profile = control_profile ();

        pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
        for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
            reply (prerequisite_responses[index]);
        reply ("+CIREG: 0,0,0");
        g_assert_cmpstr (g_ptr_array_index (environment.wire, 4), ==, "+EMDVER?");
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        if (scenario == 3)
            pecm30_ims_control_stop (modem, (GAsyncReadyCallback) control_done, &deactivation);
        if (scenario == 4)
            environment.transport_ready = FALSE;
        reply_on (1, scenario == 0 ? NULL : scenario == 1 ? "" : "+EMDVER: \"IMS over 3gpp\",\"2\"");
        g_assert_true (activation.done);
        g_assert_nonnull (activation.error);
        g_clear_error (&activation.error);
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        g_assert_null (ims_get (modem)->command_owner);
        g_assert_cmpuint (environment.commands, ==, 5);
        if (scenario == 3) {
            g_assert_true (deactivation.done);
            g_assert_true (deactivation.success);
            g_assert_no_error (deactivation.error);
        }
        stop (modem);
    }
}

static void
configuration_completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_inspect_configuration_finish (modem, result, &environment.error);
}

static void
test_configuration_protocol_is_fixed_boolean_and_atomic (void)
{
    const gchar *valid[] = { "+ECFGGET:\"report_eimsreginfo_urc\",\"1\"",
                            "\r\n+ECFGGET: \"report_eimsreginfo_urc\",0\r\n",
                            "+ECFGGET:\t\"report_eimsreginfo_urc\" , 1\t" };
    const gchar *invalid[] = { NULL, "", "OK", "+ECFGGET:\"other\",\"1\"",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"2\"",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"-1\"",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"\"",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"1",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"1\",0",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"1\"\nOK",
                              "+ECFGGET:\"report_eimsreginfo_urc\",\"1\"\n+ECFGGET:\"report_eimsreginfo_urc\",\"0\"" };

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        gboolean enabled = FALSE;

        g_assert_true (pecm30_ims_report_configuration_parse (valid[index], &enabled));
        g_assert_cmpint (enabled, ==, index != 1);
    }
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        gboolean enabled = TRUE;

        g_assert_false (pecm30_ims_report_configuration_parse (invalid[index], &enabled));
        g_assert_true (enabled);
    }
    g_assert_false (pecm30_ims_report_configuration_parse (valid[0], NULL));
    {
        g_autofree gchar *padding = g_strnfill (128, ' ');
        g_autofree gchar *oversized = g_strconcat (valid[0], padding, NULL);
        gboolean enabled = FALSE;

        g_assert_false (pecm30_ims_report_configuration_parse (oversized, &enabled));
        g_assert_false (enabled);
    }
}

static void
test_configuration_read_is_explicit_once_and_not_activation_or_recovery (void)
{
    for (guint retained = 0; retained < 2; retained++) {
        GObject *modem = start ();
        Pecm30Ims *ims = ims_get (modem);
        g_autoptr(GVariant) snapshot = NULL;
        g_autoptr(GVariant) observed = NULL;
        gboolean enabled = FALSE;

        if (retained) {
            environment.configuration_record = environment.lease_record = TRUE;
            ims_control_get (modem)->mode = IMS_CONTROL_FAULTED;
        }
        pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
        g_assert_cmpuint (environment.commands, ==, 1);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, 0), ==, "+ECFGGET=\"report_eimsreginfo_urc\"");
        g_assert_true (ims->configuration_attempted);
        g_assert_true (ims->configuration_pending);
        g_assert_false (ims->configuration_known);
        g_assert_nonnull (ims->command_owner);
        pecm30_ims_refresh (modem, completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_clear_error (&environment.error);
        environment.completed = FALSE;
        reply (retained ? "+ECFGGET:\"report_eimsreginfo_urc\",\"0\"" : "+ECFGGET:\"report_eimsreginfo_urc\",\"1\"");
        g_assert_true (environment.updated);
        g_assert_no_error (environment.error);
        g_assert_false (ims->configuration_pending);
        g_assert_true (ims->configuration_known);
        g_assert_null (ims->command_owner);
        snapshot = pecm30_ims_snapshot (modem);
        observed = g_variant_lookup_value (snapshot, "configuration-observation", G_VARIANT_TYPE_VARDICT);
        g_assert_true (g_variant_lookup (observed, "report-eimsreginfo-urc", "b", &enabled));
        g_assert_cmpint (enabled, ==, !retained);
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (status_boolean (modem, "voice-available"));
        g_assert_false (status_boolean (modem, "sms-available"));
        g_assert_cmpint (ims->engine, ==, IMS_ENGINE_UNKNOWN);
        g_assert_cmpuint (ims->revision, ==, 0);
        g_assert_cmpint (environment.configuration_record, ==, retained);
        g_assert_cmpint (environment.lease_record, ==, retained);
        if (retained)
            g_assert_cmpint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
        pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_clear_error (&environment.error);
        g_assert_cmpuint (environment.commands, ==, 1);
        stop (modem);
    }
}

static void
test_configuration_failure_identity_or_revision_never_publishes_or_retries (void)
{
    for (guint scenario = 0; scenario < 6; scenario++) {
        GObject *modem = start ();

        pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
        if (scenario == 2)
            environment.binding = "replacement-physical-provider";
        if (scenario == 3)
            receive (modem, 1, "+CIREGU: 0");
        if (scenario == 4) {
            pecm30_ims_dispose (modem);
            pecm30_ims_setup (modem);
        }
        if (scenario == 5)
            environment.transport_ready = FALSE;
        reply (scenario == 0 ? NULL : scenario == 1 ? "OK" : "+ECFGGET:\"report_eimsreginfo_urc\",\"1\"");
        g_assert_true (environment.completed);
        g_assert_false (environment.updated);
        g_assert_nonnull (environment.error);
        g_clear_error (&environment.error);
        g_assert_false (ims_get (modem)->configuration_known);
        g_assert_false (ims_get (modem)->configuration_pending);
        g_assert_null (ims_get (modem)->command_owner);
        g_assert_cmpuint (environment.commands, ==, 1);
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        if (scenario != 4) {
            pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_nonnull (environment.error);
            g_clear_error (&environment.error);
            g_assert_cmpuint (environment.commands, ==, 1);
        }
        stop (modem);
    }
}

static void
test_configuration_missing_original_port_busy_or_legacy_transport_sends_nothing (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        GObject *modem = start ();
        GObject *original = environment.ports[2];

        if (scenario == 0)
            environment.ports[2] = NULL;
        if (scenario == 1)
            ims_get (modem)->command_owner = modem;
        if (scenario == 2)
            environment.transport_ready = FALSE;
        pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (environment.completed);
        g_assert_nonnull (environment.error);
        g_clear_error (&environment.error);
        g_assert_cmpuint (environment.commands, ==, 0);
        g_assert_false (ims_get (modem)->configuration_attempted);
        environment.ports[2] = original;
        if (scenario == 1)
            ims_get (modem)->command_owner = NULL;
        stop (modem);
    }
}

static void
test_configuration_late_callback_cannot_clear_a_new_owner (void)
{
    GObject *modem = start ();
    GTask *old_command;
    GAsyncReadyCallback old_callback;
    gpointer old_data;
    gpointer new_owner;

    pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
    old_command = g_steal_pointer (&environment.command[0]);
    old_callback = environment.callback[0];
    old_data = environment.user_data[0];
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
    new_owner = ims_get (modem)->command_owner;
    g_task_set_task_data (old_command, g_strdup ("+ECFGGET:\"report_eimsreginfo_urc\",\"1\""), g_free);
    g_task_return_boolean (old_command, TRUE);
    old_callback (modem, G_ASYNC_RESULT (old_command), old_data);
    g_object_unref (old_command);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&environment.error);
    g_assert_true (ims_get (modem)->configuration_pending);
    g_assert_false (ims_get (modem)->configuration_known);
    g_assert_true (ims_get (modem)->command_owner == new_owner);
    reply ("+ECFGGET:\"report_eimsreginfo_urc\",\"0\"");
    g_assert_no_error (environment.error);
    g_assert_true (ims_get (modem)->configuration_known);
    g_assert_false (ims_get (modem)->configuration_report_enabled);
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
sms_policy_completed (GObject *modem, GAsyncResult *result, gpointer unused)
{
    environment.completed = TRUE;
    environment.updated = pecm30_ims_inspect_sms_policy_finish (modem, result, &environment.error);
}

static void
test_sms_policy_protocol_cannot_confuse_sms_provisioning_or_arbitrary_keys (void)
{
    const gchar *key = "ipol_ims_no_voice_sup_sms_enable";
    const gchar *valid[] = { "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"",
                            "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,0" };
    const gchar *invalid[] = { NULL, "", "+EPVSGET: sms_over_ip,1",
                              "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,2",
                              "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,-1",
                              "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,1,0",
                              "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,1\nOK" };

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        gboolean enabled = FALSE;

        g_assert_true (pecm30_ims_provision_value_parse (valid[index], key, &enabled));
        g_assert_cmpint (enabled, ==, index == 0);
        g_assert_false (pecm30_ims_sms_provision_parse (valid[index], &enabled));
    }
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        gboolean enabled = TRUE;

        g_assert_false (pecm30_ims_provision_value_parse (invalid[index], key, &enabled));
        g_assert_true (enabled);
    }
    {
        gboolean enabled = TRUE;

        g_assert_false (pecm30_ims_provision_value_parse (valid[0], ".*", &enabled));
        g_assert_false (pecm30_ims_provision_value_parse (valid[0], NULL, &enabled));
        g_assert_false (pecm30_ims_provision_value_parse (valid[0], key, NULL));
    }
}

static void
test_sms_policy_waits_for_terminal_and_own_value_without_activation_or_recovery (void)
{
    for (guint early = 0; early < 2; early++) {
        GObject *modem = start ();
        Pecm30Ims *ims = ims_get (modem);
        g_autoptr(GVariant) snapshot = NULL;
        g_autoptr(GVariant) policy = NULL;
        gboolean enabled = FALSE;

        environment.configuration_record = environment.lease_record = TRUE;
        ims_control_get (modem)->mode = IMS_CONTROL_FAULTED;
        pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, 0), ==, "+EPVSGET=\"ipol_ims_no_voice_sup_sms_enable\"");
        receive (modem, 2, "+EPVSGET: \"sms_over_ip\",\"1\"");
        g_assert_false (ims->sms_policy.result_seen);
        g_assert_false (ims->provisioning.known);
        if (early)
            receive (modem, 0, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
        g_assert_false (ims->sms_policy.known);
        g_assert_false (environment.completed);
        reply ("");
        if (!early) {
            g_assert_false (environment.completed);
            receive (modem, 1, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"0\"");
            while (g_main_context_iteration (NULL, FALSE)) {}
        }
        g_assert_true (environment.completed);
        g_assert_true (environment.updated);
        g_assert_no_error (environment.error);
        g_assert_true (ims->sms_policy.known);
        g_assert_false (ims->provisioning.known);
        g_assert_cmpint (ims->sms_policy.enabled, ==, early);
        snapshot = pecm30_ims_snapshot (modem);
        policy = g_variant_lookup_value (snapshot, "sms-policy", G_VARIANT_TYPE_VARDICT);
        g_assert_true (g_variant_lookup (policy, "no-voice-support-sms-enabled", "b", &enabled));
        g_assert_cmpint (enabled, ==, early);
        g_assert_true (environment.configuration_record);
        g_assert_true (environment.lease_record);
        g_assert_cmpint (ims_control_get (modem)->mode, ==, IMS_CONTROL_FAULTED);
        g_assert_false (status_boolean (modem, "registered"));
        g_assert_false (status_boolean (modem, "sms-available"));
        g_assert_false (status_boolean (modem, "voice-available"));
        g_assert_cmpint (ims->engine, ==, IMS_ENGINE_UNKNOWN);
        pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
        g_clear_error (&environment.error);
        g_assert_cmpuint (environment.commands, ==, 1);
        stop (modem);
    }
}

static void
test_sms_policy_error_conflict_revision_or_binding_never_becomes_known (void)
{
    for (guint scenario = 0; scenario < 7; scenario++) {
        GObject *modem = start ();

        pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        receive (modem, 2, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
        if (scenario == 2)
            receive (modem, 0, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"0\"");
        if (scenario == 3)
            receive (modem, 1, "+CIREGU: 0");
        if (scenario == 4)
            environment.binding = "changed-SMS-policy-physical-provider";
        if (scenario == 5)
            environment.transport_ready = FALSE;
        if (scenario == 6) {
            pecm30_ims_dispose (modem);
            pecm30_ims_setup (modem);
        }
        reply (scenario == 0 ? NULL : scenario == 1 ? "+EPVSGET: ipol_ims_no_voice_sup_sms_enable,1" : "");
        g_assert_true (environment.completed);
        g_assert_false (environment.updated);
        g_assert_nonnull (environment.error);
        g_clear_error (&environment.error);
        g_assert_false (ims_get (modem)->sms_policy.known);
        receive (modem, 0, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
        g_assert_false (ims_get (modem)->sms_policy.known);
        g_assert_false (environment.configuration_record);
        g_assert_false (environment.lease_record);
        g_assert_cmpuint (environment.commands, ==, 1);
        stop (modem);
    }
}

static void
test_sms_policy_timeout_and_other_queries_keep_ownership_separate (void)
{
    GObject *modem = start ();
    guint deadline;

    pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
    pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    pecm30_ims_inspect_configuration (modem, configuration_completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&environment.error);
    g_assert_false (ims_get (modem)->configuration_attempted);
    environment.completed = FALSE;
    reply ("");
    g_assert_false (environment.completed);
    deadline = ims_get (modem)->sms_policy.deadline;
    g_assert_cmpuint (deadline, >, 0);
    g_source_remove (deadline);
    ims_provisioning_timeout (ims_get (modem)->sms_policy.task);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
    g_clear_error (&environment.error);
    g_assert_false (ims_get (modem)->sms_policy.known);
    receive (modem, 2, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
    g_assert_false (ims_get (modem)->sms_policy.known);
    pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_nonnull (environment.error);
    g_clear_error (&environment.error);
    g_assert_cmpuint (environment.commands, ==, 1);
    environment.completed = FALSE;
    pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
    reply ("");
    receive (modem, 2, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
    g_assert_false (environment.completed);
    g_assert_false (ims_get (modem)->provisioning.known);
    receive (modem, 0, "+EPVSGET: \"sms_over_ip\",\"0\"");
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_no_error (environment.error);
    g_assert_true (ims_get (modem)->provisioning.known);
    g_assert_false (ims_get (modem)->provisioning.enabled);
    g_assert_false (ims_get (modem)->sms_policy.known);
    g_assert_cmpuint (environment.commands, ==, 2);
    stop (modem);
}

static void
test_sms_policy_dispose_after_terminal_cancels_its_notification_wait (void)
{
    GObject *modem = start ();
    guint deadline;

    pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
    reply ("");
    deadline = ims_get (modem)->sms_policy.deadline;
    pecm30_ims_dispose (modem);
    pecm30_ims_setup (modem);
    while (g_main_context_iteration (NULL, FALSE)) {}
    g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&environment.error);
    g_assert_null (g_main_context_find_source_by_id (NULL, deadline));
    receive (modem, 2, "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"1\"");
    g_assert_false (ims_get (modem)->sms_policy.known);
    g_assert_false (ims_get (modem)->sms_policy.attempted);
    stop (modem);
}

static void
test_sms_policy_refuses_bad_identity_busy_owner_or_missing_port_before_transmit (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        GObject *modem = start ();
        GObject *original = environment.ports[2];

        if (scenario == 0)
            environment.ports[2] = NULL;
        if (scenario == 1)
            environment.transport_ready = FALSE;
        if (scenario == 2)
            environment.binding = NULL;
        if (scenario == 3)
            ims_get (modem)->command_owner = modem;
        pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_nonnull (environment.error);
        g_clear_error (&environment.error);
        g_assert_false (ims_get (modem)->sms_policy.attempted);
        g_assert_false (ims_get (modem)->sms_policy.known);
        g_assert_cmpuint (environment.commands, ==, 0);
        environment.ports[2] = original;
        if (scenario == 3)
            ims_get (modem)->command_owner = NULL;
        stop (modem);
    }
}

static void
test_sms_policy_old_terminal_callback_cannot_clear_a_new_query (void)
{
    for (guint same_key = 0; same_key < 2; same_key++) {
        GObject *modem = start ();
        GTask *old_command;
        GAsyncReadyCallback old_callback;
        gpointer old_data;

        pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        old_command = g_steal_pointer (&environment.command[0]);
        old_callback = environment.callback[0];
        old_data = environment.user_data[0];
        pecm30_ims_dispose (modem);
        pecm30_ims_setup (modem);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_error (environment.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_clear_error (&environment.error);
        environment.completed = FALSE;
        if (same_key)
            pecm30_ims_inspect_sms_policy (modem, sms_policy_completed, NULL);
        else
            pecm30_ims_inspect_provisioning (modem, provisioning_completed, NULL);
        g_task_set_task_data (old_command, g_strdup (""), g_free);
        g_task_return_boolean (old_command, TRUE);
        old_callback (modem, G_ASYNC_RESULT (old_command), old_data);
        g_object_unref (old_command);
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_false (environment.completed);
        g_assert_no_error (environment.error);
        g_assert_nonnull (same_key ? ims_get (modem)->sms_policy.task : ims_get (modem)->provisioning.task);
        reply ("");
        receive (modem, 2, same_key ? "+EPVSGET: \"ipol_ims_no_voice_sup_sms_enable\",\"0\"" :
                                    "+EPVSGET: \"sms_over_ip\",\"0\"");
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_assert_true (environment.completed);
        g_assert_no_error (environment.error);
        g_assert_true (same_key ? ims_get (modem)->sms_policy.known : ims_get (modem)->provisioning.known);
        g_assert_cmpuint (environment.commands, ==, 2);
        stop (modem);
    }
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/pecm30/ims-control/apn-failure-no-activation", test_control_apn_failure_keeps_config_intent_without_activation);
    g_test_add_func ("/pecm30/ims-control/replaced-port", test_control_replaced_port);
    g_test_add_func ("/pecm30/ims-control/submission-overlap", test_control_submission_overlap);
    g_test_add_func ("/pecm30/ims-control/submission-disable", test_submission_disable_interlock);
    g_test_add_func ("/pecm30/ims-control/stop-during-apn", test_control_stop_during_apn_waits_without_subscribing);
    g_test_add_func ("/pecm30/ims-control/apn-deadline", test_control_deadline_aborts_apn_without_blind_cleanup);
    g_test_add_func ("/pecm30/ims-control/apn-unknown-no-start-recovery", test_control_apn_unknown_blocks_start_and_recovery_before_at);
    g_test_add_func ("/pecm30/ims-control/competing-apn-before-claim-retry", test_control_competing_apn_before_claim_is_retryable);
    g_test_add_func ("/pecm30/ims-control/own-apn-receipt-with-competing-transaction", test_control_own_apn_receipt_survives_competing_transaction);
    g_test_add_func ("/pecm30/ims-control/stop-foreign-apn-busy-no-fault", test_control_stop_with_foreign_apn_busy_does_not_fault_or_disable);
    g_test_add_func ("/pecm30/ims-control/disable-rechecks-apn", test_control_disable_rechecks_apn_after_cleanup_callback);
    g_test_add_func ("/pecm30/ims/sms-policy-protocol", test_sms_policy_protocol_cannot_confuse_sms_provisioning_or_arbitrary_keys);
    g_test_add_func ("/pecm30/ims/sms-policy-terminal-and-value-not-recovery", test_sms_policy_waits_for_terminal_and_own_value_without_activation_or_recovery);
    g_test_add_func ("/pecm30/ims/sms-policy-failure-and-binding", test_sms_policy_error_conflict_revision_or_binding_never_becomes_known);
    g_test_add_func ("/pecm30/ims/sms-policy-timeout-and-exclusive-queries", test_sms_policy_timeout_and_other_queries_keep_ownership_separate);
    g_test_add_func ("/pecm30/ims/sms-policy-dispose-wait", test_sms_policy_dispose_after_terminal_cancels_its_notification_wait);
    g_test_add_func ("/pecm30/ims/sms-policy-identity-before-transmit", test_sms_policy_refuses_bad_identity_busy_owner_or_missing_port_before_transmit);
    g_test_add_func ("/pecm30/ims/sms-policy-late-terminal-not-new-query", test_sms_policy_old_terminal_callback_cannot_clear_a_new_query);
    g_test_add_func ("/pecm30/ims/configuration-protocol", test_configuration_protocol_is_fixed_boolean_and_atomic);
    g_test_add_func ("/pecm30/ims/configuration-explicit-once-not-recovery", test_configuration_read_is_explicit_once_and_not_activation_or_recovery);
    g_test_add_func ("/pecm30/ims/configuration-failure-and-owner", test_configuration_failure_identity_or_revision_never_publishes_or_retries);
    g_test_add_func ("/pecm30/ims/configuration-no-fallback", test_configuration_missing_original_port_busy_or_legacy_transport_sends_nothing);
    g_test_add_func ("/pecm30/ims/configuration-late-callback", test_configuration_late_callback_cannot_clear_a_new_owner);
    g_test_add_func ("/pecm30/ims/readonly-transport-two-ports-no-activation", test_readonly_transport_observation_never_creates_activation_or_intent);
    g_test_add_func ("/pecm30/ims/readonly-transport-failure-and-generation", test_readonly_transport_failure_generation_or_timeout_is_not_cached);
    g_test_add_func ("/pecm30/ims/readonly-transport-refusals", test_readonly_transport_refuses_legacy_anchor_busy_or_orphan_without_commands);
    g_test_add_func ("/pecm30/ims-control/cold-anchor-before-queries", test_control_cold_anchor_is_required_before_any_command);
    g_test_add_func ("/pecm30/ims-control/readonly-readiness-before-intent", test_control_readiness_failure_or_stop_does_not_leave_an_intent);
    g_test_add_func ("/pecm30/ims/registration-protocol", test_registration_protocol);
    g_test_add_func ("/pecm30/ims/prerequisite-protocol", test_prerequisite_protocol_from_actual_modem);
    g_test_add_func ("/pecm30/ims/prerequisite-atomic-not-registration", test_prerequisite_readback_is_atomic_and_not_registration);
    g_test_add_func ("/pecm30/ims/prerequisite-failure-no-retry", test_prerequisite_failure_never_updates_partially_or_retries);
    g_test_add_func ("/pecm30/ims/prerequisite-stale-owner", test_prerequisite_stale_or_disposed_owner_never_continues);
    g_test_add_func ("/pecm30/ims/prerequisite-port-exclusive", test_prerequisite_port_is_shared_exclusively_without_fallback);
    g_test_add_func ("/pecm30/ims/volte-vonr-configuration", test_configuration_masks);
    g_test_add_func ("/pecm30/ims/passive-six-ports-capabilities", test_passive_ports_and_capabilities);
    g_test_add_func ("/pecm30/ims/provisioning-protocol", test_provisioning_protocol_rejects_non_boolean_or_unrelated_values);
    g_test_add_func ("/pecm30/ims/provisioning-terminal-and-value", test_provisioning_requires_terminal_and_asynchronous_value);
    g_test_add_func ("/pecm30/ims/provisioning-timeout", test_provisioning_timeout_ignores_late_or_malformed_notifications);
    g_test_add_func ("/pecm30/ims/provisioning-failure-and-generation", test_provisioning_error_conflict_or_changed_state_never_becomes_known);
    g_test_add_func ("/pecm30/ims/provisioning-exclusive-query", test_provisioning_excludes_other_native_command_owners);
    g_test_add_func ("/pecm30/ims/provisioning-dispose-deadline", test_provisioning_dispose_cancels_notification_deadline);
    g_test_add_func ("/pecm30/ims/provisioning-no-fallback", test_provisioning_unavailable_port_or_busy_owner_never_falls_back);
    g_test_add_func ("/pecm30/ims/report-protocol-redaction", test_registration_reports_protocol_is_strict_and_redacts_strings);
    g_test_add_func ("/pecm30/ims/eregrt-timers", test_eregrt_timers_are_passive_and_strict);
    g_test_add_func ("/pecm30/ims/reports-passive-private-owner-scoped", test_registration_reports_are_passive_private_and_owner_scoped);
    g_test_add_func ("/pecm30/ims/eireg-original-and-captured-layout", test_eireg_protocol_matches_original_layout_and_captured_extension);
    g_test_add_func ("/pecm30/ims/eireg-diagnostic-owner-scoped", test_eireg_is_diagnostic_only_and_owner_scoped);
    g_test_add_func ("/pecm30/ims/eireg-reported-access", test_eireg_access_hint_is_report_local);
    g_test_add_func ("/pecm30/ims/engine-is-not-registration", test_engine_is_not_registration);
    g_test_add_func ("/pecm30/ims/bearer-notification-protocol", test_pdn_protocol_and_state);
    g_test_add_func ("/pecm30/ims/selection-ports", test_selection_observation_ports);
    g_test_add_func ("/pecm30/ims/netagent-selection", test_netagent_selection);
    g_test_add_func ("/pecm30/ims/query-urc-race", test_refresh_and_urc_race);
    g_test_add_func ("/pecm30/ims/query-error-owner-replacement", test_refresh_error_and_owner_replacement);
    g_test_add_func ("/pecm30/ims/busy-invalid-reply-dispose", test_busy_invalid_reply_and_dispose);
    g_test_add_func ("/pecm30/ims/bounded-bearer-observation", test_bearer_table_is_bounded_without_confirmations);
    g_test_add_func ("/pecm30/ims-bearer/pcscf-protocol", test_pcscf_request_protocol);
    g_test_add_func ("/pecm30/ims-bearer/passive-and-explicit-subscription", test_bearer_passive_and_explicit_subscription);
    g_test_add_func ("/pecm30/ims-bearer/md-address-lists", test_bearer_md_address_lists);
    g_test_add_func ("/pecm30/ims-bearer/malformed-address-lists", test_bearer_malformed_address_lists);
    g_test_add_func ("/pecm30/ims-bearer/address-conflict", test_bearer_address_conflict);
    g_test_add_func ("/pecm30/ims-bearer/epoch-and-redelivery", test_bearer_epoch_barrier_and_redelivery);
    g_test_add_func ("/pecm30/ims-bearer/timeout-no-retry", test_bearer_timeout_has_no_retry_or_false_unsubscribe);
    g_test_add_func ("/pecm30/ims-bearer/conflicting-transaction", test_bearer_conflicting_transactions_fail_closed);
    g_test_add_func ("/pecm30/ims-bearer/queue-bound", test_bearer_ack_queue_bound);
    g_test_add_func ("/pecm30/ims-bearer/owner-replacement", test_bearer_dispose_never_revives_an_old_owner);
    g_test_add_func ("/pecm30/ims-bearer/stop-drains-ack", test_bearer_stop_drains_existing_ack);
    g_test_add_func ("/pecm30/ims-bearer/independent-ports", test_bearer_and_registration_use_independent_ports);
    g_test_add_func ("/pecm30/ims-bearer/lease-and-modem-identity", test_bearer_lease_changes_block_all_further_writes);
    g_test_add_func ("/pecm30/ims-bearer/passive-and-missing-channel", test_passive_disable_and_missing_channel_do_not_create_proof);
    g_test_add_func ("/pecm30/ims-bearer/failed-unsubscribe-keeps-intent", test_failed_unsubscribe_keeps_durable_intent);
    g_test_add_func ("/pecm30/ims-control/passive-is-not-off", test_control_passive_stop_never_means_engine_off);
    g_test_add_func ("/pecm30/ims-control/registration-and-stop", test_control_full_registration_and_ordered_stop);
    g_test_add_func ("/pecm30/ims-control/config-ack-is-not-registration", test_control_configuration_ack_is_not_registration);
    g_test_add_func ("/pecm30/ims-control/registration-timeout-rollback", test_control_registration_timeout_rolls_back_once);
    g_test_add_func ("/pecm30/ims-control/missing-off-event-orphan-intent", test_control_missing_off_event_retains_intent_and_blocks_adoption);
    g_test_add_func ("/pecm30/ims-control/pending-timeout-late-result", test_control_pending_timeout_never_writes_after_late_result);
    g_test_add_func ("/pecm30/ims-control/rejection-versus-timeout", test_control_definite_rejection_and_unknown_timeout_differ);
    g_test_add_func ("/pecm30/ims-control/physical-generation-and-record", test_control_generation_or_record_change_prevents_followup);
    g_test_add_func ("/pecm30/ims-control/disposed-owner", test_control_disposed_owner_cannot_configure_a_new_owner);
    g_test_add_func ("/pecm30/ims-control/notification-fault", test_control_notification_fault_invalidates_active_controller);
    g_test_add_func ("/pecm30/ims-control/shutdown-before-EREG", test_control_shutdown_precedes_ereg_and_never_fakes_release);
    g_test_add_func ("/pecm30/ims-control/query-urc-order", test_control_registration_query_does_not_override_newer_urc);
    g_test_add_func ("/pecm30/ims-control/registration-revokes-shutdown", test_control_registration_revokes_shutdown_through_unsubscribe);
    g_test_add_func ("/pecm30/ims-control/contradictory-off-readback", test_control_off_readback_must_itself_report_unregistered);
    g_test_add_func ("/pecm30/ims-control/duplicate-off-event", test_control_duplicate_off_does_not_repeat_readback);
    g_test_add_func ("/pecm30/ims-control/query-terminal", test_control_registration_waits_for_query_terminal);
    g_test_add_func ("/pecm30/ims-control/vops-indication", test_vops_indication_is_not_registration);
    g_test_add_func ("/pecm30/ims-control/vops-order", test_vops_indication_wins_only_over_older_queries);
    g_test_add_func ("/pecm30/ims-control/vops-withdraw", test_control_voice_withdrawal_before_enable);
    g_test_add_func ("/pecm30/ims-control/vops-apn", test_control_vops_withdrawal_during_apn_waits_for_receipt);
    g_test_add_func ("/pecm30/ims-control/vops-independent-sms", test_control_vops_loss_does_not_cancel_sms_or_modify_active_registration);
    g_test_add_func ("/pecm30/ims-control/eirs-eidrs-passive", test_registration_indications_never_confirm_start_or_stop);
    g_test_add_func ("/pecm30/ims-control/late-registration-readback", test_control_late_registration_has_bounded_readback);
    g_test_add_func ("/pecm30/ims-control/readback-cancel", test_control_recheck_never_outlives_start);
    g_test_add_func ("/pecm30/ims-control/stop-during-enable", test_control_stop_during_pending_enable_waits_for_its_terminal);
    g_test_add_func ("/pecm30/ims-control/prerequisites-and-port-owner", test_control_prerequisites_and_shared_port_fail_before_intent);
    g_test_add_func ("/pecm30/ims-control/engine-and-pdn-loss", test_control_engine_off_and_pdn_loss_invalidate_registration);
    g_test_add_func ("/pecm30/ims-control/owned-off-idempotent-stop", test_control_current_owned_off_event_allows_idempotent_stop);
    g_test_add_func ("/pecm30/ims-control/foreign-registration", test_control_foreign_registration_before_configuration_is_not_adopted);
    g_test_add_func ("/pecm30/ims-control/exclusive-query-owner", test_control_native_queries_are_exclusive_until_cleanup);
    g_test_add_func ("/pecm30/ims-control/pre-activation-rejection", test_control_pre_activation_rejection_restores_only_owned_changes);
    g_test_add_func ("/pecm30/ims-control/stop-during-subscription", test_control_stop_during_subscription_never_activates_ims);
    g_test_add_func ("/pecm30/ims-control/foreign-generation-urc", test_control_foreign_generation_urc_cannot_complete_registration);
    g_test_add_func ("/pecm30/ims-control/shutdown-cancellation", test_control_shutdown_cancellation_does_not_abandon_owned_cleanup);
    g_test_add_func ("/pecm30/ims-control/orphan-blocks-normal-disable", test_control_passive_owner_cannot_bypass_orphan_intent_at_shutdown);
    g_test_add_func ("/pecm30/ims-control/v2-metadata-before-subscription", test_control_v2_metadata_precedes_subscription_and_preserves_original_mode);
    g_test_add_func ("/pecm30/ims-control/orphan-recovery-cleanup-only", test_control_orphan_recovery_is_cleanup_only_and_synchronizes_before_ack);
    g_test_add_func ("/pecm30/ims-control/recovery-preflight-refusals", test_control_recovery_refuses_missing_legacy_mismatched_or_uncertain_metadata);
    g_test_add_func ("/pecm30/ims-control/recovery-query-failure-no-writes", test_control_recovery_bad_sync_does_not_send_cleanup_or_queued_ack);
    g_test_add_func ("/pecm30/ims-control/recovery-fresh-off-required", test_control_recovery_requires_a_fresh_off_event_and_keeps_unproven_intent);
    g_test_add_func ("/pecm30/ims-control/recovery-missing-notification", test_control_recovery_with_already_absent_notification_intent);
    g_test_add_func ("/pecm30/ims-control/recovery-fault-freezes-ack", test_control_recovery_fault_freezes_queued_ack_and_late_completion);
    g_test_add_func ("/pecm30/ims-control/subscription-physical-generation", test_control_notification_claim_cannot_cross_physical_generation);
    return g_test_run ();
}
