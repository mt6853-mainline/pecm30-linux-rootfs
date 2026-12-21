#include <gio/gio.h>
#include <libmm-glib.h>
#include <errno.h>
#include "pecm30-telephony-protocol.h"

typedef GObject MMBaseModem;
typedef GObject MMIfaceModemMessaging;
typedef GObject MMPort;
typedef GObject MMPortSerialAt;
typedef struct { MMSmsPduType type; } MMSmsPart;
typedef void (*MMPortSerialAtUnsolicitedMsgFn) (MMPortSerialAt *, GMatchInfo *, MMBaseModem *);

#define MM_BASE_MODEM(object) ((MMBaseModem *) (object))
#define MM_IFACE_MODEM_MESSAGING(object) ((MMIfaceModemMessaging *) (object))
#define MM_PORT_SERIAL_AT(object) ((MMPortSerialAt *) (object))
#define MM_IFACE_PORT_AT(object) ((GObject *) (object))
#define MM_IS_PORT_SERIAL_AT(object) G_IS_OBJECT (object)
#define SMS_PART_INVALID_INDEX G_MAXUINT
#define mm_obj_warn(...) ((void) 0)
#define mm_obj_dbg(...) ((void) 0)

typedef struct {
    MMBaseModem *modem;
    GAsyncReadyCallback callback;
    gpointer user_data;
    gchar *command;
} PendingCommand;

typedef struct {
    gchar *response;
    GError *error;
} CommandResult;

#ifdef PECM30_TEST_SHARED_DLCI5
static gboolean submit_allowed;
static guint assigned_reference;
#endif

#ifdef PECM30_TEST_IMS_DLCI58
#define PECM30_TEST_SMS_PORTS 6
#else
#define PECM30_TEST_SMS_PORTS 5
#endif

static struct {
    GObject *ports[PECM30_TEST_SMS_PORTS];
    GRegex *regex[PECM30_TEST_SMS_PORTS];
    MMPortSerialAtUnsolicitedMsgFn handlers[PECM30_TEST_SMS_PORTS];
    GPtrArray *commands;
    GQueue pending;
    gboolean parse_failure;
    gboolean wrong_type;
    gboolean archive_failure;
    gboolean take_failure;
    gboolean enable_result;
    gboolean missing_mt;
    const gchar *service_response;
    const gchar *failed_command;
    const gchar *empty_terminal;
    void (*on_take) (MMBaseModem *modem);
    guint completions;
    guint finishes;
    guint archives;
    guint accepted;
} environment;

static const gchar *received_pdu = "07912143658709F1040B918100551512F20000111010214365000AE8329BFD4697D9EC37";
#ifdef PECM30_TEST_IMS_SMS
static const gchar *report_pdu = "00062A098136395339F6219011707193802190117071938030";
static const gchar *generic_report_pattern = "\\r\\n\\+CDS:\\s*(\\d+)\\r\\n(.*)\\r\\n";
static gboolean generic_slot[PECM30_TEST_SMS_PORTS];

static G_GNUC_UNUSED GRegex *
mm_3gpp_cds_regex_get (void)
{
    return g_regex_new (generic_report_pattern, G_REGEX_RAW | G_REGEX_OPTIMIZE, 0, NULL);
}
#endif
static gint64 receive_clock_offset;

static gint64
receive_clock (void)
{
    return g_get_monotonic_time () + receive_clock_offset;
}

static MMPort *
mm_base_modem_peek_port (MMBaseModem *modem, const gchar *name)
{
    if (g_str_equal (name, "gsmtty1"))
        return environment.ports[0];
    if (g_str_equal (name, "gsmtty45"))
        return environment.ports[1];
    if (g_str_equal (name, "gsmtty44"))
        return environment.ports[2];
    if (g_str_equal (name, "gsmtty2"))
        return environment.ports[3];
    if (g_str_equal (name, "gsmtty5"))
        return environment.ports[4];
#ifdef PECM30_TEST_IMS_DLCI58
    if (g_str_equal (name, "gsmtty58"))
        return environment.ports[5];
#endif
    return NULL;
}

static void
mm_port_serial_at_add_unsolicited_msg_handler (MMPortSerialAt *port, GRegex *regex,
    MMPortSerialAtUnsolicitedMsgFn handler, gpointer user_data, GDestroyNotify destroy)
{
    for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++) {
        if (port != environment.ports[index])
            continue;
#ifdef PECM30_TEST_IMS_SMS
        if (g_str_equal (g_regex_get_pattern (regex), generic_report_pattern)) {
            g_assert_null (environment.regex[index]);
            generic_slot[index] = TRUE;
            return;
        }
#endif
        g_clear_pointer (&environment.regex[index], g_regex_unref);
        environment.regex[index] = g_regex_ref (regex);
        environment.handlers[index] = handler;
        return;
    }
    g_assert_not_reached ();
}

static void
mm_base_modem_at_command_full (MMBaseModem *modem, GObject *port, const gchar *command, guint timeout,
    gboolean cached, gboolean raw, GCancellable *cancellable, GAsyncReadyCallback callback, gpointer user_data)
{
    PendingCommand *pending = g_new0 (PendingCommand, 1);

    g_assert_false (cached);
    g_assert_false (raw);
    g_assert_null (cancellable);
    g_assert_true (port == environment.ports[4]);
#ifdef PECM30_TEST_SHARED_DLCI5
    if (g_str_equal (command, "synthetic-part"))
        g_assert_cmpuint (timeout, ==, 300);
    else
#endif
    g_assert_cmpuint (timeout, ==, 5);
    pending->modem = g_object_ref (modem);
    pending->command = g_strdup (command);
    pending->callback = callback;
    pending->user_data = user_data;
    g_ptr_array_add (environment.commands, g_strdup (command));
    g_queue_push_tail (&environment.pending, pending);
}

static const gchar *
mm_base_modem_at_command_full_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    CommandResult *command = g_task_get_task_data (G_TASK (result));

    environment.finishes++;
    if (command->error) {
        g_propagate_error (error, g_error_copy (command->error));
        return NULL;
    }
    return command->response;
}

static void
dispatch_limit (guint limit)
{
    PendingCommand *pending;

    while (limit && (pending = g_queue_pop_head (&environment.pending))) {
        GTask *task = g_task_new (pending->modem, NULL, NULL, NULL);
        CommandResult result = { 0 };

        limit--;
#ifdef PECM30_TEST_SHARED_DLCI5
        if (g_str_equal (pending->command, "synthetic-part")) {
            if (environment.failed_command)
                result.error = g_error_new_literal (g_str_equal (environment.failed_command, "rejected") ?
                    MM_MESSAGE_ERROR : G_IO_ERROR, 1, "synthetic failure");
            else
                result.response = g_strdup (environment.empty_terminal ? "" : "+CMGS: 42");
        } else
#endif
        if (!g_strcmp0 (pending->command, environment.failed_command))
            result.error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "synthetic timeout");
        else if (!g_strcmp0 (pending->command, environment.empty_terminal))
            result.response = NULL;
        else if (g_str_equal (pending->command, "+CSMS=1"))
            result.response = g_strdup (environment.service_response ? environment.service_response :
                                        environment.missing_mt ? "+CSMS: 0, 1, 1" : "+CSMS: 1, 1, 1");
        else
            result.response = g_strdup ("");
        g_task_set_task_data (task, &result, NULL);
        g_task_return_boolean (task, TRUE);
        pending->callback (G_OBJECT (pending->modem), G_ASYNC_RESULT (task), pending->user_data);
        g_object_unref (task);
        g_free (result.response);
        g_clear_error (&result.error);
        g_object_unref (pending->modem);
        g_free (pending->command);
        g_free (pending);
        while (g_main_context_iteration (NULL, FALSE)) {}
    }
    while (g_main_context_iteration (NULL, FALSE)) {}
}

static void
dispatch_commands (void)
{
    dispatch_limit (G_MAXUINT);
}

static MMSmsPart *
mm_sms_part_3gpp_new_from_pdu (guint index, const gchar *pdu, gpointer object, GError **error)
{
    MMSmsPart *part;

    g_assert_cmpuint (index, ==, SMS_PART_INVALID_INDEX);
    if (environment.parse_failure) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA, "synthetic bad PDU");
        return NULL;
    }
    part = g_new0 (MMSmsPart, 1);
    part->type = environment.wrong_type ? MM_SMS_PDU_TYPE_SUBMIT : MM_SMS_PDU_TYPE_DELIVER;
#ifdef PECM30_TEST_IMS_SMS
    if (!environment.wrong_type && g_str_equal (pdu, report_pdu))
        part->type = MM_SMS_PDU_TYPE_STATUS_REPORT;
#endif
    return part;
}

static MMSmsPduType mm_sms_part_get_pdu_type (MMSmsPart *part) { return part->type; }
static void mm_sms_part_free (MMSmsPart *part) { g_free (part); }

static gboolean
mm_iface_modem_messaging_take_part (MMIfaceModemMessaging *self, MMSmsPart *part,
    MMSmsState state, MMSmsStorage storage)
{
    g_assert_cmpuint (state, ==, MM_SMS_STATE_RECEIVED);
    g_assert_cmpuint (storage, ==, MM_SMS_STORAGE_UNKNOWN);
    g_free (part);
    if (environment.take_failure)
        return FALSE;
    environment.accepted++;
    if (environment.on_take)
        environment.on_take (self);
    return TRUE;
}

static gint fake_mkdir (const gchar *directory, gint mode)
{
    g_assert_cmpstr (directory, ==, "/var/lib/ModemManager/pecm30-received-pdus");
    g_assert_cmpint (mode, ==, 0700);
    return 0;
}

static gboolean
fake_archive (const gchar *filename, const gchar *contents, gssize length,
    GFileSetContentsFlags flags, gint mode, GError **error)
{
    g_assert_true (g_str_has_prefix (filename, "/var/lib/ModemManager/pecm30-received-pdus/"));
    g_assert_cmpint (mode, ==, 0600);
    g_assert_true (!!(flags & G_FILE_SET_CONTENTS_DURABLE));
#ifdef PECM30_TEST_IMS_SMS
    if (!g_str_equal (contents, report_pdu))
#endif
    {
        g_assert_cmpuint (strlen (contents), ==, strlen (received_pdu));
        g_assert_cmpmem (contents, strlen (contents) - 2, received_pdu, strlen (received_pdu) - 2);
    }
    g_assert_true (g_ascii_isxdigit (contents[strlen (contents) - 2]));
    g_assert_true (g_ascii_isxdigit (contents[strlen (contents) - 1]));
    if (environment.archive_failure) {
        g_set_error_literal (error, G_FILE_ERROR, G_FILE_ERROR_NOSPC, "synthetic full archive");
        return FALSE;
    }
    environment.archives++;
    return TRUE;
}

#define g_mkdir_with_parents fake_mkdir
#define g_file_set_contents_full fake_archive
#define g_get_monotonic_time receive_clock
#include "receive-actual.inc"
#undef g_get_monotonic_time

static void
enable_done (GObject *modem, GAsyncResult *result, gpointer unused)
{
    g_autoptr(GError) error = NULL;

    environment.enable_result = pecm30_sms_receive_enable_finish (modem, result, &error);
    environment.completions++;
    if (!environment.enable_result)
        g_assert_nonnull (error);
}

static GObject *
receiver_start (gboolean enable)
{
    GObject *modem = g_object_new (G_TYPE_OBJECT, NULL);

    memset (&environment, 0, sizeof (environment));
#ifdef PECM30_TEST_IMS_SMS
    memset (generic_slot, 0, sizeof (generic_slot));
#endif
    receive_clock_offset = 0;
    environment.commands = g_ptr_array_new_with_free_func (g_free);
    for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++)
        environment.ports[index] = g_object_new (G_TYPE_OBJECT, NULL);
    pecm30_sms_receive_setup (modem);
    if (enable) {
        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_commands ();
        g_assert_true (environment.enable_result);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 0), ==, "+CMGF=0");
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 1), ==, "+CSMS=1");
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 2), ==, "+CNMI=1,2,2,1,1");
    }
    return modem;
}

static void
receiver_stop (GObject *modem)
{
    dispatch_commands ();
    g_assert_cmpuint (environment.finishes, ==, environment.commands->len);
    g_object_unref (modem);
    for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++) {
        g_object_unref (environment.ports[index]);
        g_clear_pointer (&environment.regex[index], g_regex_unref);
    }
    g_ptr_array_unref (environment.commands);
}

static gboolean
receive_wire (GObject *modem, guint port, const gchar *header, const gchar *pdu)
{
    g_autofree gchar *wire = g_strdup_printf ("\r\n+CMT: %s\r\n%s\r\n", header, pdu);
    g_autoptr(GMatchInfo) match = NULL;

    if (!environment.regex[port] || !environment.handlers[port] ||
        !g_regex_match (environment.regex[port], wire, 0, &match))
        return FALSE;
    environment.handlers[port] (environment.ports[port], match, modem);
    return TRUE;
}

static void
test_receive_all_ports (void)
{
    for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_true (receive_wire (modem, index, ",28", received_pdu));
        g_assert_cmpuint (environment.archives, ==, 1);
        g_assert_cmpuint (environment.accepted, ==, 1);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 3), ==, "+CNMA=1,2,\"0000\"");
        receiver_stop (modem);
    }
}

static void
test_receive_header_forms (void)
{
    const gchar *headers[] = { "28", ",28", "\"\",28", "0,28", "1, 28", "\"name\" ,\t28" };
    const gchar *rejected[] = { "0,0,28", "abc,28", "-1,28", "1000,28", "\"bad\r\nname\",28" };

    for (guint index = 0; index < G_N_ELEMENTS (headers); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_true (receive_wire (modem, 4, headers[index], received_pdu));
        g_assert_cmpuint (environment.accepted, ==, 1);
        receiver_stop (modem);
    }
    for (guint index = 0; index < G_N_ELEMENTS (rejected); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_false (receive_wire (modem, 4, rejected[index], received_pdu));
        g_assert_cmpuint (environment.commands->len, ==, 3);
        g_assert_cmpuint (environment.accepted, ==, 0);
        receiver_stop (modem);
    }
}

static void
test_receive_accept_ack (void)
{
    GObject *modem = receiver_start (TRUE);

    g_assert_true (receive_wire (modem, 3, ",28", received_pdu));
    g_assert_cmpuint (environment.archives, ==, 1);
    g_assert_cmpuint (environment.accepted, ==, 1);
    g_assert_cmpstr (g_ptr_array_index (environment.commands, 3), ==, "+CNMA=1,2,\"0000\"");
    receive_wire (modem, 0, "28", received_pdu);
    g_assert_cmpuint (environment.commands->len, ==, 4);
    dispatch_commands ();
    receive_wire (modem, 1, "\"\",28", received_pdu);
    g_assert_cmpuint (environment.commands->len, ==, 4);
    receive_clock_offset += 4 * G_USEC_PER_SEC;
    receive_wire (modem, 0, "28", received_pdu);
    g_assert_cmpuint (environment.commands->len, ==, 5);
    g_assert_cmpuint (environment.accepted, ==, 1);
    g_assert_cmpuint (environment.archives, ==, 1);
    receiver_stop (modem);
}

static void
test_receive_rejections (void)
{
    for (guint scenario = 0; scenario < 8; scenario++) {
        GObject *modem = receiver_start (TRUE);

        environment.parse_failure = scenario == 0;
        environment.archive_failure = scenario == 1;
        environment.take_failure = scenario == 2;
        environment.wrong_type = scenario == 3;
        if (scenario == 4)
            pecm30_sms_receive_disable (modem);
        receive_wire (modem, 2, scenario == 5 ? "27" : "28",
            scenario == 6 ? "0001" : scenario == 7 ? "FF00" : received_pdu);
        g_assert_cmpuint (environment.commands->len, ==, 3);
        g_assert_cmpuint (environment.accepted, ==, 0);
        receiver_stop (modem);
    }
}

static void
test_ack_timeout_no_retry (void)
{
    GObject *modem = receiver_start (TRUE);

    environment.failed_command = "+CNMA=1,2,\"0000\"";
    receive_wire (modem, 2, "28", received_pdu);
    dispatch_commands ();
    g_assert_true (receiver_get (modem)->ack_failed);
    receive_wire (modem, 2, "28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_cmpuint (environment.accepted, ==, 1);
    receiver_stop (modem);
}

static void
test_enable_failure (void)
{
    const gchar *failures[] = { "+CMGF=0", "+CSMS=1", "+CNMI=1,2,2,1,1", NULL };

    for (guint index = 0; index < G_N_ELEMENTS (failures); index++) {
        GObject *modem = receiver_start (FALSE);

        environment.failed_command = failures[index];
        environment.missing_mt = index == 3;
        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_commands ();
        g_assert_false (environment.enable_result);
        g_assert_false (receiver_get (modem)->enabled);
        receive_wire (modem, 2, "28", received_pdu);
        g_assert_cmpuint (environment.accepted, ==, 0);
        receiver_stop (modem);
    }
}

static void
test_receive_envelope (void)
{
    g_autofree gchar *lower = g_ascii_strdown (received_pdu, -1);
    g_autofree gchar *canonical = pecm30_sms_received_pdu (lower, 28);
    gchar maximum[353];

    g_assert_cmpstr (canonical, ==, received_pdu);
    g_assert_null (pecm30_sms_received_pdu (NULL, 1));
    g_assert_null (pecm30_sms_received_pdu ("000", 1));
    g_assert_null (pecm30_sms_received_pdu ("0000ZZ", 2));
    g_assert_null (pecm30_sms_received_pdu ("0000\r\nAT", 3));
    g_assert_null (pecm30_sms_received_pdu (received_pdu, 0));
    memset (maximum, '0', sizeof (maximum) - 1);
    maximum[sizeof (maximum) - 1] = 0;
    g_clear_pointer (&canonical, g_free);
    canonical = pecm30_sms_received_pdu (maximum, 175);
    g_assert_nonnull (canonical);
    g_assert_null (pecm30_sms_received_pdu (maximum, 176));
}

#ifdef PECM30_TEST_IMS_SMS
static gboolean
receive_ims_wire (GObject *modem, guint port, const gchar *header, const gchar *pdu)
{
    g_autofree gchar *wire = g_strdup_printf ("\r\n+EIMSCMT: %s\r\n%s\r\n", header, pdu);
    g_autoptr(GMatchInfo) match = NULL;

    if (!g_regex_match (environment.regex[port], wire, 0, &match))
        return FALSE;
    environment.handlers[port] (environment.ports[port], match, modem);
    return TRUE;
}

static void
report_wire (GObject *modem, guint port, const gchar *header, const gchar *pdu)
{
    g_autofree gchar *wire = g_strdup_printf ("\r\n+%s\r\n%s\r\n", header, pdu);
    g_autoptr(GMatchInfo) match = NULL;

    if (g_regex_match (environment.regex[port], wire, 0, &match))
        environment.handlers[port] (environment.ports[port], match, modem);
}

static void
test_status_report_all_ports (void)
{
    for (guint port = 0; port < G_N_ELEMENTS (environment.ports); port++) {
        GObject *modem = receiver_start (TRUE);
        g_autofree gchar *lower = g_ascii_strdown (report_pdu, -1);

        report_wire (modem, port, port % 2 ? "CDS: 24" : "EIMSCDS: 24", lower);
        g_assert_cmpuint (environment.accepted, ==, 1);
        g_assert_true (generic_slot[port]);
        report_wire (modem, 0, "CDS: 24", report_pdu);
        report_wire (modem, 4, "EIMSCDS: 24", report_pdu);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, 4);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 3), ==, "+ECDSCNMA=1,2,\"0000\"");
        receive_clock_offset += 4 * G_USEC_PER_SEC;
        report_wire (modem, port, "CDS: 24", report_pdu);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, 5);
        g_assert_cmpuint (environment.accepted, ==, 1);
        g_assert_cmpuint (environment.archives, ==, 1);
        receiver_stop (modem);
    }
}

static void
test_report_invalid (void)
{
    for (guint scenario = 0; scenario < 5; scenario++) {
        GObject *modem = receiver_start (TRUE);

        receive_ims_wire (modem, 0, "0,24", report_pdu);
        receive_wire (modem, 4, "24", report_pdu);
        report_wire (modem, 0, "EIMSCDS: 28", received_pdu);
        report_wire (modem, 1, "CDS: 28", received_pdu);
        report_wire (modem, 0, "EIMSCDS: 1", "0002");
        report_wire (modem, 0, "EIMSCDS: 0,24", report_pdu);
        report_wire (modem, 0, "EIMSCDS: 23", report_pdu);
        report_wire (modem, 0, "EIMSCDS: 25", report_pdu);
        report_wire (modem, 0, "EIMSCDS: 24", "FF062A098136395339F6219011707193802190117071938030");
        g_assert_cmpuint (environment.archives, ==, 0);
        environment.wrong_type = scenario == 1;
        environment.archive_failure = scenario == 2;
        environment.take_failure = scenario == 3;
        environment.parse_failure = scenario == 4;
        if (scenario)
            report_wire (modem, 4, "EIMSCDS: 24", report_pdu);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, 3);
        g_assert_cmpuint (environment.accepted, ==, 0);
        receiver_stop (modem);
    }
}

static void
test_ims_all_ports (void)
{
    for (guint index = 0; index < G_N_ELEMENTS (environment.ports); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_true (receive_ims_wire (modem, index, "0,28", received_pdu));
        g_assert_cmpuint (environment.archives, ==, 1);
        g_assert_cmpuint (environment.accepted, ==, 1);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 3), ==, "+CNMA=1,2,\"0000\"");
        receiver_stop (modem);
    }
}

static void
test_ims_header_validation (void)
{
    const gchar *valid[] = { "0,28", "1 ,\t28", "2, 28" };
    const gchar *invalid[] = { "28", ",28", "\"\",28", "0,0,28", "-1,28", "1000,28", "0,1000", "abc,28" };

    for (guint index = 0; index < G_N_ELEMENTS (valid); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_true (receive_ims_wire (modem, 4, valid[index], received_pdu));
        g_assert_cmpuint (environment.accepted, ==, 1);
        receiver_stop (modem);
    }
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        GObject *modem = receiver_start (TRUE);

        g_assert_false (receive_ims_wire (modem, 4, invalid[index], received_pdu));
        g_assert_cmpuint (environment.commands->len, ==, 3);
        receiver_stop (modem);
    }
}

static void
test_ims_rejections (void)
{
    for (guint scenario = 0; scenario < 8; scenario++) {
        GObject *modem = receiver_start (TRUE);

        environment.parse_failure = scenario == 0;
        environment.archive_failure = scenario == 1;
        environment.take_failure = scenario == 2;
        environment.wrong_type = scenario == 3;
        if (scenario == 4)
            pecm30_sms_receive_disable (modem);
        receive_ims_wire (modem, 4, scenario == 5 ? "0,27" : "0,28",
            scenario == 6 ? "0001" : scenario == 7 ? "FF00" : received_pdu);
        g_assert_cmpuint (environment.commands->len, ==, 3);
        g_assert_cmpuint (environment.accepted, ==, 0);
        receiver_stop (modem);
    }
}

#ifdef PECM30_TEST_SHARED_DLCI5
typedef GObject MMIfacePortAt;
typedef struct {
    GHashTable *sent_parts;
    gboolean uncertain;
} MMSmsPecm30;

static gboolean pecm30_ims_submit_allowed (MMBaseModem *modem) { return submit_allowed; }
static void mm_sms_part_set_message_reference (MMSmsPart *part, guint reference) { assigned_reference = reference; }
static void mm_sms_part_set_index (MMSmsPart *part, guint reference) { g_assert_not_reached (); }
#define MM_BASE_SMS_DEFAULT_SEND_TIMEOUT 300
#include "submission-actual.inc"

static void
test_submit_lifecycle (void)
{
    GObject *modem = receiver_start (FALSE);
    GObject *original = environment.ports[4];

    g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
    environment.failed_command = "+CNMI=1,2,2,1,1";
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_limit (2);
    g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
    dispatch_commands ();
    g_assert_false (environment.enable_result);
    g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
    environment.failed_command = NULL;
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    g_assert_true (pecm30_sms_submit_begin (modem, original, modem));
    g_assert_true (pecm30_sms_submit_end (modem, modem, TRUE));
    pecm30_sms_receive_disable (modem);
    g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
    g_assert_true (pecm30_sms_submit_quiet (modem));
    g_assert_cmpuint (environment.commands->len, ==, 6);
    receiver_stop (modem);
}

static void
test_submit_service (void)
{
    GObject *modem = receiver_start (TRUE);
    GObject *original = environment.ports[4];

    pecm30_sms_receive_disable (modem);
    environment.service_response = "+CSMS: 1, 0, 1";
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    receive_ims_wire (modem, 1, "0,28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.accepted, ==, 1);
    g_assert_cmpstr (g_ptr_array_index (environment.commands, 6), ==, "+CNMA=1,2,\"0000\"");
    g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
    pecm30_sms_receive_disable (modem);
    environment.service_response = "+CSMS: 1 ,\t1 , 0";
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    g_assert_true (pecm30_sms_submit_begin (modem, original, modem));
    g_assert_true (pecm30_sms_submit_end (modem, modem, TRUE));
    g_assert_cmpuint (environment.commands->len, ==, 10);
    const gchar *invalid[] = { "+CSMS: 1,1,1,1", "+CSMS: 1,2,1", "+CSMS: 1,1,1\n", "+CSMS: 0,1,0" };
    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        pecm30_sms_receive_disable (modem);
        environment.service_response = invalid[index];
        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_commands ();
        g_assert_false (environment.enable_result);
        g_assert_false (pecm30_sms_submit_begin (modem, original, modem));
        g_assert_cmpuint (environment.commands->len, ==, 12 + 2 * index);
    }
    receiver_stop (modem);
}

static void
test_submit_disable_between_parts (void)
{
    GObject *modem = receiver_start (TRUE);
    GObject *original = environment.ports[4];
    g_autoptr(GHashTable) sent = g_hash_table_new (g_direct_hash, g_direct_equal);
    g_autoptr(GPtrArray) commands = g_ptr_array_new ();
    g_autoptr(GPtrArray) parts = g_ptr_array_new ();
    g_autoptr(GTask) task = g_task_new (modem, NULL, NULL, NULL);
    g_autoptr(GError) error = NULL;
    MMSmsPecm30 sms = { .sent_parts = sent };
    MMSmsPart part[2] = { 0 };
    SmsContext context = { .sms = &sms, .modem = modem, .port = original, .parts = parts, .commands = commands };

    submit_allowed = TRUE;
    assigned_reference = 0;
    for (guint index = 0; index < G_N_ELEMENTS (part); index++) {
        g_ptr_array_add (commands, "synthetic-part");
        g_ptr_array_add (parts, &part[index]);
    }
    g_task_set_task_data (task, &context, NULL);
    sms_next (g_object_ref (task));
    pecm30_sms_receive_disable (modem);
    g_assert_false (pecm30_sms_submit_quiet (modem));
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_false (g_task_propagate_boolean (task, &error));
    g_assert_error (error, MM_CORE_ERROR, MM_CORE_ERROR_IN_PROGRESS);
    g_assert_cmpuint (assigned_reference, ==, 42);
    g_assert_true (g_hash_table_contains (sent, &part[0]));
    g_assert_false (g_hash_table_contains (sent, &part[1]));
    g_assert_true (pecm30_sms_submit_quiet (modem));
    g_assert_false (sms.uncertain);
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    g_assert_cmpuint (environment.commands->len, ==, 7);
    receiver_stop (modem);
}

static void
test_submit_ack_between_parts (void)
{
    for (guint scenario = 0; scenario < 9; scenario++) {
        GObject *modem = receiver_start (TRUE);
        GObject *original = environment.ports[4];
        g_autoptr(GHashTable) sent = g_hash_table_new (g_direct_hash, g_direct_equal);
        g_autoptr(GPtrArray) commands = g_ptr_array_new ();
        g_autoptr(GPtrArray) parts = g_ptr_array_new ();
        g_autoptr(GCancellable) cancel = g_cancellable_new ();
        g_autoptr(GTask) task = g_task_new (modem, cancel, NULL, NULL);
        g_autoptr(GError) error = NULL;
        MMSmsPecm30 sms = { .sent_parts = sent };
        MMSmsPart pair[2] = { 0 };
        SmsContext context = { .sms = &sms, .modem = modem, .port = original, .parts = parts, .commands = commands };

        submit_allowed = TRUE;
        for (guint index = 0; index < G_N_ELEMENTS (pair); index++) {
            g_ptr_array_add (commands, "synthetic-part");
            g_ptr_array_add (parts, &pair[index]);
        }
        g_task_set_task_data (task, &context, NULL);
        sms_next (g_object_ref (task));
        receive_ims_wire (modem, 1, "0,28", received_pdu);
        dispatch_limit (1);
        g_assert_true (g_hash_table_contains (sent, &pair[0]));
        g_assert_false (g_hash_table_contains (sent, &pair[1]));
        g_assert_cmpuint (environment.commands->len, ==, 5);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, 4), ==, "+CNMA=1,2,\"0000\"");
        g_assert_false (g_task_get_completed (task));
        g_assert_false (pecm30_sms_submit_quiet (modem));
        g_assert_false (pecm30_sms_submit_begin (modem, original, &sms));
        if (scenario == 1)
            environment.failed_command = "+CNMA=1,2,\"0000\"";
        if (scenario == 2)
            pecm30_sms_receive_disable (modem);
        if (scenario == 3)
            submit_allowed = FALSE;
        if (scenario == 4)
            environment.ports[4] = g_object_new (G_TYPE_OBJECT, NULL);
        if (scenario == 5)
            receive_clock_offset += 15 * G_USEC_PER_SEC;
        if (scenario == 6)
            pecm30_sms_receive_dispose (modem);
        if (scenario == 7) {
            report_wire (modem, 4, "EIMSCDS: 24", report_pdu);
            dispatch_limit (1);
            g_assert_cmpstr (g_ptr_array_index (environment.commands, 5), ==, "+ECDSCNMA=1,2,\"0000\"");
            g_assert_false (pecm30_sms_submit_quiet (modem));
            g_assert_false (g_task_get_completed (task));
        }
        if (scenario == 8)
            g_cancellable_cancel (cancel);
        dispatch_commands ();
        if (scenario == 4) {
            g_object_unref (environment.ports[4]);
            environment.ports[4] = original;
        }
        gboolean success = scenario == 0 || scenario == 7;
        g_assert_true (g_task_get_completed (task));
        g_assert_cmpint (g_task_propagate_boolean (task, &error), ==, success);
        if (scenario == 5)
            g_assert_error (error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
        if (scenario == 8)
            g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
        g_assert_cmpuint (environment.commands->len, ==, 5 + success + (scenario == 7));
        if (success)
            g_assert_cmpstr (g_ptr_array_index (environment.commands, environment.commands->len - 1), ==, "synthetic-part");
        g_assert_true (g_hash_table_contains (sent, &pair[0]));
        g_assert_cmpint (g_hash_table_contains (sent, &pair[1]), ==, success);
        g_assert_true (pecm30_sms_submit_quiet (modem));
        g_assert_false (sms.uncertain);
        receiver_stop (modem);
    }
}

static void
test_shared_dlci5 (void)
{
    for (guint scenario = 0; scenario < 8; scenario++) {
        GObject *modem = receiver_start (TRUE);
        GObject *original = environment.ports[4];
        g_autoptr(GHashTable) sent = g_hash_table_new (g_direct_hash, g_direct_equal);
        g_autoptr(GPtrArray) commands = g_ptr_array_new ();
        g_autoptr(GPtrArray) parts = g_ptr_array_new ();
        g_autoptr(GTask) task = g_task_new (modem, NULL, NULL, NULL);
        g_autoptr(GError) error = NULL;
        MMSmsPecm30 sms = { .sent_parts = sent };
        MMSmsPart part[2] = { 0 };
        SmsContext context = { .sms = &sms, .modem = modem, .port = original, .parts = parts, .commands = commands };

        submit_allowed = scenario != 5;
        assigned_reference = 0;
        for (guint index = 0; index < (scenario == 6 ? 2 : 1); index++) {
            g_ptr_array_add (commands, "synthetic-part");
            g_ptr_array_add (parts, &part[index]);
        }
        if (scenario == 7)
            receive_ims_wire (modem, 1, "0,28", received_pdu);
        g_task_set_task_data (task, &context, NULL);
        sms_next (g_object_ref (task));
        if (scenario == 5 || scenario == 7) {
            dispatch_commands ();
            g_assert_false (g_task_propagate_boolean (task, &error));
            g_assert_error (error, MM_CORE_ERROR, MM_CORE_ERROR_IN_PROGRESS);
            g_assert_cmpuint (environment.commands->len, ==, scenario == 7 ? 4 : 3);
            g_assert_false (sms.uncertain);
            receiver_stop (modem);
            continue;
        }
        g_assert_false (pecm30_sms_submit_quiet (modem));
        g_assert_false (pecm30_sms_submit_begin (modem, original, &sms));
        g_assert_false (pecm30_sms_submit_end (modem, &sms, TRUE));
        g_assert_false (pecm30_sms_submit_quiet (modem));
        if (scenario != 6) {
            receive_ims_wire (modem, 0, "0,28", received_pdu);
            receive_wire (modem, 2, "28", received_pdu);
            report_wire (modem, 4, "EIMSCDS: 24", report_pdu);
            g_assert_cmpuint (environment.accepted, ==, 2);
            g_assert_cmpuint (g_queue_get_length (&receiver_get (modem)->queued_acks), ==, 2);
        }
        g_assert_cmpuint (environment.commands->len, ==, 4);
        if (scenario == 1)
            environment.failed_command = "rejected";
        if (scenario == 2)
            environment.failed_command = "uncertain";
        if (scenario == 3)
            environment.empty_terminal = "missing-reference";
        if (scenario == 4)
            environment.ports[4] = g_object_new (G_TYPE_OBJECT, NULL);
        dispatch_commands ();
        if (scenario == 4) {
            g_object_unref (environment.ports[4]);
            environment.ports[4] = original;
        }
        g_assert_cmpint (g_task_propagate_boolean (task, &error), ==, (scenario == 0 || scenario == 6));
        g_assert_cmpuint (assigned_reference, ==, (scenario == 0 || scenario == 6) ? 42 : 0);
        g_assert_cmpuint (g_hash_table_size (sent), ==, (scenario == 0 ? 1 : scenario == 6 ? 2 : 0));
        if (scenario == 0 || scenario == 1) {
            g_assert_cmpuint (environment.commands->len, ==, 6);
            g_assert_cmpstr (g_ptr_array_index (environment.commands, 4), ==, "+CNMA=1,2,\"0000\"");
            g_assert_cmpstr (g_ptr_array_index (environment.commands, 5), ==, "+ECDSCNMA=1,2,\"0000\"");
            g_assert_true (pecm30_sms_submit_quiet (modem));
            g_assert_false (sms.uncertain);
        } else if (scenario == 6) {
            g_assert_cmpuint (environment.commands->len, ==, 5);
            g_assert_true (pecm30_sms_submit_quiet (modem));
        } else {
            g_assert_cmpuint (environment.commands->len, ==, 4);
            g_assert_false (pecm30_sms_submit_quiet (modem));
            g_assert_true (sms.uncertain);
            g_assert_false (pecm30_sms_submit_begin (modem, original, &sms));
            g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
        }
        receiver_stop (modem);
    }
}
#endif

static void
test_ims_transport_ack_and_duplicates (void)
{
    GObject *modem = receiver_start (TRUE);

    receive_ims_wire (modem, 0, "0,28", received_pdu);
    receive_ims_wire (modem, 4, "0,28", received_pdu);
    receive_wire (modem, 3, ",28", received_pdu);
    receive_wire (modem, 2, "28", received_pdu);
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_cmpuint (environment.accepted, ==, 1);
    g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_cmpstr (g_ptr_array_index (environment.commands, 3), ==, "+CNMA=1,2,\"0000\"");
    receive_ims_wire (modem, 3, "0,28", received_pdu);
    receive_wire (modem, 2, "28", received_pdu);
    g_assert_cmpuint (environment.commands->len, ==, 4);
    receive_clock_offset += 4 * G_USEC_PER_SEC;
    receive_wire (modem, 3, "28", received_pdu);
    receive_ims_wire (modem, 3, "0,28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 5);
    g_assert_cmpstr (g_ptr_array_index (environment.commands, 4), ==, "+CNMA=1,2,\"0000\"");
    g_assert_cmpuint (environment.archives, ==, 1);
    g_assert_cmpuint (environment.accepted, ==, 1);
    receiver_stop (modem);
}

static void
test_ims_queue_limits (void)
{
    GObject *modem = receiver_start (TRUE);
    g_autofree gchar *pdu = g_strdup (received_pdu);

    for (guint index = 0; index < 33; index++) {
        g_snprintf (pdu + strlen (pdu) - 2, 3, "%02X", index);
        receive_ims_wire (modem, 4, "0,28", pdu);
    }
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_cmpuint (environment.accepted, ==, 32);
    g_assert_cmpuint (g_queue_get_length (&receiver_get (modem)->queued_acks), ==, 31);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 35);
    receive_ims_wire (modem, 4, "0,28", pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 36);
    g_assert_cmpuint (environment.accepted, ==, 33);
    receiver_stop (modem);
}

static void
test_ims_failure_blocks_queue (void)
{
    GObject *modem = receiver_start (TRUE);

    environment.failed_command = "+ECDSCNMA=1,2,\"0000\"";
    report_wire (modem, 4, "EIMSCDS: 24", report_pdu);
    receive_wire (modem, 4, "28", received_pdu);
    dispatch_commands ();
    g_assert_true (receiver_get (modem)->ack_failed);
    g_assert_cmpuint (environment.commands->len, ==, 4);
    receive_ims_wire (modem, 4, "0,28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 4);
    receiver_stop (modem);
}

static void
test_ims_disable_discards_queue (void)
{
    GObject *modem = receiver_start (TRUE);

    report_wire (modem, 4, "CDS: 24", report_pdu);
    receive_ims_wire (modem, 4, "0,28", received_pdu);
    pecm30_sms_receive_disable (modem);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 4);
    g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    receive_ims_wire (modem, 4, "0,28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 8);
    g_assert_cmpstr (g_ptr_array_index (environment.commands, 7), ==, "+CNMA=1,2,\"0000\"");
    g_assert_cmpuint (environment.accepted, ==, 2);
    receiver_stop (modem);
}

static void
test_ims_early_delivery (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        GObject *modem = receiver_start (FALSE);

        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_limit (2);
        receive_ims_wire (modem, PECM30_TEST_SMS_PORTS - 1, "0,28", received_pdu);
        receive_wire (modem, 0, "28", received_pdu);
        receive_ims_wire (modem, 4, "0,28", received_pdu);
        g_test_message ("CNMI pending: commands=%u accepted=%u", environment.commands->len, environment.accepted);
        g_assert_cmpuint (environment.commands->len, ==, 3);
        g_assert_false (receiver_get (modem)->enabled);
        g_assert_cmpuint (environment.accepted, ==, 1);
        if (scenario == 1)
            environment.failed_command = "+CNMI=1,2,2,1,1";
        if (scenario == 2)
            pecm30_sms_receive_disable (modem);
        dispatch_commands ();
        g_assert_cmpuint (environment.completions, ==, 1);
        g_assert_cmpint (environment.enable_result, ==, scenario == 0);
        if (scenario) {
            g_assert_cmpuint (environment.commands->len, ==, 3);
            g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
            environment.failed_command = NULL;
            pecm30_sms_receive_enable (modem, enable_done, NULL);
            dispatch_commands ();
            g_assert_true (environment.enable_result);
            g_assert_cmpuint (environment.commands->len, ==, 6);
            receive_ims_wire (modem, 4, "0,28", received_pdu);
            receive_wire (modem, 0, "28", received_pdu);
            dispatch_commands ();
        }
        guint offset = scenario ? 6 : 3;
        g_assert_cmpuint (environment.commands->len, ==, offset + 1);
        g_assert_cmpstr (g_ptr_array_index (environment.commands, offset), ==, "+CNMA=1,2,\"0000\"");
        g_assert_cmpuint (environment.accepted, ==, 1);
        g_assert_cmpuint (environment.archives, ==, 1);
        receiver_stop (modem);
    }
}

static void
test_ims_enable_cancel (void)
{
    for (guint step = 0; step < 3; step++) {
        GObject *modem = receiver_start (FALSE);

        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_limit (step);
        pecm30_sms_receive_disable (modem);
        dispatch_commands ();
        g_test_message ("disabled at step=%u: commands=%u success=%d", step, environment.commands->len, environment.enable_result);
        g_assert_cmpuint (environment.commands->len, ==, step + 1);
        g_assert_cmpuint (environment.completions, ==, 1);
        g_assert_false (environment.enable_result);
        g_assert_false (receiver_get (modem)->enabled);
        receive_ims_wire (modem, 4, "0,28", received_pdu);
        g_assert_cmpuint (environment.accepted, ==, 0);
        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_commands ();
        g_assert_true (environment.enable_result);
        g_assert_cmpuint (environment.completions, ==, 2);
        receiver_stop (modem);
    }
}

static void
assert_enable_rejected (GObject *modem)
{
    guint completions = environment.completions;
    guint commands = environment.commands->len;

    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_limit (0);
    g_assert_cmpuint (environment.commands->len, ==, commands);
    g_assert_cmpuint (environment.completions, ==, completions + 1);
    g_assert_false (environment.enable_result);
}

static void
test_ims_enable_overlap (void)
{
    GObject *modem = receiver_start (FALSE);

    pecm30_sms_receive_enable (modem, enable_done, NULL);
    assert_enable_rejected (modem);
    dispatch_limit (1);
    pecm30_sms_receive_disable (modem);
    assert_enable_rejected (modem);
    dispatch_commands ();
    g_assert_cmpuint (environment.completions, ==, 3);
    g_assert_cmpuint (environment.commands->len, ==, 2);
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_limit (0);
    g_assert_cmpuint (environment.completions, ==, 5);
    g_assert_true (environment.enable_result);
    g_assert_cmpuint (environment.commands->len, ==, 5);
    receiver_stop (modem);
}

static void
test_ims_port_identity (void)
{
    for (guint scenario = 0; scenario < 12; scenario++) {
        GObject *modem = receiver_start (FALSE);
        GObject *original = environment.ports[4];
        guint step = scenario / 2;

        if (step) {
            pecm30_sms_receive_enable (modem, enable_done, NULL);
            dispatch_limit (step - 1);
        }
        if (step == 3 || step == 5) {
            receive_wire (modem, 1, "28", received_pdu);
            receive_ims_wire (modem, 2, "0,28", received_pdu);
        }
        environment.ports[4] = scenario % 2 ? g_object_new (G_TYPE_OBJECT, NULL) : NULL;
        if (!step)
            pecm30_sms_receive_enable (modem, enable_done, NULL);
        if (step == 4)
            receive_ims_wire (modem, 2, "0,28", received_pdu);
        dispatch_commands ();
        g_test_message ("port changed: scenario=%u commands=%u", scenario, environment.commands->len);
        g_assert_cmpuint (environment.commands->len, ==, step >= 4 ? step - 1 : step);
        g_assert_cmpuint (environment.completions, ==, 1);
        if (step < 4)
            g_assert_false (environment.enable_result);
        if (step == 5)
            g_assert_true (receiver_get (modem)->ack_failed);
        g_assert_false (receiver_get (modem)->enabled);
        g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
        assert_enable_rejected (modem);
        g_clear_object (&environment.ports[4]);
        environment.ports[4] = original;
        if (step == 5)
            assert_enable_rejected (modem);
        receiver_stop (modem);
    }
}

static void
test_ims_ack_terminal (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        GObject *modem = receiver_start (TRUE);
        const gchar *ack = "+CNMA=1,2,\"0000\"";

        if (scenario == 1)
            environment.failed_command = ack;
        if (scenario == 2)
            environment.empty_terminal = ack;
        receive_ims_wire (modem, 1, "0,28", received_pdu);
        receive_wire (modem, 0, "28", received_pdu);
        pecm30_sms_receive_disable (modem);
        assert_enable_rejected (modem);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, 4);
        g_assert_false (receiver_get (modem)->enabled);
        if (scenario)
            assert_enable_rejected (modem);
        else {
            pecm30_sms_receive_enable (modem, enable_done, NULL);
            dispatch_commands ();
            g_assert_true (environment.enable_result);
            receive_ims_wire (modem, 1, "0,28", received_pdu);
            g_assert_cmpuint (environment.commands->len, ==, 7);
        }
        receiver_stop (modem);
    }
}

static void
test_ims_empty_terminal (void)
{
    const gchar *commands[] = { "+CMGF=0", "+CSMS=1", "+CNMI=1,2,2,1,1" };

    for (guint index = 0; index < G_N_ELEMENTS (commands); index++) {
        GObject *modem = receiver_start (FALSE);

        environment.empty_terminal = commands[index];
        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, index + 1);
        g_assert_cmpuint (environment.completions, ==, 1);
        g_assert_false (environment.enable_result);
        g_assert_false (receiver_get (modem)->enabled);
        receiver_stop (modem);
    }
}

static void
test_ims_disable_during_accept (void)
{
    GObject *modem = receiver_start (TRUE);

    environment.on_take = pecm30_sms_receive_disable;
    receive_ims_wire (modem, 1, "0,28", received_pdu);
    g_assert_true (g_queue_is_empty (&receiver_get (modem)->queued_acks));
    environment.on_take = NULL;
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 6);
    receive_ims_wire (modem, 1, "0,28", received_pdu);
    dispatch_commands ();
    g_assert_cmpuint (environment.commands->len, ==, 7);
    g_assert_cmpuint (environment.accepted, ==, 1);
    receiver_stop (modem);
}

static void
hold_enable_result (GObject *modem, GAsyncResult *result, gpointer data)
{
    GAsyncResult **held = data;

    *held = g_object_ref (result);
}

static void
test_ims_late_finish (void)
{
    GObject *modem = receiver_start (FALSE);
    GAsyncResult *held = NULL;
    g_autoptr(GError) error = NULL;

    pecm30_sms_receive_enable (modem, hold_enable_result, &held);
    dispatch_commands ();
    g_assert_nonnull (held);
    pecm30_sms_receive_disable (modem);
    pecm30_sms_receive_enable (modem, enable_done, NULL);
    dispatch_commands ();
    g_assert_true (environment.enable_result);
    g_assert_false (pecm30_sms_receive_enable_finish (modem, held, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_object_unref (held);
    g_assert_true (receiver_get (modem)->enabled);
    receiver_stop (modem);
}

static void
test_ims_dispose (void)
{
    for (guint step = 0; step < 4; step++) {
        GObject *modem = receiver_start (FALSE);

        pecm30_sms_receive_enable (modem, enable_done, NULL);
        dispatch_limit (step);
        receive_wire (modem, 1, "28", received_pdu);
        receive_ims_wire (modem, 4, "0,28", received_pdu);
        pecm30_sms_receive_dispose (modem);
        pecm30_sms_receive_dispose (modem);
        dispatch_commands ();
        g_assert_cmpuint (environment.commands->len, ==, step + 1);
        g_assert_cmpuint (environment.completions, ==, 1);
        g_assert_cmpint (environment.enable_result, ==, step == 3);
        g_assert_false (receiver_get (modem)->enabled);
        for (guint index = 0; index < G_N_ELEMENTS (environment.handlers); index++)
            g_assert_null (environment.handlers[index]);
        assert_enable_rejected (modem);
        receiver_stop (modem);
    }
}

static void
test_ims_stale_urc_port (void)
{
    GObject *modem = receiver_start (TRUE);
    GObject *original = environment.ports[0];
    g_autoptr(GMatchInfo) match = NULL;
    g_autofree gchar *wire = g_strdup_printf ("\r\n+EIMSCMT: 0,28\r\n%s\r\n", received_pdu);

    g_assert_true (g_regex_match (environment.regex[0], wire, 0, &match));
    environment.ports[0] = g_object_new (G_TYPE_OBJECT, NULL);
    environment.handlers[0] (original, match, modem);
    environment.handlers[0] (environment.ports[0], match, modem);
    g_assert_cmpuint (environment.accepted, ==, 0);
    g_clear_object (&environment.ports[0]);
    environment.ports[0] = original;
    receive_wire (modem, 1, "28", received_pdu);
    assert_enable_rejected (modem);
    original = environment.ports[4];
    environment.ports[4] = NULL;
    receive_ims_wire (modem, 1, "0,28", received_pdu);
    environment.ports[4] = original;
    dispatch_commands ();
    g_assert_true (receiver_get (modem)->ack_failed);
    g_assert_cmpuint (g_hash_table_size (receiver_get (modem)->acknowledged), ==, 0);
    assert_enable_rejected (modem);
    receiver_stop (modem);
}
#endif

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/pecm30/receive/all-registered-ports", test_receive_all_ports);
    g_test_add_func ("/pecm30/receive/header-forms", test_receive_header_forms);
    g_test_add_func ("/pecm30/receive/accept-archive-ack-duplicate", test_receive_accept_ack);
    g_test_add_func ("/pecm30/receive/reject-without-ack", test_receive_rejections);
    g_test_add_func ("/pecm30/receive/ack-timeout-no-retry", test_ack_timeout_no_retry);
    g_test_add_func ("/pecm30/receive/enable-failure", test_enable_failure);
    g_test_add_func ("/pecm30/receive/envelope", test_receive_envelope);
#ifdef PECM30_TEST_IMS_SMS
    g_test_add_func ("/pecm30/ims-receive/status-all-ports", test_status_report_all_ports);
    g_test_add_func ("/pecm30/ims-receive/status-invalid", test_report_invalid);
    g_test_add_func ("/pecm30/ims-receive/all-ports", test_ims_all_ports);
    g_test_add_func ("/pecm30/ims-receive/header-validation", test_ims_header_validation);
    g_test_add_func ("/pecm30/ims-receive/reject-without-ack", test_ims_rejections);
    g_test_add_func ("/pecm30/ims-receive/transport-ack-duplicates", test_ims_transport_ack_and_duplicates);
#ifdef PECM30_TEST_SHARED_DLCI5
    g_test_add_func ("/pecm30/ims-receive/shared-dlci5", test_shared_dlci5);
    g_test_add_func ("/pecm30/ims-receive/submit-lifecycle", test_submit_lifecycle);
    g_test_add_func ("/pecm30/ims-receive/submit-service", test_submit_service);
    g_test_add_func ("/pecm30/ims-receive/submit-disable-between-parts", test_submit_disable_between_parts);
    g_test_add_func ("/pecm30/ims-receive/submit-ack-between-parts", test_submit_ack_between_parts);
#endif
    g_test_add_func ("/pecm30/ims-receive/bounded-queue", test_ims_queue_limits);
    g_test_add_func ("/pecm30/ims-receive/failed-ack-blocks-queue", test_ims_failure_blocks_queue);
    g_test_add_func ("/pecm30/ims-receive/disable-discards-queue", test_ims_disable_discards_queue);
    g_test_add_func ("/pecm30/ims-receive/early-delivery", test_ims_early_delivery);
    g_test_add_func ("/pecm30/ims-receive/enable-cancel", test_ims_enable_cancel);
    g_test_add_func ("/pecm30/ims-receive/enable-overlap", test_ims_enable_overlap);
    g_test_add_func ("/pecm30/ims-receive/port-identity", test_ims_port_identity);
    g_test_add_func ("/pecm30/ims-receive/ack-terminal", test_ims_ack_terminal);
    g_test_add_func ("/pecm30/ims-receive/empty-terminal", test_ims_empty_terminal);
    g_test_add_func ("/pecm30/ims-receive/disable-during-accept", test_ims_disable_during_accept);
    g_test_add_func ("/pecm30/ims-receive/late-finish", test_ims_late_finish);
    g_test_add_func ("/pecm30/ims-receive/dispose", test_ims_dispose);
    g_test_add_func ("/pecm30/ims-receive/stale-urc-port", test_ims_stale_urc_port);
#endif
    return g_test_run ();
}
