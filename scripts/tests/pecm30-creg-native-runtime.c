#include <gio/gio.h>

typedef GObject MMBaseModem;
typedef GObject MMIfaceModem3gpp;
typedef GObject MMPortSerialAt;
typedef GObject MMIfacePortAt;

typedef struct {
    void (*enable_unsolicited_registration_events) (MMIfaceModem3gpp *, gboolean, gboolean, gboolean,
                                                    GAsyncReadyCallback, gpointer);
    gboolean (*enable_unsolicited_registration_events_finish) (MMIfaceModem3gpp *, GAsyncResult *, GError **);
} MMIfaceModem3gppInterface;

#define MM_BASE_MODEM(value) ((MMBaseModem *) (value))
#define MM_IFACE_PORT_AT(value) ((MMIfacePortAt *) (value))
#define MM_CORE_ERROR G_IO_ERROR
#define MM_CORE_ERROR_FAILED G_IO_ERROR_FAILED
#define MM_CORE_ERROR_UNSUPPORTED G_IO_ERROR_NOT_SUPPORTED
#define mm_obj_info(...) ((void) 0)
#define mm_obj_msg(...) ((void) 0)
#define mm_obj_warn(...) ((void) 0)

static MMIfaceModem3gppInterface *parent_3gpp_iface;
static GObject *modem, *primary, *secondary, *network;
static GPtrArray *responses;
static guint operations, fail_operation, cases;
static guint modes[3];
static gboolean parent_error, parent_flags[3], verify_ignored, missing_primary, duplicate_secondary;
static gboolean missing_network, duplicate_network;
static gboolean empty_reply, malformed_reply;
static gboolean completed, success;
static GError *completion_error;

static MMPortSerialAt *pecm30_radio_peek_network(MMBaseModem *source)
{
    g_assert_true(source == modem);
    return missing_network ? NULL : duplicate_network ? primary : network;
}

static void mm_base_modem_at_command_full(MMBaseModem *source, MMIfacePortAt *port,
    const gchar *command, guint timeout, gboolean cache, gboolean raw, GCancellable *cancellable,
    GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *completion = g_task_new(source, NULL, NULL, NULL);
    guint slot = port == primary ? 0 : port == secondary ? 1 : 2;

    g_assert_true(source == modem && port == (duplicate_network ? primary : network));
    g_assert_cmpuint(timeout, ==, 5);
    g_assert_false(cache || raw);
    g_assert_null(cancellable);
    operations++;
    if (operations == fail_operation)
        g_task_return_new_error(completion, G_IO_ERROR, G_IO_ERROR_FAILED, "Injected AT operation failure");
    else if (!g_strcmp0(command, "+CREG?")) {
        gchar *reply = empty_reply ? g_strdup("") : malformed_reply ? g_strdup("+CREG: 1") :
            g_strdup_printf("+CREG: %u,1,\"0032\",\"2200A0004\",11", modes[slot]);
        g_task_return_pointer(completion, reply, NULL);
    }
    else {
        g_assert_cmpstr(command, ==, "+CREG=1");
        if (!verify_ignored)
            modes[slot] = 1;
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

#include "creg-actual.inc"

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
    primary = g_object_new(G_TYPE_OBJECT, NULL);
    secondary = g_object_new(G_TYPE_OBJECT, NULL);
    network = g_object_new(G_TYPE_OBJECT, NULL);
    responses = g_ptr_array_new_with_free_func(g_free);
    parent_3gpp_iface = &parent;
    operations = fail_operation = 0;
    modes[0] = modes[1] = modes[2] = 2;
    parent_error = verify_ignored = missing_primary = duplicate_secondary = FALSE;
    missing_network = duplicate_network = FALSE;
    empty_reply = malformed_reply = FALSE;
    completed = success = FALSE;
    completion_error = NULL;
}

static void finish(gboolean cs, gboolean expected_success)
{
    enable_state_only_cs_registration(modem, cs, FALSE, TRUE, ready, NULL);
    while (!completed)
        g_main_context_iteration(NULL, TRUE);
    g_assert_cmpint(success, ==, expected_success);
    g_assert_cmpint(parent_flags[0], ==, cs);
    g_assert_false(parent_flags[1]);
    g_assert_true(parent_flags[2]);
    g_clear_error(&completion_error);
    g_assert_cmpuint(primary->ref_count, ==, 1);
    if (secondary)
        g_assert_cmpuint(secondary->ref_count, ==, 1);
    g_assert_cmpuint(network->ref_count, ==, 1);
    g_assert_cmpuint(modem->ref_count, ==, 1);
    g_clear_object(&modem);
    g_clear_object(&primary);
    g_clear_object(&secondary);
    g_clear_object(&network);
    g_ptr_array_unref(responses);
    cases++;
}

int main(void)
{
    guint mode;

    g_assert_true(creg_report_mode("\r\n+CREG: 2,1,\"0032\",\"2200A0004\",11\r\n", &mode));
    g_assert_cmpuint(mode, ==, 2);
    const gchar *bad[] = {NULL, "", "+CREG: 1", "+CREG: 1,\"0032\",\"2200A0004\"",
                           "+CREG: 4,1", "+CREG: 2,11", "+CREG: 2,1garbage", "+CREG: 2,1\r\n+CREG: 1,1"};
    for (guint index = 0; index < G_N_ELEMENTS(bad); index++)
        g_assert_false(creg_report_mode(bad[index], &mode));
    reset(); finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    g_assert_true(creg_report_mode("+CREG: 3,1,\"580032\",\"221019002\",11,0,0", &mode));
    g_assert_cmpuint(mode, ==, 3);
    reset(); modes[0] = modes[1] = modes[2] = 3; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    for (guint failure = 1; failure <= 3; failure++) {
        reset(); fail_operation = failure; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, failure);
    }
    reset(); modes[2] = 0; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 1);
    reset(); modes[2] = 1; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 1);
    reset(); finish(FALSE, TRUE); g_assert_cmpuint(operations, ==, 0);
    reset(); parent_error = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 0);
    reset(); verify_ignored = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 3);
    reset(); modes[2] = 3; verify_ignored = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 3);
    reset(); missing_primary = TRUE; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    reset(); g_clear_object(&secondary); finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    reset(); duplicate_secondary = TRUE; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    reset(); missing_network = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 0);
    reset(); duplicate_network = TRUE; finish(TRUE, TRUE); g_assert_cmpuint(operations, ==, 3);
    reset(); empty_reply = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 1);
    reset(); malformed_reply = TRUE; finish(TRUE, FALSE); g_assert_cmpuint(operations, ==, 1);
    g_print("native-network-only state CREG: %u actual async-C cases passed; EPS/PS parent flags preserved; no hardware access\n", cases);
    return 0;
}
