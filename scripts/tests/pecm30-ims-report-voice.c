#include <glib.h>
#define _LIBMM_INSIDE_MM
#include <libmm-glib.h>
#include "mm-port-serial-at.h"
#include "mm-modem-helpers.h"
#include "mm-log-test.h"
#include "pecm30-ims-voice.h"

static void
progress (MMPortSerialAt *port, GMatchInfo *match, gpointer data)
{
    g_autofree gchar *wire = g_match_info_fetch (match, 0);
    pecm30_voice_event (data, 1, wire, g_get_monotonic_time ());
}

static GList *
snapshot (Pecm30VoiceCalls *calls, const gchar *reply)
{
    GList *list = NULL;
    g_autoptr(GError) error = NULL;

    g_assert_true (mm_3gpp_parse_clcc_response (reply, NULL, &list, &error));
    g_assert_no_error (error);
    pecm30_voice_merge (calls, 1, &list);
    return list;
}

int
main (void)
{
    const gchar *batch = "\r\n+EAIC: 1,\"anon,ymous\",129,20,4,\"\",\"\",0\r\n\r\n+ECPI: 1,0,0,1,1,20,\"\",,\"\"\r\n"
                         "\r\n+ECPI: 2,130,0,1,0,20,\"\",,\"\"\r\n\r\n+ECPI: 2,6,0,1,0,20,\"\",,\"\"\r\n"
                         "\r\n+EAIC: 1,,129,20,4\r\n\r\n+CLCC: 2,0,0,0,0\r\n\r\nOK\r\n";
    const gchar *remaining = "\r\n+CLCC: 2,0,0,0,0\r\n\r\nOK\r\n";
    const gchar *end = "\r\n+ECPI: 1,133\r\n\r\n+EAIC: 1,,129,20,4\r\n\r\n+ECPI: 1,0,,,,20\r\n";
    g_autoptr(GRegex) pattern = g_regex_new (VOICE_PATTERN, G_REGEX_RAW | G_REGEX_OPTIMIZE, 0, NULL);

    for (gsize split = 1; split <= strlen (batch); split++) {
        Pecm30VoiceCalls calls = { 0 };
        g_autoptr(MMPortSerialAt) port = mm_port_serial_at_new ("fixture", MM_PORT_SUBSYS_TTY);
        g_autoptr(GByteArray) buffer = g_byte_array_new ();
        MMPortSerialClass *serial = MM_PORT_SERIAL_GET_CLASS (port);
        GList *list;
        MMCallInfo *report;

        mm_port_serial_at_add_unsolicited_msg_handler (port, pattern, progress, &calls, NULL);
        for (gsize offset = 0; offset < strlen (batch); offset += split) {
            g_byte_array_append (buffer, (const guint8 *) batch + offset, MIN (split, strlen (batch) - offset));
            serial->parse_unsolicited (MM_PORT_SERIAL (port), buffer);
        }
        g_assert_cmpmem (buffer->data, buffer->len, remaining, strlen (remaining));
        g_byte_array_append (buffer, (const guint8 *) "", 1);
        list = snapshot (&calls, "");
        g_assert_cmpuint (g_list_length (list), ==, 2);
        g_assert_cmpuint (((MMCallInfo *) list->data)->state, ==, MM_CALL_STATE_WAITING);
        mm_3gpp_call_info_list_free (list);
        list = snapshot (&calls, (const gchar *) buffer->data);
        g_assert_cmpuint (g_list_length (list), ==, 2);
        report = list->next->data;
        g_assert_cmpuint (report->index, ==, 1);
        g_assert_cmpuint (report->state, ==, MM_CALL_STATE_WAITING);
        g_assert_null (report->number);
        mm_3gpp_call_info_list_free (list);
        list = snapshot (&calls, "+CLCC: 2,0,1,0,0");
        g_assert_cmpuint (g_list_length (list), ==, 2);
        g_assert_cmpuint (((MMCallInfo *) list->next->data)->state, ==, MM_CALL_STATE_RINGING_IN);
        mm_3gpp_call_info_list_free (list);
        g_byte_array_set_size (buffer, 0);
        g_byte_array_append (buffer, (const guint8 *) end, strlen (end));
        serial->parse_unsolicited (MM_PORT_SERIAL (port), buffer);
        g_assert_cmpuint (buffer->len, ==, 0);
        g_assert_null (snapshot (&calls, ""));
        pecm30_voice_event (&calls, 1, "\r\n+EAIC: 1,,129,20,5\r\n", g_get_monotonic_time ());
        list = snapshot (&calls, "+CLCC: 1,1,4,0,0");
        g_assert_cmpuint (g_list_length (list), ==, 1);
        mm_3gpp_call_info_list_free (list);
        pecm30_voice_event (&calls, 1, "\r\n+ECPI: 1,0,,,,20\r\n", g_get_monotonic_time ());
        g_assert_null (snapshot (&calls, ""));
    }
    g_print ("MM serial and CLCC: %zu chunk sizes; waiting, intact replies, release and takeover passed\n", strlen (batch));
    return 0;
}
