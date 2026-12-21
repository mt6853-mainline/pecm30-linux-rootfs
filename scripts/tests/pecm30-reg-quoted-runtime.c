#include <gio/gio.h>

typedef GObject MMBaseModem;
typedef GObject MMIfaceModem3gpp;
typedef GObject MMPortSerialAt;
typedef GObject MMIfacePortAt;
typedef struct {
    void (*enable_unsolicited_registration_events)(MMIfaceModem3gpp *, gboolean, gboolean, gboolean,
                                                   GAsyncReadyCallback, gpointer);
    gboolean (*enable_unsolicited_registration_events_finish)(MMIfaceModem3gpp *, GAsyncResult *, GError **);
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
static guint operations, cases;
static const gchar *reply;
static gboolean query_error, parent_error, missing_network, completed, success, parent_flags[3];
static GError *completion_error;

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
    g_assert_true(!g_strcmp0(command, "+EMDVER?") || !g_strcmp0(command, "+EREG?"));
    g_assert_cmpuint(timeout, ==, 5);
    g_assert_false(cache || raw);
    g_assert_null(cancellable);
    operations++;
    if (query_error)
        g_task_return_new_error(completion, G_IO_ERROR, G_IO_ERROR_FAILED, "ECREG readback unsupported");
    else if (!g_strcmp0(command, "+EMDVER?"))
        g_task_return_pointer(completion, reply ? g_strdup(reply) : NULL, NULL);
    else
        g_task_return_pointer(completion, g_strdup("+EREG: 0,1"), NULL);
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

static void ready(GObject *source, GAsyncResult *result, gpointer user_data)
{
    success = enable_state_only_cs_registration_finish(source, result, &completion_error);
    completed = TRUE;
}

static void reset(void)
{
    static MMIfaceModem3gppInterface parent = {parent_enable, parent_finish};
    modem = g_object_new(G_TYPE_OBJECT, NULL);
    network = g_object_new(G_TYPE_OBJECT, NULL);
    responses = g_ptr_array_new_with_free_func(g_free);
    parent_3gpp_iface = &parent;
    operations = 0;
    reply = "+EMDVER: \"REG_REPORT_MODE\",\"5\"";
    query_error = parent_error = missing_network = completed = success = FALSE;
    completion_error = NULL;
}

static void finish(gboolean cs, gboolean expected_success, guint expected_operations)
{
    enable_state_only_cs_registration(modem, cs, FALSE, TRUE, ready, NULL);
    while (!completed)
        g_main_context_iteration(NULL, TRUE);
    g_assert_cmpint(success, ==, expected_success);
    g_assert_cmpuint(operations, ==, expected_operations);
    if (parent_3gpp_iface) {
        g_assert_cmpint(parent_flags[0], ==, cs);
        g_assert_false(parent_flags[1]);
        g_assert_true(parent_flags[2]);
    }
    g_clear_error(&completion_error);
    g_assert_cmpuint(modem->ref_count, ==, 1);
    g_assert_cmpuint(network->ref_count, ==, 1);
    g_clear_object(&modem);
    g_clear_object(&network);
    g_ptr_array_unref(responses);
    cases++;
}

int main(void)
{
    guint mode;
    g_assert_true(ereg_report_mode("\r\n+EREG: 1,1\r\n", &mode));
    g_assert_cmpuint(mode, ==, 1);
    const gchar *bad[] = {NULL, "", "+EREG: 30", "+EREG: 1", "+CREG: 1", "+EREG: 0,1\r\n+EREG: 1,1"};
    for (guint index = 0; index < G_N_ELEMENTS(bad); index++)
        g_assert_false(ereg_report_mode(bad[index], &mode));
    g_assert_true(registration_feature_version("+EMDVER: \"OTHER\",9\r\n+EMDVER: \"REG_REPORT_MODE\",5", &mode));
    g_assert_cmpuint(mode, ==, 5);
    g_assert_true(registration_feature_version("+EMDVER: \"LWCTG one MD\",\"1\"\r\n\r\n+EMDVER: \"REG_REPORT_MODE\",\"5\"", &mode));
    g_assert_cmpuint(mode, ==, 5);
    g_assert_false(registration_feature_version("+EMDVER: \"REG_REPORT_MODE\",\"5", &mode));
    g_assert_false(registration_feature_version("+EMDVER: \"REG_REPORT_MODE\",5\"", &mode));
    g_assert_false(registration_feature_version("+EMDVER: \"OTHER\",9", &mode));
    g_assert_false(registration_feature_version("+EMDVER: \"REG_REPORT_MODE\",5\r\n+EMDVER: \"REG_REPORT_MODE\",5", &mode));
    g_assert_false(registration_feature_version("+EMDVER: \"REG_REPORT_MODE\",256", &mode));
    reset(); finish(TRUE, TRUE, 2);
    reset(); reply = "+EMDVER: REG_REPORT_MODE,0"; finish(TRUE, TRUE, 2);
    reset(); query_error = TRUE; finish(TRUE, FALSE, 1);
    reset(); reply = NULL; finish(TRUE, FALSE, 1);
    reset(); reply = ""; finish(TRUE, FALSE, 2);
    reset(); reply = "+EMDVER: REG_REPORT_MODE,999"; finish(TRUE, FALSE, 2);
    reset(); missing_network = TRUE; finish(TRUE, FALSE, 0);
    reset(); parent_error = TRUE; finish(TRUE, FALSE, 0);
    reset(); finish(FALSE, TRUE, 0);
    reset(); parent_3gpp_iface = NULL; finish(TRUE, FALSE, 0);
    g_print("Registration feature/EREG native read-only query: %u actual async-C cases passed; no setters and no hardware access\n", cases);
    return 0;
}
