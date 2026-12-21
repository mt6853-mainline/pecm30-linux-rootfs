#include <glib.h>
#include "pecm30-registration.h"
#include "pecm30-radio-protocol.h"

int main(void)
{
    guint state, access;
    gulong tracking_area, cell;
    guint mode;
    gint rsrp;

    g_assert_true (pecm30_parse_registration ("+CEREG: 3,1,\"580032\",\"221019002\",11,0,0",
                                              &state, &access, &tracking_area, &cell));
    g_assert_cmpuint (state, ==, 1);
    g_assert_cmpuint (access, ==, 11);
    g_assert_cmpuint (tracking_area, ==, 0x580032);
    g_assert_cmpuint (cell, ==, 0x221019002UL);
    g_assert_true (pecm30_parse_registration ("\r\n+CEREG: 2,5,\"123456\",\"fffffffff\",13\r\n",
                                              &state, &access, &tracking_area, &cell));
    g_assert_cmpuint (state, ==, 5);
    g_assert_cmpuint (access, ==, 13);
    g_assert_cmpuint (cell, ==, 0xfffffffffUL);
    g_assert_true (pecm30_parse_registration ("+CEREG: 2,0", &state, &access, &tracking_area, &cell));
    g_assert_cmpuint (state, ==, 0);
    g_assert_cmpuint (access, ==, G_MAXUINT);
    g_assert_cmpuint (tracking_area, ==, 0);
    g_assert_true (pecm30_parse_registration ("+CEREG: 3,3,\"\",\"\",0,0,0",
                                              &state, &access, &tracking_area, &cell));
    g_assert_cmpuint (state, ==, 3);
    g_assert_true (pecm30_parse_registration ("+CEREG: 1,\"580032\",\"221019002\",11,0,0",
                                              &state, &access, &tracking_area, &cell));
    g_assert_cmpuint (state, ==, 1);
    g_assert_cmpuint (access, ==, 11);
    g_assert_false (pecm30_parse_registration ("+CEREG: 3,1,\"xyz\",\"123\",11",
                                               &state, &access, &tracking_area, &cell));
    g_assert_false (pecm30_parse_registration ("+CEREG: 3,99", &state, &access, &tracking_area, &cell));
    g_assert_false (pecm30_parse_registration ("+C5GREG: 0", &state, &access, &tracking_area, &cell));
    g_assert_false (pecm30_parse_registration ("OK", &state, &access, &tracking_area, &cell));
    g_assert_true (pecm30_radio_mode ("+ERAT: 11,0,3,0,0", &mode));
    g_assert_cmpuint (mode, ==, 3);
    g_assert_true (pecm30_radio_mode ("+ERAT: 3,0,22,0,0", &mode));
    g_assert_cmpuint (mode, ==, 22);
    g_assert_true (pecm30_radio_mode ("\r\n+ERAT: 11, 0, 22, 0\r\n", &mode));
    g_assert_false (pecm30_radio_mode ("+ERAT: 11,0,3,1,0", &mode));
    g_assert_false (pecm30_radio_mode ("+ERAT: 11,0,99,0,0", &mode));
    g_assert_false (pecm30_radio_mode ("+ERAT: 11,0,3,0,0,0", &mode));
    g_assert_false (pecm30_radio_mode ("+ERAT: 11,0,3", &mode));
    g_assert_false (pecm30_radio_mode ("+ERAT: 11,0,3,0\r\n+ERAT: 11,0,22,0", &mode));
    g_assert_false (pecm30_radio_mode (NULL, &mode));
    g_assert_true (pecm30_radio_nr_option ("+E5GOPT: 7"));
    g_assert_false (pecm30_radio_nr_option ("+E5GOPT: 1"));
    g_assert_false (pecm30_radio_nr_option ("+E5GOPT: 7,0"));
    g_assert_true (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255,74,90,107", TRUE, &rsrp));
    g_assert_cmpint (rsrp, ==, -67);
    g_assert_true (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,20,80", TRUE, &rsrp));
    g_assert_cmpint (rsrp, ==, -61);
    g_assert_true (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,20,50,255,255,255", TRUE, &rsrp));
    g_assert_cmpint (rsrp, ==, -91);
    g_assert_true (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,20,50,74,90,107", TRUE, &rsrp));
    g_assert_cmpint (rsrp, ==, -67);
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255", TRUE, &rsrp));
    g_assert_true (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,20,50,74,90,107", FALSE, &rsrp));
    g_assert_cmpint (rsrp, ==, -91);
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255,74,90,107", FALSE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255,255,255,255", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255,0", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,255,0,0", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,-1", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,65536", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,18446744073709551616", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,80junk", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,", TRUE, &rsrp));
    g_assert_false (pecm30_radio_rsrp ("+CESQ: 99,99,255,255,255,80\r\nOK", TRUE, &rsrp));
    return 0;
}
