#include <glib.h>
#define _LIBMM_INSIDE_MM
#include <libmm-glib.h>
#include "mm-port-serial-at.h"
#include "mm-modem-helpers.h"
#include "mm-sms-part-3gpp.h"
#include "mm-log-test.h"
#include "report-actual.inc"

static void
unexpected_generic (MMPortSerialAt *port, GMatchInfo *match, gpointer data)
{
    g_assert_not_reached ();
}

static void
report (MMPortSerialAt *port, GMatchInfo *match, gpointer data)
{
    guint *count = data;
    g_autofree gchar *header = g_match_info_fetch (match, 1);
    g_autofree gchar *length = g_match_info_fetch (match, 2);
    g_autofree gchar *wire = g_match_info_fetch (match, 3);
    g_autofree gchar *pdu = receive_report_pdu (wire, g_ascii_strtoull (length, NULL, 10));
    g_autoptr(GError) error = NULL;
    MMSmsPart *part;

    g_assert_true (g_str_has_prefix (header, *count ? "EIMSCDS:" : "CDS:"));
    g_assert_nonnull (pdu);
    part = mm_sms_part_3gpp_new_from_pdu (SMS_PART_INVALID_INDEX, pdu, NULL, &error);
    g_assert_no_error (error);
    g_assert_nonnull (part);
    g_assert_cmpuint (mm_sms_part_get_pdu_type (part), ==, MM_SMS_PDU_TYPE_STATUS_REPORT);
    g_assert_cmpuint (mm_sms_part_get_message_reference (part), ==, 42);
    mm_sms_part_free (part);
    (*count)++;
}

int
main (void)
{
    const gchar *first = "\r\n+CDS: 24\r\n07914356060013F1062A098136395339F6219011707193802190117071938030";
    const gchar *second = "\r\n\r\n+EIMSCDS: 24\r\n00062a098136395339f6219011707193802190117071938030\r\n\r\nOK\r\n";
    g_autoptr(GRegex) generic = mm_3gpp_cds_regex_get ();
    g_autoptr(GRegex) direct = report_regex ();

    for (guint existing = 0; existing < 2; existing++) {
        g_autoptr(MMPortSerialAt) port = mm_port_serial_at_new ("fixture", MM_PORT_SUBSYS_TTY);
        g_autoptr(GByteArray) buffer = g_byte_array_new ();
        MMPortSerialClass *serial = MM_PORT_SERIAL_GET_CLASS (port);
        guint count = 0;

        if (existing)
            mm_port_serial_at_add_unsolicited_msg_handler (port, generic, unexpected_generic, NULL, NULL);
        mm_port_serial_at_add_unsolicited_msg_handler (port, generic, NULL, NULL, NULL);
        mm_port_serial_at_add_unsolicited_msg_handler (port, direct, report, &count, NULL);
        mm_port_serial_at_add_unsolicited_msg_handler (port, generic, unexpected_generic, NULL, NULL);
        g_byte_array_append (buffer, (const guint8 *) first, strlen (first));
        serial->parse_unsolicited (MM_PORT_SERIAL (port), buffer);
        g_assert_cmpuint (count, ==, 0);
        g_byte_array_append (buffer, (const guint8 *) second, strlen (second));
        serial->parse_unsolicited (MM_PORT_SERIAL (port), buffer);
        g_assert_cmpuint (count, ==, 2);
        g_assert_cmpmem (buffer->data, buffer->len, "\r\nOK\r\n", 6);
    }
    g_print ("MM serial handler precedence, split CDS, adjacent EIMSCDS, exact remaining OK: pass\n");
    return 0;
}
