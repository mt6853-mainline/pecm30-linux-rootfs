#include <gio/gio.h>

typedef GObject MMBaseModem;
typedef GObject MMBaseBearer;
typedef GObjectClass MMBaseBearerClass;
typedef GObject MMPort;
typedef GObject MMPortSerialAt;
#define MM_TYPE_BASE_BEARER G_TYPE_OBJECT
#define MM_BASE_BEARER(object) ((GObject *) (object))
#define MM_PORT_SERIAL(object) ((GObject *) (object))
#define MM_BEARER_CONNECTION_STATUS_DISCONNECTED 0
#define MM_CORE_ERROR G_IO_ERROR
#define MM_CORE_ERROR_FAILED G_IO_ERROR_FAILED
#define MM_CORE_ERROR_CANCELLED G_IO_ERROR_CANCELLED

static struct {
    GTask *task;
    const gchar *binding;
    gboolean busy;
    gboolean private_ims;
    guint preparations;
    guint starts;
} environment;

static void
mm_base_bearer_report_connection_status (GObject *bearer, guint status)
{
    g_assert_cmpuint (status, ==, MM_BEARER_CONNECTION_STATUS_DISCONNECTED);
}

static void
mm_port_serial_at_add_unsolicited_msg_handler (GObject *port, GRegex *regex,
                                               gpointer callback, gpointer data, gpointer destroy)
{
    g_assert_not_reached ();
}

static void
mm_port_serial_close (GObject *port)
{
    g_assert_not_reached ();
}

static gchar *
pecm30_apn_binding_load (GError **error)
{
    return g_strdup (environment.binding);
}

static gchar *
pecm30_apn_prepare_finish_binding (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    g_assert_true (g_task_is_valid (result, modem));
    if (!g_task_propagate_boolean (G_TASK (result), error))
        return NULL;
    return g_strdup (g_task_get_task_data (G_TASK (result)));
}

#define PECM30_APN_DEFAULT 1
static void
pecm30_apn_prepare (MMBaseModem *modem, guint profile, GAsyncReadyCallback callback, gpointer data)
{
    GTask *task = g_task_new (modem, NULL, callback, data);

    g_assert_cmpuint (profile, ==, PECM30_APN_DEFAULT);
    environment.preparations++;
    if (environment.busy) {
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_PENDING, "Another APN owner is active");
        g_object_unref (task);
        return;
    }
    g_assert_null (environment.task);
    g_task_set_task_data (task, g_strdup (environment.binding), g_free);
    environment.task = task;
}

#include "bearer-types.inc"

static gboolean
pecm30_ims_data_available (MMBaseModem *modem)
{
    return !environment.private_ims;
}

static void
pecm30_ims_data_detach (MMBaseModem *modem, GObject *owner)
{
    g_assert_true (((MMBearerPecm30 *) owner)->modem == modem);
}

static void
send_line (MMBearerPecm30 *self, const gchar *line)
{
    g_assert_null (self->worker);
    g_assert_cmpstr (line, ==, "CANCEL");
}

#include "bearer-helpers.inc"
#include "mm-bearer-apn-pecm30.inc"

static void
start_data_worker (MMBearerPecm30 *self)
{
    g_assert_false (self->disposed || self->apn_preparing || self->used || self->apn_cancelled);
    g_assert_true (data_binding_valid (self));
    self->used = TRUE;
    environment.starts++;
}

static void
mm_bearer_pecm30_init (MMBearerPecm30 *self)
{
    g_queue_init (&self->writes);
}

static void
mm_bearer_pecm30_class_init (MMBearerPecm30Class *klass)
{
    G_OBJECT_CLASS (klass)->dispose = dispose;
}

typedef struct {
    gboolean done;
    GError *error;
} Operation;

static void
completed (GObject *bearer, GAsyncResult *result, Operation *operation)
{
    g_assert_false (operation->done);
    operation->done = TRUE;
    g_task_propagate_boolean (G_TASK (result), &operation->error);
}

static void
drain (void)
{
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static MMBearerPecm30 *
start (void)
{
    MMBearerPecm30 *self = g_object_new (mm_bearer_pecm30_get_type (), NULL);

    memset (&environment, 0, sizeof (environment));
    environment.binding = "original-physical-binding";
    self->modem = g_object_new (G_TYPE_OBJECT, NULL);
    return self;
}

static void
reply (gboolean success)
{
    GTask *task = g_steal_pointer (&environment.task);

    g_assert_nonnull (task);
    if (success)
        g_task_return_boolean (task, TRUE);
    else
        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_FAILED, "Shared APN unlock not proved");
    g_object_unref (task);
    drain ();
}

static void
connect_start (MMBearerPecm30 *self, GCancellable *cancellable, Operation *operation)
{
    connect_bearer (MM_BASE_BEARER (self), cancellable, (GAsyncReadyCallback) completed, operation);
    drain ();
}

static void
stop (MMBearerPecm30 *self, Operation *operation)
{
    g_assert_null (environment.task);
    g_object_run_dispose (G_OBJECT (self));
    drain ();
    g_object_unref (self);
    g_clear_error (&operation->error);
}

static void
test_no_worker_before_apn_unlock (void)
{
    MMBearerPecm30 *self = start ();
    Operation operation = { 0 };

    connect_start (self, NULL, &operation);
    g_assert_true (self->apn_preparing);
    g_assert_false (operation.done || self->used);
    g_assert_cmpuint (environment.starts, ==, 0);
    reply (TRUE);
    g_assert_cmpuint (environment.starts, ==, 1);
    g_assert_cmpstr (self->apn_binding, ==, "original-physical-binding");
    stop (self, &operation);
}

static void
test_cancel_and_disconnect_wait_for_unlock (void)
{
    for (guint success = 0; success < 2; success++) {
        MMBearerPecm30 *self = start ();
        Operation operation = { 0 }, shutdown = { 0 };
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();

        connect_start (self, cancellable, &operation);
        g_cancellable_cancel (cancellable);
        disconnect_bearer (MM_BASE_BEARER (self), (GAsyncReadyCallback) completed, &shutdown);
        drain ();
        g_assert_false (operation.done || shutdown.done || self->used);
        reply (success);
        g_assert_true (operation.done && shutdown.done);
        g_assert_nonnull (operation.error);
        if (success) {
            g_assert_no_error (shutdown.error);
            g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        } else
            g_assert_nonnull (shutdown.error);
        g_assert_cmpuint (environment.starts, ==, 0);
        g_clear_error (&shutdown.error);
        stop (self, &operation);
    }
}

static void
test_competing_requests_do_not_replace_tasks (void)
{
    MMBearerPecm30 *self = start ();
    Operation first = { 0 }, second = { 0 }, shutdown = { 0 }, duplicate = { 0 };
    GTask *original;

    connect_start (self, NULL, &first);
    original = self->connect_task;
    connect_start (self, NULL, &second);
    g_assert_true (self->connect_task == original);
    g_assert_error (second.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    disconnect_bearer (MM_BASE_BEARER (self), (GAsyncReadyCallback) completed, &shutdown);
    original = self->disconnect_task;
    disconnect_bearer (MM_BASE_BEARER (self), (GAsyncReadyCallback) completed, &duplicate);
    drain ();
    g_assert_true (self->disconnect_task == original);
    g_assert_error (duplicate.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    reply (TRUE);
    g_assert_true (first.done && shutdown.done);
    g_assert_no_error (shutdown.error);
    g_assert_cmpuint (environment.starts, ==, 0);
    g_clear_error (&second.error);
    g_clear_error (&duplicate.error);
    stop (self, &first);
}

static void
test_ims_exclusion (void)
{
    MMBearerPecm30 *self = start ();
    Operation blocked = { 0 }, raced = { 0 };

    environment.private_ims = TRUE;
    connect_start (self, NULL, &blocked);
    g_assert_error (blocked.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_assert_cmpuint (environment.preparations, ==, 0);
    g_clear_error (&blocked.error);
    environment.private_ims = FALSE;
    connect_start (self, NULL, &raced);
    environment.private_ims = TRUE;
    reply (TRUE);
    g_assert_true (raced.done && raced.error);
    g_assert_cmpuint (environment.starts, ==, 0);
    stop (self, &raced);
}

static void
test_preflight_refusal_does_not_consume_bearer (void)
{
    MMBearerPecm30 *self = start ();
    Operation rejected = { 0 }, retry = { 0 };

    environment.busy = TRUE;
    connect_start (self, NULL, &rejected);
    g_assert_error (rejected.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_assert_false (self->used);
    environment.busy = FALSE;
    connect_start (self, NULL, &retry);
    reply (TRUE);
    g_assert_cmpuint (environment.starts, ==, 1);
    g_clear_error (&rejected.error);
    stop (self, &retry);
}

static void
test_cancel_only_or_disconnect_only_stays_retryable (void)
{
    for (guint cancel_only = 0; cancel_only < 2; cancel_only++) {
        MMBearerPecm30 *self = start ();
        Operation operation = { 0 }, shutdown = { 0 }, retry = { 0 };
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();

        connect_start (self, cancellable, &operation);
        if (cancel_only)
            g_cancellable_cancel (cancellable);
        else
            disconnect_bearer (MM_BASE_BEARER (self), (GAsyncReadyCallback) completed, &shutdown);
        reply (TRUE);
        g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_assert_cmpuint (environment.starts, ==, 0);
        g_assert_false (self->used);
        if (!cancel_only)
            g_assert_true (shutdown.done && !shutdown.error);
        connect_start (self, NULL, &retry);
        reply (TRUE);
        g_assert_cmpuint (environment.starts, ==, 1);
        g_clear_error (&operation.error);
        stop (self, &retry);
    }
}

static void
test_foreign_generation_and_disposal_cannot_start_worker (void)
{
    for (guint disposed = 0; disposed < 2; disposed++) {
        MMBearerPecm30 *self = start ();
        Operation operation = { 0 };

        connect_start (self, NULL, &operation);
        if (disposed)
            g_object_run_dispose (G_OBJECT (self));
        else
            environment.binding = "replacement-physical-binding";
        reply (TRUE);
        g_assert_true (operation.done);
        g_assert_nonnull (operation.error);
        g_assert_cmpuint (environment.starts, ==, 0);
        stop (self, &operation);
    }
}

static void
test_precancelled_connection_has_no_apn_effect (void)
{
    MMBearerPecm30 *self = start ();
    Operation operation = { 0 };
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();

    g_cancellable_cancel (cancellable);
    connect_start (self, cancellable, &operation);
    g_assert_error (operation.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (environment.preparations, ==, 0);
    stop (self, &operation);
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/bearer-apn/no-worker-before-unlock", test_no_worker_before_apn_unlock);
    g_test_add_func ("/bearer-apn/cancel-disconnect-wait", test_cancel_and_disconnect_wait_for_unlock);
    g_test_add_func ("/bearer-apn/concurrent-tasks", test_competing_requests_do_not_replace_tasks);
    g_test_add_func ("/bearer-apn/busy-retry", test_preflight_refusal_does_not_consume_bearer);
    g_test_add_func ("/bearer-apn/ims-exclusion", test_ims_exclusion);
    g_test_add_func ("/bearer-apn/cancel-or-disconnect-retry", test_cancel_only_or_disconnect_only_stays_retryable);
    g_test_add_func ("/bearer-apn/generation-dispose", test_foreign_generation_and_disposal_cannot_start_worker);
    g_test_add_func ("/bearer-apn/precancelled", test_precancelled_connection_has_no_apn_effect);
    return g_test_run ();
}
