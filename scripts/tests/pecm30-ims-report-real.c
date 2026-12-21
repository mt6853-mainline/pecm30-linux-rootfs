#include <glib.h>
#define _LIBMM_INSIDE_MM
#include <libmm-glib.h>
#include "mm-sms-part-3gpp.h"
#include "mm-log-test.h"

int
main (void)
{
    const gchar *frames[] = { "00062A098136395339F6219011707193802190117071938030",
                              "07914356060013F1062A098136395339F6219011707193802190117071938030" };

    for (guint index = 0; index < G_N_ELEMENTS (frames); index++) {
        g_autoptr(GError) error = NULL;
        MMSmsPart *part = mm_sms_part_3gpp_new_from_pdu (SMS_PART_INVALID_INDEX, frames[index], NULL, &error);

        g_assert_no_error (error);
        g_assert_nonnull (part);
        g_assert_cmpuint (mm_sms_part_get_pdu_type (part), ==, MM_SMS_PDU_TYPE_STATUS_REPORT);
        g_assert_cmpuint (mm_sms_part_get_message_reference (part), ==, 42);
        g_assert_cmpuint (mm_sms_part_get_delivery_state (part), ==, 0x30);
        g_assert_nonnull (mm_sms_part_get_timestamp (part));
        g_assert_nonnull (mm_sms_part_get_discharge_timestamp (part));
        mm_sms_part_free (part);
    }
    g_print ("MM parser: two status reports, reference 42, status 0x30 and both timestamps verified\n");
    return 0;
}
