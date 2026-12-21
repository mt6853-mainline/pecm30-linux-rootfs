#include <assert.h>
#include <string.h>
#include "pecm30-bearer-protocol.h"

#define MM_MOBILE_EQUIPMENT_ERROR (g_quark_from_static_string("synthetic-mm-equipment-error"))

static gboolean mm_serial_parser_v1_parse(gpointer parser, GString *response, gpointer log_object, GError **error)
{
    (void)parser;
    (void)response;
    (void)log_object;
    g_set_error_literal(error, MM_MOBILE_EQUIPMENT_ERROR, 100, "Synthetic unknown vendor error normalization");
    return TRUE;
}

#include "native-parser.inc"

int main(void)
{
    guint channel, timeout, mtu;
    gchar *command = NULL;
    gchar *request[] = {"AT", "45", "8", "QVQrRUlGQ09ORklHPTM=", NULL};
    gchar *ready[] = {"READY", "10.200.1.2", "1500", NULL};
    const gchar *invalid_addresses[] = {"0.0.0.0", "0.1.2.3", "127.1.2.3", "169.254.1.2", "224.0.0.1", "255.255.255.255", "::1", "example.com"};
    guint checks = 0;
    gint code = 0;
    const gchar *wire_errors[] = {"\r\n+CME ERROR: 5636\r\n", "\r\n+CME ERROR: 14\r\n", "\r\nERROR\r\n"};
    const gint expected_errors[] = {5636, 14, 100};

    for (guint index = 0; index < G_N_ELEMENTS(wire_errors); index++) {
        GString *response = g_string_new(wire_errors[index]);
        GError *error = NULL;

        assert(native_response_parser(NULL, response, NULL, &error));
        assert(error && error->code == expected_errors[index]);
        g_clear_error(&error);
        g_string_free(response, TRUE);
        checks++;
    }

    assert(pecm30_raw_cme_code("\r\n+CME ERROR: 5636\r\n", &code) && code == 5636);
    assert(!pecm30_raw_cme_code("\r\nERROR\r\n", &code));
    assert(!pecm30_raw_cme_code("\r\n+CME ERROR: 5636invalid\r\n", &code));
    assert(!pecm30_raw_cme_code("\r\n+CME ERROR: -5636\r\n", &code));
    assert(!pecm30_raw_cme_code("\r\n+CME ERROR: 999999999999999999999999\r\n", &code));

    assert(pecm30_native_at_request(request, &channel, &timeout, &command));
    assert(channel == 45 && timeout == 8 && !strcmp(command, "AT+EIFCONFIG=3"));
    g_free(command);
    for (guint value = 0; value < 1024; value++) {
        g_autofree gchar *text = g_strdup_printf("%u", value);

        request[2] = text;
        command = NULL;
        assert(pecm30_native_at_request(request, &channel, &timeout, &command) == (value >= 1 && value <= 900));
        g_free(command);
        checks++;
    }
    request[2] = "8";
    request[1] = "44";
    assert(!pecm30_native_at_request(request, &channel, &timeout, &command));
    request[1] = "1";
    request[3] = "QVQNCkFUK0NGRU49MA==";
    assert(!pecm30_native_at_request(request, &channel, &timeout, &command));
    request[3] = "QVQrRUlGQ09ORklHPTM=!!!!";
    assert(!pecm30_native_at_request(request, &channel, &timeout, &command));
    assert(pecm30_native_ready(ready, &mtu) && mtu == 1500);
    for (guint index = 0; index < G_N_ELEMENTS(invalid_addresses); index++) {
        ready[1] = (gchar *)invalid_addresses[index];
        assert(!pecm30_native_ready(ready, &mtu));
        checks++;
    }
    ready[1] = "10.200.1.2";
    for (guint value = 0; value < 2048; value++) {
        g_autofree gchar *text = g_strdup_printf("%u", value);

        ready[2] = text;
        assert(pecm30_native_ready(ready, &mtu) == (value >= 68 && value <= 1500));
        checks++;
    }
    g_print("Native MM bearer protocol checks: %u passed\n", checks + 11);
    return 0;
}
