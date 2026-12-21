#include <gio/gio.h>
#include <stdarg.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include "pecm30-apn-protocol.h"

typedef GObject MMBaseModem;
typedef GObject MMPort;
typedef struct {
    gchar *binding;
    gboolean recorded;
} Pecm30ApnLease;
typedef struct {
    gboolean done;
    gboolean success;
    GError *error;
    gchar *binding;
} ApnResult;

#define MM_IS_PORT_SERIAL_AT(object) G_IS_OBJECT (object)
#define MM_IFACE_PORT_AT(object) ((GObject *) (object))
#define MM_IFACE_MODEM_3GPP_DBUS_SKELETON "iface-modem-3gpp-dbus-skeleton"
#define MM_MODEM_3GPP_REGISTRATION_STATE_UNKNOWN 4
#define MM_MODEM_3GPP_REGISTRATION_STATE_HOME 1
#define MM_MODEM_3GPP_PACKET_SERVICE_STATE_UNKNOWN 0
#define MM_MODEM_3GPP_PACKET_SERVICE_STATE_ATTACHED 2

static struct {
    GObject *modem;
    GObject *network;
    GObject *port;
    const gchar *operator_code;
    const gchar *binding;
    guint registration;
    guint packet;
    gboolean record;
    gboolean busy;
    gboolean valid;
    gboolean fail_prepare;
    gboolean fail_claim;
    gboolean fail_busy;
    gboolean fail_remove;
    gboolean fail_intent;
    guint removes;
    guint opens;
    guint closes;
    gint nv_bad_index;
    gboolean nv_not_block;
    gboolean nv_bad_size;
    gboolean nv_alias;
    GTask *command;
    GAsyncReadyCallback callback;
    gpointer user_data;
    GPtrArray *wire;
} environment;

static gboolean
fixture_error (GError **error)
{
    g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "synthetic APN boundary failure");
    return FALSE;
}

static gchar *
pecm30_apn_binding_load (GError **error)
{
    if (!environment.binding) {
        fixture_error (error);
        return NULL;
    }
    return g_strdup (environment.binding);
}

static Pecm30ApnLease *
pecm30_apn_lease_open (const gchar *binding, guint target, GError **error)
{
    Pecm30ApnLease *lease = g_new0 (Pecm30ApnLease, 1);

    g_assert_cmpuint (target, ==, 1);
    lease->binding = g_strdup (binding);
    lease->recorded = environment.record;
    return lease;
}

static gboolean
pecm30_apn_lease_existing (Pecm30ApnLease *lease)
{
    return lease->recorded;
}

static gboolean
pecm30_apn_lease_validate (Pecm30ApnLease *lease, const gchar *binding, GError **error)
{
    return environment.valid && !g_strcmp0 (lease->binding, binding) ? TRUE : fixture_error (error);
}

static gboolean
pecm30_apn_lease_prepare (Pecm30ApnLease *lease, guint original, const gchar *transaction, GError **error)
{
    g_assert_cmpuint (original, <, PECM30_APN_PROFILE_COUNT);
    g_assert_true (g_uuid_string_is_valid (transaction));
    g_assert_false (lease->recorded);
    return !environment.fail_prepare || fixture_error (error);
}

static gboolean
pecm30_apn_lease_claim (Pecm30ApnLease *lease, const gchar *binding, GError **error)
{
    lease->recorded = environment.record = TRUE;
    return !environment.fail_claim || fixture_error (error);
}

static gboolean
pecm30_apn_lease_mark_busy (Pecm30ApnLease *lease, const gchar *binding, gboolean busy, GError **error)
{
    g_assert_true (lease->recorded);
    if (environment.fail_busy)
        return fixture_error (error);
    environment.busy = busy;
    return TRUE;
}

static gboolean
pecm30_apn_lease_remove (Pecm30ApnLease *lease, const gchar *binding, GError **error)
{
    g_assert_false (environment.busy);
    g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+EAPNLOCK=0");
    if (environment.fail_remove)
        return fixture_error (error);
    environment.removes++;
    lease->recorded = environment.record = FALSE;
    return TRUE;
}

static void
pecm30_apn_lease_free (Pecm30ApnLease *lease)
{
    if (!lease)
        return;
    g_free (lease->binding);
    g_free (lease);
}

static gboolean
pecm30_apn_intent_pending (GError **error)
{
    if (environment.fail_intent) {
        fixture_error (error);
        return TRUE;
    }
    return environment.record;
}

static MMPort *
mm_base_modem_peek_port (MMBaseModem *modem, const gchar *name)
{
    g_assert_cmpstr (name, ==, "gsmtty1");
    return environment.port;
}

static void
mm_base_modem_at_command_full (MMBaseModem *modem, GObject *port, const gchar *command, guint timeout,
    gboolean cached, gboolean raw, GCancellable *cancellable, GAsyncReadyCallback callback, gpointer user_data)
{
    g_assert_true (port == environment.port);
    g_assert_cmpuint (timeout, ==, 8);
    g_assert_false (cached);
    g_assert_false (raw);
    g_assert_null (cancellable);
    g_assert_null (environment.command);
    g_assert_true (environment.record);
    g_assert_true (environment.busy);
    g_assert_cmpstr (command, !=, "+EAPNSET");
    g_assert_null (strstr (command, "EAPNACT"));
    g_ptr_array_add (environment.wire, g_strdup (command));
    environment.command = g_task_new (modem, NULL, NULL, NULL);
    environment.callback = callback;
    environment.user_data = user_data;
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

static void
fixture_object_get (gpointer object, const gchar *first, ...)
{
    va_list arguments;
    const gchar *property = first;

    va_start (arguments, first);
    while (property) {
        gpointer output = va_arg (arguments, gpointer);

        if (g_str_equal (property, MM_IFACE_MODEM_3GPP_DBUS_SKELETON)) {
            g_assert_true (object == environment.modem);
            *(GObject **) output = environment.network ? g_object_ref (environment.network) : NULL;
        } else if (g_str_equal (property, "operator-code"))
            *(gchar **) output = g_strdup (environment.operator_code);
        else if (g_str_equal (property, "registration-state"))
            *(guint *) output = environment.registration;
        else if (g_str_equal (property, "packet-service-state"))
            *(guint *) output = environment.packet;
        else
            g_assert_not_reached ();
        property = va_arg (arguments, const gchar *);
    }
    va_end (arguments);
}

static int
fixture_open (const gchar *path, int flags, ...)
{
    static const gchar *names[] = { "nvram", "nvdata", "nvcfg", "protect1", "protect2" };

    g_assert_cmpint (flags, ==, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    for (guint index = 0; index < G_N_ELEMENTS (names); index++) {
        g_autofree gchar *expected = g_build_filename ("/dev/disk/by-partlabel", names[index], NULL);

        if (g_str_equal (path, expected)) {
            environment.opens++;
            return 200 + index;
        }
    }
    g_assert_not_reached ();
}

static int
fixture_fstat (int descriptor, struct stat *metadata)
{
    memset (metadata, 0, sizeof (*metadata));
    metadata->st_mode = (environment.nv_not_block ? S_IFREG : S_IFBLK) | 0660;
    metadata->st_rdev = makedev (259, environment.nv_alias ? 1 : descriptor - 199);
    return 0;
}

static int
fixture_ioctl (int descriptor, unsigned long request, gpointer output)
{
    static const guint64 sizes[] = { 67108864, 67108864, 33554432, 8388608, 8388608 };
    guint index = descriptor - 200;

    g_assert_cmpuint (index, <, G_N_ELEMENTS (sizes));
    if (request == BLKROGET)
        *(int *) output = (gint) index != environment.nv_bad_index;
    else if (request == BLKGETSIZE64)
        *(guint64 *) output = sizes[index] - (environment.nv_bad_size ? 512 : 0);
    else
        g_assert_not_reached ();
    return 0;
}

static int
fixture_close (int descriptor)
{
    g_assert_cmpint (descriptor, >=, 200);
    g_assert_cmpint (descriptor, <, 205);
    environment.closes++;
    return 0;
}

#define g_object_get fixture_object_get
#define open fixture_open
#define fstat fixture_fstat
#define ioctl fixture_ioctl
#define close fixture_close
#include "apn-actual.inc"
#undef g_object_get
#undef open
#undef fstat
#undef ioctl
#undef close

static void
drain (void)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
completed (GObject *modem, GAsyncResult *result, ApnResult *operation)
{
    operation->done = TRUE;
    operation->success = pecm30_apn_prepare_finish (modem, result, &operation->error);
}

static void
start (void)
{
    memset (&environment, 0, sizeof (environment));
    environment.modem = g_object_new (G_TYPE_OBJECT, NULL);
    environment.network = g_object_new (G_TYPE_OBJECT, NULL);
    environment.port = g_object_new (G_TYPE_OBJECT, NULL);
    environment.wire = g_ptr_array_new_with_free_func (g_free);
    environment.operator_code = "46000";
    environment.registration = MM_MODEM_3GPP_REGISTRATION_STATE_HOME;
    environment.packet = MM_MODEM_3GPP_PACKET_SERVICE_STATE_ATTACHED;
    environment.binding = "fixture-generation-1";
    environment.valid = TRUE;
    environment.nv_bad_index = -1;
    pecm30_apn_setup (environment.modem);
    g_assert_true (pecm30_apn_quiet (environment.modem, NULL));
    g_assert_cmpuint (environment.wire->len, ==, 0);
}

static void
reply (const gchar *response)
{
    GTask *task = g_steal_pointer (&environment.command);
    GAsyncReadyCallback callback = environment.callback;
    gpointer user_data = environment.user_data;

    g_assert_nonnull (task);
    environment.callback = NULL;
    environment.user_data = NULL;
    if (response) {
        g_task_set_task_data (task, g_strdup (response), g_free);
        g_task_return_boolean (task, TRUE);
    } else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "synthetic APN command timeout");
    callback (environment.modem, G_ASYNC_RESULT (task), user_data);
    drain ();
    g_object_unref (task);
}

static void
stop (ApnResult *operation)
{
    g_assert_null (environment.command);
    pecm30_apn_dispose (environment.modem);
    drain ();
    g_clear_object (&environment.modem);
    g_clear_object (&environment.network);
    g_clear_object (&environment.port);
    g_ptr_array_unref (environment.wire);
    g_clear_error (&operation->error);
    g_clear_pointer (&operation->binding, g_free);
    g_assert_cmpuint (environment.opens, ==, environment.closes);
}

static void
prepare (Pecm30ApnProfile profile, ApnResult *operation)
{
    pecm30_apn_prepare (environment.modem, profile, (GAsyncReadyCallback) completed, operation);
    drain ();
}

static void
test_protocol (void)
{
    g_assert_null (pecm30_apn_command (-1, 0));
    g_assert_null (pecm30_apn_command (PECM30_APN_PROFILE_COUNT, 0));
    g_assert_null (pecm30_apn_command (PECM30_APN_IMS, 4));
    g_assert_true (pecm30_apn_empty_result (""));
    g_assert_true (pecm30_apn_empty_result ("\r\n \t"));
    g_assert_false (pecm30_apn_empty_result (NULL));
    g_assert_false (pecm30_apn_empty_result ("+EAPNSET: type"));
    g_assert_false (pecm30_apn_empty_result ("OK"));
    g_assert_false (pecm30_apn_empty_result ("\v"));
}

static void
receipt_completed (GObject *modem, GAsyncResult *result, ApnResult *operation)
{
    environment.binding = "fixture-generation-2";
    operation->binding = pecm30_apn_prepare_finish_binding (modem, result, &operation->error);
    operation->done = TRUE;
    operation->success = operation->binding != NULL;
}

static void
test_receipt_keeps_original_binding_after_unlock (void)
{
    ApnResult operation = { 0 };

    start ();
    pecm30_apn_prepare (environment.modem, PECM30_APN_DEFAULT, (GAsyncReadyCallback) receipt_completed, &operation);
    for (guint step = 0; step < 4; step++)
        reply ("");
    g_assert_true (operation.done && operation.success);
    g_assert_cmpstr (operation.binding, ==, "fixture-generation-1");
    g_assert_null (apn_get (environment.modem)->binding);
    g_assert_false (environment.record);
    stop (&operation);
}

static void
test_unowned_intent_always_returns_shutdown_error (void)
{
    ApnResult operation = { 0 };
    g_autoptr(GError) error = NULL;

    start ();
    environment.record = TRUE;
    g_assert_false (pecm30_apn_quiet (environment.modem, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_FAILED);
    g_assert_true (environment.record);
    g_assert_cmpuint (environment.wire->len, ==, 0);
    stop (&operation);
}

static void
test_success_and_shared_serialization (void)
{
    ApnResult ims = { 0 };
    ApnResult data = { 0 };

    start ();
    prepare (PECM30_APN_IMS, &ims);
    g_assert_false (ims.done);
    prepare (PECM30_APN_DEFAULT, &data);
    g_assert_error (data.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&data.error);
    memset (&data, 0, sizeof (data));
    for (guint step = 0; step < 4; step++) {
        g_assert_cmpuint (environment.wire->len, ==, step + 1);
        g_assert_cmpstr (g_ptr_array_index (environment.wire, step), ==, pecm30_apn_command (PECM30_APN_IMS, step));
        g_assert_false (pecm30_apn_quiet (environment.modem, NULL));
        reply ("");
    }
    g_assert_true (ims.done && ims.success);
    g_assert_false (environment.record);
    g_assert_true (pecm30_apn_quiet (environment.modem, NULL));
    prepare (PECM30_APN_DEFAULT, &data);
    for (guint step = 0; step < 4; step++) {
        g_assert_cmpstr (g_ptr_array_index (environment.wire, step + 4), ==, pecm30_apn_command (PECM30_APN_DEFAULT, step));
        reply ("");
    }
    g_assert_true (data.done && data.success);
    g_assert_cmpuint (environment.removes, ==, 2);
    g_assert_cmpuint (apn_get (environment.modem)->prepared_mask, ==, 3);
    stop (&ims);
}

static void
test_prerequisite_refusals (void)
{
    for (guint failure = 0; failure < 10; failure++) {
        ApnResult operation = { 0 };

        start ();
        switch (failure) {
        case 0: environment.operator_code = "46001"; break;
        case 1: environment.operator_code = NULL; break;
        case 2: environment.registration = 5; break;
        case 3: environment.packet = 1; break;
        case 4: g_clear_object (&environment.network); break;
        case 5: g_clear_object (&environment.port); break;
        case 6: environment.binding = NULL; break;
        case 7: environment.nv_bad_size = TRUE; break;
        case 8: environment.nv_not_block = TRUE; break;
        case 9: environment.nv_alias = TRUE; break;
        }
        prepare (PECM30_APN_IMS, &operation);
        g_assert_true (operation.done);
        g_assert_false (operation.success);
        g_assert_nonnull (operation.error);
        g_assert_cmpuint (environment.wire->len, ==, 0);
        g_assert_false (environment.record);
        stop (&operation);
    }
}

static void
test_nv_readonly_and_no_auto_repair (void)
{
    for (gint partition = 0; partition < 5; partition++) {
        ApnResult operation = { 0 };

        start ();
        environment.nv_bad_index = partition;
        prepare (PECM30_APN_IMS, &operation);
        g_assert_true (operation.done);
        g_assert_false (operation.success);
        g_assert_cmpuint (environment.wire->len, ==, 0);
        g_assert_false (environment.record);
        stop (&operation);
    }
}

static void
test_orphan_and_filesystem_refusals (void)
{
    for (guint failure = 0; failure < 4; failure++) {
        ApnResult operation = { 0 };

        start ();
        if (failure == 0)
            environment.record = TRUE;
        else if (failure == 1)
            environment.fail_prepare = TRUE;
        else if (failure == 2)
            environment.fail_claim = TRUE;
        else
            environment.fail_busy = TRUE;
        prepare (PECM30_APN_IMS, &operation);
        g_assert_true (operation.done);
        g_assert_false (operation.success);
        g_assert_cmpuint (environment.wire->len, ==, 0);
        g_assert_cmpuint (environment.removes, ==, 0);
        g_assert_cmpint (environment.record, ==, failure != 1);
        stop (&operation);
    }
}

static void
test_command_faults_never_unlock_or_retry (void)
{
    for (guint failed_step = 0; failed_step < 4; failed_step++) {
        for (guint kind = 0; kind < 2; kind++) {
            ApnResult operation = { 0 };
            ApnResult retry = { 0 };

            start ();
            prepare (PECM30_APN_IMS, &operation);
            for (guint step = 0; step < failed_step; step++)
                reply ("");
            reply (kind ? "+EAPNSET: rejected property" : NULL);
            g_assert_true (operation.done);
            g_assert_false (operation.success);
            g_assert_true (environment.record && environment.busy);
            g_assert_cmpuint (environment.removes, ==, 0);
            prepare (PECM30_APN_DEFAULT, &retry);
            g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_PENDING);
            g_clear_error (&retry.error);
            g_assert_cmpuint (environment.wire->len, ==, failed_step + 1);
            g_assert_false (pecm30_apn_quiet (environment.modem, NULL));
            stop (&operation);
        }
    }
}

static void
test_identity_changes_stop_before_next_command (void)
{
    for (guint change = 0; change < 4; change++) {
        ApnResult operation = { 0 };

        start ();
        prepare (PECM30_APN_IMS, &operation);
        if (change == 0)
            environment.binding = "fixture-generation-2";
        else if (change == 1)
            environment.operator_code = "46001";
        else if (change == 2)
            environment.valid = FALSE;
        else
            environment.nv_bad_index = 4;
        reply ("");
        g_assert_true (operation.done);
        g_assert_false (operation.success);
        g_assert_true (environment.record && environment.busy);
        g_assert_cmpuint (environment.wire->len, ==, 1);
        stop (&operation);
    }
}

static void
replace_port (void)
{
    GObject *previous = environment.port;

    environment.port = g_object_new (G_TYPE_OBJECT, NULL);
    g_object_unref (previous);
}

static void
test_pending_port_replaced (void)
{
    for (guint profile = 0; profile < PECM30_APN_PROFILE_COUNT; profile++) {
        for (guint pending = 0; pending < 4; pending++) {
            ApnResult operation = { 0 };

            start ();
            prepare (profile, &operation);
            for (guint step = 0; step < pending; step++)
                reply ("");
            replace_port ();
            reply ("");
            g_assert_cmpuint (environment.wire->len, ==, pending + 1);
            g_assert_true (operation.done && !operation.success);
            g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
            g_assert_true (environment.record && environment.busy);
            g_assert_cmpuint (environment.removes, ==, 0);
            g_assert_cmpuint (apn_get (environment.modem)->prepared_mask, ==, 0);
            g_assert_false (pecm30_apn_quiet (environment.modem, NULL));
            stop (&operation);
        }
    }
}

static void
changed_receipt (GObject *modem, GAsyncResult *result, ApnResult *operation)
{
    replace_port ();
    operation->binding = pecm30_apn_prepare_finish_binding (modem, result, &operation->error);
    operation->done = TRUE;
}

static void
test_completed_port_replaced (void)
{
    ApnResult operation = { 0 };

    start ();
    pecm30_apn_prepare (environment.modem, PECM30_APN_IMS, (GAsyncReadyCallback) changed_receipt, &operation);
    for (guint step = 0; step < 4; step++)
        reply ("");
    g_assert_true (operation.done);
    g_assert_null (operation.binding);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (environment.wire->len, ==, 4);
    g_assert_false (environment.record);
    g_assert_true (pecm30_apn_quiet (environment.modem, NULL));
    stop (&operation);
}

static void
test_unlock_and_removal_boundaries (void)
{
    for (guint failure = 0; failure < 2; failure++) {
        ApnResult operation = { 0 };

        start ();
        prepare (PECM30_APN_IMS, &operation);
        for (guint step = 0; step < 3; step++)
            reply ("");
        if (failure == 0)
            environment.fail_remove = TRUE;
        else
            environment.fail_busy = TRUE;
        reply ("");
        g_assert_true (operation.done);
        g_assert_false (operation.success);
        g_assert_true (environment.record);
        g_assert_cmpuint (apn_get (environment.modem)->prepared_mask, ==, 0);
        g_assert_false (pecm30_apn_quiet (environment.modem, NULL));
        stop (&operation);
    }
}

static void
test_disposal_cannot_transfer_old_completion (void)
{
    ApnResult operation = { 0 };
    ApnResult replacement = { 0 };

    start ();
    prepare (PECM30_APN_IMS, &operation);
    pecm30_apn_dispose (environment.modem);
    drain ();
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    pecm30_apn_setup (environment.modem);
    reply ("");
    g_assert_true (environment.record);
    g_assert_cmpuint (apn_get (environment.modem)->prepared_mask, ==, 0);
    prepare (PECM30_APN_IMS, &replacement);
    g_assert_error (replacement.error, G_IO_ERROR, G_IO_ERROR_EXISTS);
    g_clear_error (&replacement.error);
    g_assert_cmpuint (environment.wire->len, ==, 1);
    stop (&operation);
}

static void
test_quiet_does_not_hide_filesystem_failure (void)
{
    ApnResult operation = { 0 };
    g_autoptr(GError) error = NULL;

    start ();
    environment.fail_intent = TRUE;
    g_assert_false (pecm30_apn_quiet (environment.modem, &error));
    g_assert_nonnull (error);
    g_assert_cmpuint (environment.wire->len, ==, 0);
    stop (&operation);
}

static void
test_abort_keeps_the_command_boundary_and_durable_intent (void)
{
    ApnResult operation = { 0 };
    g_autoptr(GError) error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_CANCELLED, "outer IMS deadline");
    g_autoptr(GVariant) status = NULL;
    gboolean uncertain = FALSE;
    guint32 prepared = 99;

    start ();
    prepare (PECM30_APN_IMS, &operation);
    pecm30_apn_abort (environment.modem, error);
    drain ();
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_nonnull (environment.command);
    g_assert_true (environment.record && environment.busy);
    status = pecm30_apn_snapshot (environment.modem);
    g_assert_true (g_variant_lookup (status, "lock-uncertain", "b", &uncertain));
    g_assert_true (g_variant_lookup (status, "prepared-mask", "u", &prepared));
    g_assert_true (uncertain);
    g_assert_cmpuint (prepared, ==, 0);
    g_assert_null (g_variant_lookup_value (status, "registered", NULL));
    reply ("");
    g_assert_cmpuint (environment.wire->len, ==, 1);
    g_assert_cmpuint (environment.removes, ==, 0);
    g_assert_true (environment.record && environment.busy);
    g_assert_false (pecm30_apn_quiet (environment.modem, NULL));
    stop (&operation);
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/apn/protocol", test_protocol);
    g_test_add_func ("/apn/original-binding-receipt", test_receipt_keeps_original_binding_after_unlock);
    g_test_add_func ("/apn/unowned-intent-shutdown-error", test_unowned_intent_always_returns_shutdown_error);
    g_test_add_func ("/apn/success-serialization", test_success_and_shared_serialization);
    g_test_add_func ("/apn/prerequisites", test_prerequisite_refusals);
    g_test_add_func ("/apn/nv-readonly", test_nv_readonly_and_no_auto_repair);
    g_test_add_func ("/apn/orphan-filesystem", test_orphan_and_filesystem_refusals);
    g_test_add_func ("/apn/command-faults", test_command_faults_never_unlock_or_retry);
    g_test_add_func ("/apn/identity-changes", test_identity_changes_stop_before_next_command);
    g_test_add_func ("/apn/pending-port-replaced", test_pending_port_replaced);
    g_test_add_func ("/apn/completed-port-replaced", test_completed_port_replaced);
    g_test_add_func ("/apn/unlock-boundaries", test_unlock_and_removal_boundaries);
    g_test_add_func ("/apn/dispose-generation", test_disposal_cannot_transfer_old_completion);
    g_test_add_func ("/apn/quiet-filesystem-error", test_quiet_does_not_hide_filesystem_failure);
    g_test_add_func ("/apn/abort-retains-boundary", test_abort_keeps_the_command_boundary_and_durable_intent);
    return g_test_run ();
}
