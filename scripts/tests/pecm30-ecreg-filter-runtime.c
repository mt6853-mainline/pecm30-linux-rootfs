#include <gio/gio.h>

typedef GObject MMBaseModem;
typedef GObject MMIfaceModem3gpp;
typedef GObject MMPortSerialAt;
typedef GObject MMIfacePortAt;
typedef struct {
    void (*enable_unsolicited_registration_events)(MMIfaceModem3gpp *, gboolean, gboolean, gboolean,
                                                   GAsyncReadyCallback, gpointer);
    gboolean (*enable_unsolicited_registration_events_finish)(MMIfaceModem3gpp *, GAsyncResult *, GError **);
    void (*disable_unsolicited_registration_events)(MMIfaceModem3gpp *, gboolean, gboolean, gboolean,
                                                    GAsyncReadyCallback, gpointer);
    gboolean (*disable_unsolicited_registration_events_finish)(MMIfaceModem3gpp *, GAsyncResult *, GError **);
} MMIfaceModem3gppInterface;

#define MM_BASE_MODEM(value) ((MMBaseModem *) (value))
#define MM_IFACE_PORT_AT(value) ((MMIfacePortAt *) (value))
#define MM_CORE_ERROR G_IO_ERROR
#define MM_CORE_ERROR_FAILED G_IO_ERROR_FAILED
#define MM_CORE_ERROR_UNSUPPORTED G_IO_ERROR_NOT_SUPPORTED
#define mm_obj_msg(...) ((void) 0)
#define mm_obj_warn(...) ((void) 0)

static MMIfaceModem3gppInterface *parent_3gpp_iface;
static GObject *modem, *network;
static GPtrArray *responses;
static guint operations, cases, mode, fail_operation, parent_disables;
static const gchar *reply;
static gboolean query_error, parent_error, missing_network, completed, success, parent_flags[3];
static GError *completion_error;
static gboolean ignore_set, ignore_restore, apply_then_fail, parent_disable_error;

static MMPortSerialAt *pecm30_radio_peek_network(MMBaseModem *source)
{
    g_assert_true(source == modem);
    return missing_network ? NULL : network;
}

static void mm_base_modem_at_command_full(MMBaseModem *source, MMIfacePortAt *port,
    const gchar *command, guint timeout, gboolean cache, gboolean raw, GCancellable *cancellable,
    GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *completion = g_task_new(source, NULL, NULL, NULL);
    g_assert_true(source == modem && port == network);
    g_assert_cmpuint(timeout, ==, 5);
    g_assert_false(cache || raw);
    g_assert_null(cancellable);
    operations++;
    if (apply_then_fail && !g_strcmp0(command, "+ECREG=1"))
        mode = 1;
    if (query_error || operations == fail_operation)
        g_task_return_new_error(completion, G_IO_ERROR, G_IO_ERROR_FAILED, "ECREG readback unsupported");
    else if (!g_strcmp0(command, "+ECREG?"))
        g_task_return_pointer(completion, reply ? g_strdup(reply) : g_strdup_printf("+ECREG: %u", mode), NULL);
    else {
        g_assert_true(!g_strcmp0(command, "+ECREG=1") || !g_strcmp0(command, "+ECREG=0"));
        if (!g_strcmp0(command, "+ECREG=1") && !ignore_set)
            mode = 1;
        if (!g_strcmp0(command, "+ECREG=0") && !ignore_restore)
            mode = 0;
        g_task_return_pointer(completion, g_strdup(""), NULL);
    }
    callback(source, G_ASYNC_RESULT(completion), user_data);
    g_object_unref(completion);
}

static const gchar *mm_base_modem_at_command_full_finish(MMBaseModem *source, GAsyncResult *result, GError **error)
{
    gchar *response = g_task_propagate_pointer(G_TASK(result), error);
    if (response)
        g_ptr_array_add(responses, response);
    return response;
}

#include "ecreg-actual.inc"

static void parent_enable(MMIfaceModem3gpp *source, gboolean cs, gboolean ps, gboolean eps,
                          GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *completion = g_task_new(source, NULL, NULL, NULL);
    parent_flags[0] = cs;
    parent_flags[1] = ps;
    parent_flags[2] = eps;
    if (parent_error)
        g_task_return_new_error(completion, G_IO_ERROR, G_IO_ERROR_FAILED, "Parent setup failed");
    else
        g_task_return_boolean(completion, TRUE);
    callback(source, G_ASYNC_RESULT(completion), user_data);
    g_object_unref(completion);
}

static gboolean parent_finish(MMIfaceModem3gpp *source, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean(G_TASK(result), error);
}

static void parent_disable(MMIfaceModem3gpp *source, gboolean cs, gboolean ps, gboolean eps,
                           GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *completion = g_task_new(source, NULL, NULL, NULL);
    g_assert_cmpint(parent_flags[0], ==, cs);
    g_assert_cmpint(parent_flags[1], ==, ps);
    g_assert_cmpint(parent_flags[2], ==, eps);
    g_assert_null(g_object_get_data(source, ECREG_POLICY_OWNED));
    parent_disables++;
    if (parent_disable_error)
        g_task_return_new_error(completion, G_IO_ERROR, G_IO_ERROR_FAILED, "Parent disable failed");
    else
        g_task_return_boolean(completion, TRUE);
    callback(source, G_ASYNC_RESULT(completion), user_data);
    g_object_unref(completion);
}

static void ready(GObject *source, GAsyncResult *result, gpointer user_data)
{
    success = enable_state_only_cs_registration_finish(source, result, &completion_error);
    completed = TRUE;
}

static void reset(void)
{
    static MMIfaceModem3gppInterface parent = {parent_enable, parent_finish, parent_disable, parent_finish};
    modem = g_object_new(G_TYPE_OBJECT, NULL);
    network = g_object_new(G_TYPE_OBJECT, NULL);
    responses = g_ptr_array_new_with_free_func(g_free);
    parent_3gpp_iface = &parent;
    operations = mode = fail_operation = parent_disables = 0;
    reply = NULL;
    query_error = parent_error = missing_network = completed = success = FALSE;
    completion_error = NULL;
    ignore_set = ignore_restore = apply_then_fail = parent_disable_error = FALSE;
}

static void call(gboolean disabling, gboolean cs, gboolean expected_success, guint expected_operations)
{
    guint before = operations;
    completed = success = FALSE;
    if (disabling)
        disable_state_only_cs_registration(modem, cs, FALSE, TRUE, ready, NULL);
    else
        enable_state_only_cs_registration(modem, cs, FALSE, TRUE, ready, NULL);
    while (!completed)
        g_main_context_iteration(NULL, TRUE);
    g_assert_cmpint(success, ==, expected_success);
    g_assert_cmpuint(operations - before, ==, expected_operations);
    if (parent_3gpp_iface) {
        g_assert_cmpint(parent_flags[0], ==, cs);
        g_assert_false(parent_flags[1]);
        g_assert_true(parent_flags[2]);
    }
    g_clear_error(&completion_error);
    g_assert_cmpuint(modem->ref_count, ==, 1);
    g_assert_cmpuint(network->ref_count, ==, 1);
    g_assert_null(g_object_get_data(modem, ECREG_POLICY_BUSY));
}

static void finish(void)
{
    g_clear_object(&modem);
    g_clear_object(&network);
    g_ptr_array_unref(responses);
    cases++;
}

int main(void)
{
    guint parsed;
    g_assert_true(ecreg_report_mode("\r\n+ECREG: 1\r\n", &parsed));
    g_assert_cmpuint(parsed, ==, 1);
    const gchar *bad[] = {NULL, "", "+ECREG: 3", "+ECREG: 1,1", "+CREG: 1", "+ECREG: 0\r\n+ECREG: 1"};
    for (guint index = 0; index < G_N_ELEMENTS(bad); index++)
        g_assert_false(ecreg_report_mode(bad[index], &parsed));
    reset(); call(FALSE, TRUE, TRUE, 3); g_assert_cmpuint(mode, ==, 1);
    call(TRUE, TRUE, TRUE, 3); g_assert_cmpuint(mode, ==, 0); g_assert_cmpuint(parent_disables, ==, 1); finish();
    reset(); mode = 1; call(FALSE, TRUE, TRUE, 1); call(TRUE, TRUE, TRUE, 0); g_assert_cmpuint(mode, ==, 1); finish();
    reset(); ignore_set = TRUE; call(FALSE, TRUE, FALSE, 5); g_assert_cmpuint(mode, ==, 0);
    g_assert_null(g_object_get_data(modem, ECREG_POLICY_OWNED)); finish();
    for (guint failure = 1; failure <= 3; failure++) {
        reset(); fail_operation = failure; apply_then_fail = failure == 2;
        call(FALSE, TRUE, FALSE, failure == 1 ? 1 : failure + 2);
        g_assert_cmpuint(mode, ==, 0); g_assert_null(g_object_get_data(modem, ECREG_POLICY_OWNED)); finish();
    }
    for (guint failure = 4; failure <= 5; failure++) {
        reset(); ignore_set = TRUE; fail_operation = failure; call(FALSE, TRUE, FALSE, failure);
        g_assert_nonnull(g_object_get_data(modem, ECREG_POLICY_OWNED));
        fail_operation = 0; call(TRUE, TRUE, TRUE, 1); finish();
    }
    for (guint failure = 1; failure <= 3; failure++) {
        reset(); call(FALSE, TRUE, TRUE, 3); fail_operation = operations + failure;
        call(TRUE, TRUE, FALSE, failure == 1 ? 3 : failure);
        g_assert_cmpuint(parent_disables, ==, 0);
        if (failure != 1)
            g_assert_nonnull(g_object_get_data(modem, ECREG_POLICY_OWNED));
        finish();
    }
    reset(); call(FALSE, TRUE, TRUE, 3); ignore_restore = TRUE; call(TRUE, TRUE, FALSE, 3);
    g_assert_cmpuint(mode, ==, 1); g_assert_nonnull(g_object_get_data(modem, ECREG_POLICY_OWNED)); finish();
    reset(); call(FALSE, TRUE, TRUE, 3); missing_network = TRUE; call(TRUE, TRUE, FALSE, 0); finish();
    reset(); call(FALSE, TRUE, TRUE, 3); parent_disable_error = TRUE; call(TRUE, TRUE, FALSE, 3);
    g_assert_cmpuint(mode, ==, 0); finish();
    reset(); query_error = TRUE; call(FALSE, TRUE, FALSE, 1); finish();
    reset(); reply = ""; call(FALSE, TRUE, FALSE, 1); finish();
    reset(); reply = "+ECREG: 7"; call(FALSE, TRUE, FALSE, 1); finish();
    reset(); missing_network = TRUE; call(FALSE, TRUE, FALSE, 0); finish();
    reset(); parent_error = TRUE; call(FALSE, TRUE, FALSE, 0); finish();
    reset(); call(FALSE, FALSE, TRUE, 0); call(TRUE, FALSE, TRUE, 0); finish();
    reset(); parent_3gpp_iface = NULL; call(FALSE, TRUE, FALSE, 0); finish();
    g_print("ECREG native apply/readback/restore: %u actual async-C cases passed; no hardware access\n", cases);
    return 0;
}
