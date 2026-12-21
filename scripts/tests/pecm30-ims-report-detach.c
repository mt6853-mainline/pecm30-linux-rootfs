#include <glib.h>
#define _LIBMM_INSIDE_MM
#include <libmm-glib.h>
#include "mm-port-serial-at.h"
#include "mm-serial-parsers.h"
#include "mm-modem-helpers.h"
#include "mm-log-test.h"

typedef struct {
    MMPortSerialAt *port;
    const gchar *name;
    gboolean primary;
    gboolean secondary;
    GString *observed;
    GString *generic;
} Fixture;

#define MMBaseModem Fixture
#define mm_base_modem_peek_port(modem, device) (g_str_equal ((modem)->name, device) ? MM_PORT ((modem)->port) : NULL)
#define mm_base_modem_peek_port_primary(modem) ((modem)->primary ? (modem)->port : NULL)
#define mm_base_modem_peek_port_secondary(modem) ((modem)->secondary ? (modem)->port : NULL)

static void
ims_received (MMPortSerialAt *port, GMatchInfo *match, gpointer data)
{
    Fixture *fixture = data;
    g_autofree gchar *line = g_match_info_fetch (match, 1);

    g_string_append (fixture->observed, line);
}

#include "detach-actual.inc"

static void
generic_received (MMPortSerialAt *port, GMatchInfo *match, gpointer data)
{
    Fixture *fixture = data;
    g_autofree gchar *line = g_match_info_fetch (match, 1);

    g_string_append (fixture->generic, line);
}

static void
check_port (Fixture *fixture, gboolean dedicated, gboolean enable)
{
    const gchar *batch = "\r\n+CIREGU: 1,5\r\n\r\n+CIEV: 3, 0\r\n\r\n+CGEV: NW DETACH\r\n"
                         "\r\n+CGEV: ME PDN ACT 5\r\n\r\n+CGEV: NW DETACH EXTRA\r\n\r\n+CGEV: ME DETACH\r\n"
                         "\r\n+CGEV: NW PDN DEACT 1\r\n\r\n+CIREGU: 1,4\r\n\r\n+CGATT: 1\r\n\r\nOK\r\n";
    const gchar *remaining = "\r\n+CIEV: 3, 0\r\n\r\n+CGATT: 1\r\n\r\nOK\r\n";
    MMPortSerialClass *serial = MM_PORT_SERIAL_GET_CLASS (fixture->port);

    ims_set_handlers (fixture, enable);
    for (gsize chunk = 1; chunk <= strlen (batch); chunk++) {
        g_autoptr(GByteArray) buffer = g_byte_array_new ();

        g_string_truncate (fixture->observed, 0);
        g_string_truncate (fixture->generic, 0);
        for (gsize offset = 0; offset < strlen (batch); offset += chunk) {
            g_byte_array_append (buffer, (const guint8 *) batch + offset, MIN (chunk, strlen (batch) - offset));
            serial->parse_unsolicited (MM_PORT_SERIAL (fixture->port), buffer);
        }
        g_assert_cmpmem (buffer->data, buffer->len, remaining, strlen (remaining));
        g_assert_cmpstr (fixture->observed->str, ==, !enable ? "" : dedicated ?
            "+CIREGU: 1,5+CGEV: NW DETACH+CIREGU: 1,4" : "+CIREGU: 1,5+CIREGU: 1,4");
        g_assert_cmpstr (fixture->generic->str, ==, dedicated ? "ME PDN ACT 5NW DETACH EXTRAME DETACHNW PDN DEACT 1" :
            "NW DETACHME PDN ACT 5NW DETACH EXTRAME DETACHNW PDN DEACT 1");
    }
    g_print ("%s primary=%d secondary=%d enable=%d dedicated=%d: %zu chunk sizes passed\n",
             fixture->name, fixture->primary, fixture->secondary, enable, dedicated, strlen (batch));
}

int
main (void)
{
    gpointer parser = mm_serial_parser_v1_new ();
    g_autoptr(GError) error = NULL;
    g_autoptr(GString) response = g_string_new ("\r\n+CME ERROR: 5636\r\n");
    g_autoptr(GRegex) generic = mm_3gpp_cgev_regex_get ();
    g_autoptr(GString) observed = g_string_new (NULL);
    g_autoptr(GString) events = g_string_new (NULL);

    g_assert_true (mm_serial_parser_v1_parse (parser, response, NULL, &error));
    mm_serial_parser_v1_destroy (parser);
    g_assert_error (error, MM_MOBILE_EQUIPMENT_ERROR, MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN);
    g_assert_cmpint (error->code, ==, 100);
    g_assert_nonnull (strstr (error->message, "5636"));
    g_print ("CME 5636: terminal mobile equipment error %d, not a release acknowledgement\n", error->code);
    for (guint index = 0; index < G_N_ELEMENTS (ims_ports); index++) {
        g_autoptr(MMPortSerialAt) port = mm_port_serial_at_new (ims_ports[index], MM_PORT_SUBSYS_TTY);
        Fixture fixture = { port, ims_ports[index], index == 0, index == 3, observed, events };

        mm_port_serial_at_add_unsolicited_msg_handler (port, generic, generic_received, &fixture, NULL);
        check_port (&fixture, index == 1, TRUE);
        if (index == 1) {
            fixture.secondary = TRUE;
            check_port (&fixture, FALSE, TRUE);
            fixture.secondary = FALSE;
            fixture.primary = TRUE;
            check_port (&fixture, FALSE, TRUE);
            fixture.primary = FALSE;
            check_port (&fixture, TRUE, TRUE);
            check_port (&fixture, FALSE, FALSE);
        }
    }
    return 0;
}
