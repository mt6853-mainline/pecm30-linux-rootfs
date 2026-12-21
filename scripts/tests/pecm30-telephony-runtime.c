#include <gio/gio.h>
#include <libmm-glib.h>
#include <string.h>
#include "pecm30-telephony-protocol.h"

typedef GObject MMIfacePortAt;
typedef GObject MMBaseCall;
typedef struct {
    GObject parent;
    gboolean pdu_mode;
    gboolean clcc_supported;
    gboolean voice_reporting_enabled;
    gboolean call_reload_again;
    guint call_reload_source;
} FakeModem;
typedef GObjectClass FakeModemClass;
typedef FakeModem MMBaseModem;
typedef FakeModem MMBroadbandModem;
typedef FakeModem MMBroadbandModemPecm30;
typedef FakeModem MMIfaceModemVoice;
typedef GObject MMPortSerialAt;
typedef GObject MMPort;
typedef GObject MMPortSerial;
typedef struct {
    void (*parse_unsolicited) (MMPortSerial *, GByteArray *);
} MMPortSerialClass;
typedef struct {
    guint index;
    guint reference;
    guint8 pdu[200];
    guint length;
    guint message_start;
} MMSmsPart;

typedef struct {
    GObject parent;
    MMBaseModem *modem;
    GList *parts;
} MMBaseSms;
typedef struct {
    GObjectClass parent;
    void (*send) (MMBaseSms *, GAsyncReadyCallback, gpointer);
    gboolean (*send_finish) (MMBaseSms *, GAsyncResult *, GError **);
    void (*store) (MMBaseSms *, MMSmsStorage, GAsyncReadyCallback, gpointer);
    gboolean (*store_finish) (MMBaseSms *, GAsyncResult *, GError **);
} MMBaseSmsClass;

#define MM_TYPE_BASE_SMS (fake_base_sms_get_type ())
#define MM_BASE_SMS(object) ((MMBaseSms *) (object))
#define MM_BASE_SMS_CLASS(klass) ((MMBaseSmsClass *) (klass))
#define MM_BASE_SMS_MODEM "sms-modem"
#define MM_BASE_MODEM(object) ((MMBaseModem *) (object))
#define MM_BROADBAND_MODEM(object) ((MMBroadbandModem *) (object))
#define MM_IFACE_PORT_AT(object) ((MMIfacePortAt *) (object))
#define MM_IS_PORT_SERIAL_AT(object) G_IS_OBJECT (object)
#define MM_PORT_SERIAL(object) ((MMPortSerial *) (object))
#define MM_PORT_SERIAL_GET_CLASS(object) (&serial_class)
#define MM_IFACE_MODEM_MESSAGING_SMS_PDU_MODE "pdu-mode"
#define MM_IFACE_MODEM_VOICE_PERIODIC_CALL_LIST_CHECK_DISABLED "poll-disabled"
#define MM_IFACE_MODEM_VOICE_INDICATION_CALL_LIST_RELOAD_ENABLED "indication-reload"
#define MM_BASE_SMS_DEFAULT_SEND_TIMEOUT 300
#define SMS_PART_INVALID_INDEX G_MAXUINT

typedef struct {
    GPtrArray *commands;
    guint failure_at;
    GQuark failure_domain;
    gint failure_code;
    gboolean invalid_reference;
    gboolean storage_failure;
    gboolean missing_sms_port;
    MMPort *sms_port;
    guint lock_count;
    guint unlock_count;
    guint pdu_count;
    guint last_timeout;
    MMPortSerialAt *primary;
    gchar *relayed;
    gboolean call_flags[3];
} Environment;

typedef struct {
    gchar *response;
    GError *error;
} Response;

static Environment environment;
static MMPortSerialClass serial_class;

G_DEFINE_TYPE (FakeModem, fake_modem, G_TYPE_OBJECT)
G_DEFINE_TYPE (MMBaseSms, fake_base_sms, G_TYPE_OBJECT)

static void
modem_get_property (GObject *object, guint identifier, GValue *value, GParamSpec *specification)
{
    if (identifier == 1)
        g_value_set_boolean (value, ((FakeModem *) object)->pdu_mode);
    else
        g_value_set_boolean (value, FALSE);
}

static void
modem_set_property (GObject *object, guint identifier, const GValue *value, GParamSpec *specification)
{
    if (identifier == 1)
        ((FakeModem *) object)->pdu_mode = g_value_get_boolean (value);
}

static void
fake_modem_class_init (FakeModemClass *klass)
{
    klass->get_property = modem_get_property;
    klass->set_property = modem_set_property;
    g_object_class_install_property (klass, 1, g_param_spec_boolean ("pdu-mode", "pdu", "pdu", TRUE, G_PARAM_READWRITE));
    g_object_class_install_property (klass, 2, g_param_spec_boolean ("poll-disabled", "poll", "poll", FALSE, G_PARAM_READWRITE));
    g_object_class_install_property (klass, 3, g_param_spec_boolean ("indication-reload", "reload", "reload", FALSE, G_PARAM_READWRITE));
}

static void fake_modem_init (FakeModem *self) { self->pdu_mode = TRUE; }

static void
sms_get_property (GObject *object, guint identifier, GValue *value, GParamSpec *specification)
{
    g_value_set_object (value, ((MMBaseSms *) object)->modem);
}

static void
sms_set_property (GObject *object, guint identifier, const GValue *value, GParamSpec *specification)
{
    g_set_object (&((MMBaseSms *) object)->modem, g_value_get_object (value));
}

static void
base_sms_finalize (GObject *object)
{
    MMBaseSms *self = (MMBaseSms *) object;

    g_clear_object (&self->modem);
    g_list_free (self->parts);
    G_OBJECT_CLASS (fake_base_sms_parent_class)->finalize (object);
}

static void
fake_base_sms_class_init (MMBaseSmsClass *klass)
{
    GObjectClass *object = G_OBJECT_CLASS (klass);

    object->get_property = sms_get_property;
    object->set_property = sms_set_property;
    object->finalize = base_sms_finalize;
    g_object_class_install_property (object, 1,
        g_param_spec_object ("sms-modem", "modem", "modem", fake_modem_get_type (), G_PARAM_READWRITE));
}

static void fake_base_sms_init (MMBaseSms *self) {}
static GList *mm_base_sms_get_parts (MMBaseSms *self) { return self->parts; }
static guint mm_sms_part_get_index (MMSmsPart *part) { return part->index; }
static void mm_sms_part_set_index (MMSmsPart *part, guint index) { part->index = index; }
static void mm_sms_part_set_message_reference (MMSmsPart *part, guint reference) { part->reference = reference; }
static void mm_broadband_modem_unlock_sms_storages (MMBroadbandModem *modem, gboolean mem1, gboolean mem2)
{
    g_assert_false (mem1);
    g_assert_true (mem2);
    environment.unlock_count++;
}

static guint8 *
mm_sms_part_3gpp_get_submit_pdu (MMSmsPart *part, guint *length, guint *message_start, gpointer object, GError **error)
{
    environment.pdu_count++;
    *length = part->length;
    *message_start = part->message_start;
    return g_memdup2 (part->pdu, part->length);
}

static MMIfacePortAt *mm_base_modem_get_best_at_port (MMBaseModem *modem, GError **error)
{
    return (MMIfacePortAt *) g_object_ref (modem);
}

static MMPort *mm_base_modem_peek_port (MMBaseModem *modem, const gchar *name)
{
    g_assert_cmpstr (name, ==, "gsmtty5");
    return environment.missing_sms_port ? NULL : environment.sms_port;
}

static void response_free (Response *response)
{
    g_free (response->response);
    g_clear_error (&response->error);
    g_free (response);
}

static void
mm_base_modem_at_command_full (MMBaseModem *modem, MMIfacePortAt *port, const gchar *command,
                              guint timeout, gboolean cached, gboolean raw, GCancellable *cancellable,
                              GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *result = g_task_new (modem, NULL, NULL, NULL);
    Response *response = g_new0 (Response, 1);
    guint position;

    g_assert_false (cached);
    g_assert_false (raw);
    g_assert_nonnull (port);
    if (g_str_has_prefix (command, "+CMGS="))
        g_assert_true (port == environment.sms_port);
    g_assert_null (cancellable);
    environment.last_timeout = timeout;
    g_ptr_array_add (environment.commands, g_strdup (command));
    position = environment.commands->len;
    if (position == environment.failure_at)
        response->error = g_error_new_literal (environment.failure_domain, environment.failure_code, "synthetic terminal or timeout");
    else if (environment.invalid_reference)
        response->response = g_strdup ("+CMGS: 1000");
    else if (g_str_equal (command, "+CLCC=?") || g_str_equal (command, "+ECPI=4294967295"))
        response->response = g_strdup ("");
    else if (g_str_equal (command, "+CPMS=?"))
        response->response = g_strdup ("+CPMS: (\"SM\"), (\"SM\"), (\"SM\")");
    else
        response->response = g_strdup_printf (g_str_has_prefix (command, "+CMGW=") ? "+CMGW: %u" : "+CMGS: %u", position);
    g_task_set_task_data (result, response, (GDestroyNotify) response_free);
    callback (G_OBJECT (modem), G_ASYNC_RESULT (result), user_data);
    g_object_unref (result);
}

static const gchar *
mm_base_modem_at_command_full_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    Response *response = g_task_get_task_data (G_TASK (result));

    if (response->error) {
        if (error)
            *error = g_error_copy (response->error);
        return NULL;
    }
    return response->response;
}

static void
mm_base_modem_at_command (MMBaseModem *modem, const gchar *command, guint timeout, gboolean cached,
                         GAsyncReadyCallback callback, gpointer user_data)
{
    mm_base_modem_at_command_full (modem, (MMIfacePortAt *) modem, command, timeout, cached, FALSE, NULL, callback, user_data);
}

#define mm_base_modem_at_command_finish mm_base_modem_at_command_full_finish

static void
mm_broadband_modem_lock_sms_storages (MMBroadbandModem *modem, MMSmsStorage mem1, MMSmsStorage mem2,
                                    GAsyncReadyCallback callback, gpointer user_data)
{
    GTask *result = g_task_new (modem, NULL, NULL, NULL);

    g_assert_cmpint (mem1, ==, MM_SMS_STORAGE_UNKNOWN);
    g_assert_cmpint (mem2, ==, MM_SMS_STORAGE_SM);
    environment.lock_count++;
    if (environment.storage_failure)
        g_task_return_new_error (result, MM_CORE_ERROR, MM_CORE_ERROR_FAILED, "synthetic lock failure");
    else
        g_task_return_boolean (result, TRUE);
    callback (G_OBJECT (modem), G_ASYNC_RESULT (result), user_data);
    g_object_unref (result);
}

static gboolean
mm_broadband_modem_lock_sms_storages_finish (MMBroadbandModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static MMBaseCall *
mm_base_call_new (MMBaseModem *modem, MMCallDirection direction, const gchar *number,
                  gboolean incoming_timeout, gboolean dialing, gboolean ringing)
{
    environment.call_flags[0] = incoming_timeout;
    environment.call_flags[1] = dialing;
    environment.call_flags[2] = ringing;
    return g_object_new (G_TYPE_OBJECT, NULL);
}

static MMPortSerialAt *mm_base_modem_peek_port_primary (MMBaseModem *modem) { return environment.primary; }
static void parse_unsolicited (MMPortSerial *port, GByteArray *buffer)
{
    g_assert_true (port == environment.primary);
    g_free (environment.relayed);
    environment.relayed = g_strndup ((const gchar *) buffer->data, buffer->len);
}

static guint fake_timeout_add_seconds (guint seconds, GSourceFunc callback, gpointer user_data)
{
    g_assert_cmpuint (seconds, ==, 1);
    return g_idle_add (callback, user_data);
}

static gboolean
mm_3gpp_parse_cpms_test_response (const gchar *response, GArray **mem1, GArray **mem2, GArray **mem3, GError **error)
{
    MMSmsStorage storage = MM_SMS_STORAGE_SM;

    if (!g_str_has_prefix (response, "+CPMS:")) {
        g_set_error_literal (error, MM_CORE_ERROR, MM_CORE_ERROR_FAILED, "synthetic malformed storage response");
        return FALSE;
    }
    *mem1 = g_array_new (FALSE, FALSE, sizeof (storage));
    *mem2 = g_array_new (FALSE, FALSE, sizeof (storage));
    *mem3 = g_array_new (FALSE, FALSE, sizeof (storage));
    g_array_append_val (*mem1, storage);
    g_array_append_val (*mem2, storage);
    g_array_append_val (*mem3, storage);
    return TRUE;
}

#define g_timeout_add_seconds fake_timeout_add_seconds
static gboolean messaging_storage_probe (GTask *task);

#include "telephony-actual.inc"

typedef struct { gboolean done; gboolean success; GError *error; } Completion;

static void operation_done (GObject *object, GAsyncResult *result, gpointer user_data)
{
    Completion *completion = user_data;

    completion->success = g_task_propagate_boolean (G_TASK (result), &completion->error);
    completion->done = TRUE;
}

static void await_completion (Completion *completion)
{
    while (!completion->done)
        g_main_context_iteration (NULL, TRUE);
    while (g_main_context_pending (NULL))
        g_main_context_iteration (NULL, FALSE);
}

static void reset_environment (void)
{
    g_clear_pointer (&environment.commands, g_ptr_array_unref);
    g_clear_pointer (&environment.relayed, g_free);
    g_clear_object (&environment.sms_port);
    memset (&environment, 0, sizeof (environment));
    environment.commands = g_ptr_array_new_with_free_func (g_free);
    environment.sms_port = g_object_new (G_TYPE_OBJECT, NULL);
}

static MMBaseSms *new_sms (MMBaseModem *modem, MMSmsPart *parts, guint count)
{
    MMBaseSms *sms = mm_sms_pecm30_new (modem);

    for (guint position = 0; position < count; position++) {
        parts[position] = (MMSmsPart) { .index = SMS_PART_INVALID_INDEX, .pdu = {0, 1, 2, 3}, .length = 4, .message_start = 1 };
        sms->parts = g_list_append (sms->parts, &parts[position]);
    }
    return sms;
}

int main (void)
{
    MMBaseModem *modem = g_object_new (fake_modem_get_type (), NULL);
    MMSmsPart parts[3];

    {
        guint reference = 0;
        const gchar *bad[] = {"", "+CMGS: -1", "+CMGS: 256", "+CMGS: 1garbage", "+CMGW: 1",
            "+CMGS: 1\r\n+CMGS: 2", "+CMGS: 1,\"ABC\"", "+CMGS: 1,\"ZZ\"", "+CMGS: 1,\"00",
            "+CMGS: 1,", "+CMGS: 1,\"00\"extra", "+CMGS: 99999999999999999999999999"};
        guint8 pdu[200] = {0};

        g_assert_true (pecm30_sms_reference ("\r\n+CMGS: 0\r\n", FALSE, &reference));
        g_assert_cmpuint (reference, ==, 0);
        g_assert_true (pecm30_sms_reference ("+CMGS: 255, \"A0FF\"", FALSE, &reference));
        g_assert_cmpuint (reference, ==, 255);
        g_assert_true (pecm30_sms_reference ("+CMGW: 4294967294", TRUE, &reference));
        g_assert_cmpuint (reference, ==, G_MAXUINT - 1);
        g_assert_false (pecm30_sms_reference ("+CMGW: 4294967295", TRUE, &reference));
        for (guint position = 0; position < G_N_ELEMENTS (bad); position++)
            g_assert_false (pecm30_sms_reference (bad[position], FALSE, &reference));
        g_assert_false (pecm30_sms_reference ("+CMGW: 4294967296", TRUE, &reference));
        g_assert_null (pecm30_sms_command (FALSE, NULL, 2, 1));
        g_assert_null (pecm30_sms_command (FALSE, pdu, 0, 0));
        g_assert_null (pecm30_sms_command (FALSE, pdu, 1, 1));
        g_assert_null (pecm30_sms_command (FALSE, pdu, 177, 1));
        g_assert_null (pecm30_sms_command (FALSE, pdu, 3, 2));
        for (guint length = 2; length <= 176; length++) {
            gchar *command = pecm30_sms_command (FALSE, pdu, length, 1);

            g_assert_nonnull (command);
            g_assert_cmpuint (strlen (command), <, 512);
            g_assert_null (strchr (command, '\r'));
            g_assert_null (strchr (command, '\x1a'));
            g_free (command);
        }
        pdu[0] = 3;
        {
            gchar *command = pecm30_sms_command (FALSE, pdu, 6, 4);

            g_assert_cmpstr (command, ==, "+CMGS=2,\"030000000000\"");
            g_free (command);
        }
        {
            GString *response = g_string_new ("\r\n+CPMS: \"SM\", 0, 50, \"SM\", 0, 50, \"SM\", 0, 50\r\nOK\r\n");

            pecm30_normalize_cpms (response);
            g_assert_cmpstr (response->str, ==, "\r\n+CPMS: \"SM\",0,50,\"SM\",0,50,\"SM\",0,50\r\nOK\r\n");
            g_string_assign (response, "\r\n+CMGR: 1, 2, 3\r\nOK\r\n");
            pecm30_normalize_cpms (response);
            g_assert_cmpstr (response->str, ==, "\r\n+CMGR: 1, 2, 3\r\nOK\r\n");
            g_string_assign (response, "+CPMS: \"S M\", 1, 50, \"SM\", 0, 50");
            pecm30_normalize_cpms (response);
            g_assert_cmpstr (response->str, ==, "+CPMS: \"S M\",1,50,\"SM\",0,50");
            g_string_free (response, TRUE);
        }
    }
    for (guint scenario = 0; scenario < 11; scenario++) {
        Completion completion = {0};
        Completion competing = {0};
        MMBaseSms *sms;

        reset_environment ();
        sms = new_sms (modem, parts, scenario == 1 || scenario == 5 ? 2 : 1);
        modem->pdu_mode = scenario != 2;
        if (scenario == 3) {
            environment.failure_at = 1;
            environment.failure_domain = MM_SERIAL_ERROR;
        } else if (scenario == 4)
            environment.invalid_reference = TRUE;
        else if (scenario == 5) {
            environment.failure_at = 2;
            environment.failure_domain = MM_MESSAGE_ERROR;
        } else if (scenario == 6)
            parts[0].length = 177;
        else if (scenario == 8)
            environment.storage_failure = TRUE;
        else if (scenario == 10)
            environment.missing_sms_port = TRUE;
        if (scenario == 7 || scenario == 8)
            store_sms (sms, MM_SMS_STORAGE_SM, operation_done, &completion);
        else
            send_sms (sms, operation_done, &completion);
        if (scenario == 9)
            send_sms (sms, operation_done, &competing);
        await_completion (&completion);
        g_assert_cmpint (completion.success, ==, scenario == 0 || scenario == 1 || scenario == 7 || scenario == 9);
        g_clear_error (&completion.error);
        g_assert_false (((MMSmsPecm30 *) sms)->busy);
        if (scenario == 0 || scenario == 1 || scenario == 9) {
            g_assert_cmpstr (g_ptr_array_index (environment.commands, 0), ==, "+CMGS=3,\"00010203\"");
            g_assert_cmpuint (parts[0].reference, ==, 1);
            g_assert_cmpuint (environment.last_timeout, ==, 300);
        }
        if (scenario == 2 || scenario == 6 || scenario == 8 || scenario == 10)
            g_assert_cmpuint (environment.commands->len, ==, 0);
        if (scenario == 3 || scenario == 4) {
            guint previous = environment.commands->len;

            completion = (Completion) {0};
            send_sms (sms, operation_done, &completion);
            await_completion (&completion);
            g_assert_false (completion.success);
            g_assert_cmpuint (environment.commands->len, ==, previous);
            g_clear_error (&completion.error);
        }
        if (scenario == 5) {
            completion = (Completion) {0};
            environment.failure_at = 0;
            send_sms (sms, operation_done, &completion);
            await_completion (&completion);
            g_assert_true (completion.success);
            g_assert_cmpuint (environment.commands->len, ==, 3);
            g_assert_cmpuint (parts[0].reference, ==, 1);
            g_assert_cmpuint (parts[1].reference, ==, 3);
        }
        if (scenario == 7) {
            g_assert_cmpstr (g_ptr_array_index (environment.commands, 0), ==, "+CMGW=3,2,\"00010203\"");
            g_assert_cmpuint (parts[0].index, ==, 1);
            g_assert_cmpuint (environment.lock_count, ==, 1);
            g_assert_cmpuint (environment.unlock_count, ==, 1);
            g_assert_cmpuint (environment.last_timeout, ==, 10);
        }
        if (scenario == 8)
            g_assert_cmpuint (environment.unlock_count, ==, 0);
        if (scenario == 9) {
            await_completion (&competing);
            g_assert_false (competing.success);
            g_assert_cmpuint (environment.commands->len, ==, 1);
            g_clear_error (&competing.error);
        }
        g_object_unref (sms);
    }
    for (guint fail = 0; fail < 2; fail++) {
        Completion completion = {0};
        MMBaseCall *call;

        reset_environment ();
        environment.failure_at = fail;
        environment.failure_domain = MM_MOBILE_EQUIPMENT_ERROR;
        voice_check_support (modem, operation_done, &completion);
        await_completion (&completion);
        g_assert_cmpint (completion.success, ==, !fail);
        g_assert_cmpuint (environment.commands->len, ==, 1);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 0), ==, "+CLCC=?");
        g_assert_cmpint (modem->clcc_supported, ==, !fail);
        call = create_call (modem, MM_CALL_DIRECTION_OUTGOING, "+123");
        g_assert_cmpint (environment.call_flags[0], ==, !fail);
        g_assert_cmpint (environment.call_flags[1], ==, !fail);
        g_assert_cmpint (environment.call_flags[2], ==, !fail);
        g_assert_cmpuint (environment.commands->len, ==, 1);
        g_object_unref (call);
        g_clear_error (&completion.error);
    }
    for (guint fail = 0; fail < 2; fail++) {
        Completion completion = {0};

        reset_environment ();
        environment.failure_at = fail;
        environment.failure_domain = MM_MOBILE_EQUIPMENT_ERROR;
        voice_enable_events (modem, operation_done, &completion);
        await_completion (&completion);
        g_assert_cmpint (completion.success, ==, !fail);
        g_assert_cmpint (modem->voice_reporting_enabled, ==, !fail);
        g_assert_cmpuint (environment.commands->len, ==, 1);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 0), ==, "+ECPI=4294967295");
        g_clear_error (&completion.error);
        completion = (Completion) {0};
        voice_disable_events (modem, operation_done, &completion);
        await_completion (&completion);
        g_assert_true (completion.success);
        g_assert_false (modem->voice_reporting_enabled);
        g_assert_cmpuint (environment.commands->len, ==, 1);
    }
    for (guint scenario = 0; scenario < 5; scenario++) {
        Completion completion = {0};
        GTask *task = g_task_new (modem, NULL, operation_done, &completion);

        reset_environment ();
        environment.failure_at = 1;
        environment.failure_domain = scenario == 1 ? MM_SERIAL_ERROR : MM_MOBILE_EQUIPMENT_ERROR;
        environment.failure_code = scenario == 2 ? MM_MOBILE_EQUIPMENT_ERROR_NOT_SUPPORTED : MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN;
        if (scenario == 4) {
            environment.failure_at = 0;
            environment.invalid_reference = TRUE;
        }
        g_task_set_task_data (task, GUINT_TO_POINTER (scenario == 3 ? 0 : 30), NULL);
        messaging_storage_probe (task);
        await_completion (&completion);
        g_assert_cmpint (completion.success, ==, scenario == 0);
        g_assert_cmpuint (environment.commands->len, ==, scenario == 0 ? 2 : 1);
        g_clear_error (&completion.error);
    }
    reset_environment ();
    serial_class.parse_unsolicited = parse_unsolicited;
    environment.primary = g_object_new (G_TYPE_OBJECT, NULL);
    {
        const gchar *wires[] = {"\r\n+CMTI: \"SM\",1\r\n", "\r\nRING\r\n", "\r\n+CLIP: \"123\",129\r\n"};
        GObject *port = g_object_new (G_TYPE_OBJECT, NULL);
        GRegex *regex = g_regex_new (PECM30_RELAY_PATTERN, G_REGEX_RAW, 0, NULL);

        for (guint position = 0; position < G_N_ELEMENTS (wires); position++) {
            GMatchInfo *match = NULL;

            g_assert_true (g_regex_match (regex, wires[position], 0, &match));
            relay_unsolicited (port, match, modem);
            g_assert_cmpstr (environment.relayed, ==, wires[position]);
            g_match_info_free (match);
        }
        g_assert_false (g_regex_match (regex, "\r\n+EIF: 100,ifdown,0\r\n", 0, NULL));
        g_assert_false (g_regex_match (regex, "\r\nOK\r\n", 0, NULL));
        g_assert_cmpuint (environment.commands->len, ==, 0);
        g_regex_unref (regex);
        g_object_unref (port);
    }
    g_object_unref (environment.primary);
    g_object_unref (modem);
    reset_environment ();
    g_ptr_array_unref (environment.commands);
    g_clear_object (&environment.sms_port);
    g_print ("Actual SMS/voice/URC implementation: 23 offline lifecycle scenarios and protocol bounds passed\n");
    return 0;
}
