#define main historical_radio_main
#include "pecm30-radio-runtime.c"
#undef main

static void
prepare_lifetime (GObject *network, gint64 now)
{
    environment = (typeof (environment)) {
        .now = now,
        .registration = MM_MODEM_3GPP_REGISTRATION_STATE_SEARCHING,
        .state = MM_MODEM_STATE_ENABLED,
        .power = MM_MODEM_POWER_STATE_ON,
        .network = network,
        .response = "+COPS: 0",
        .expected_command = "+COPS?",
        .expected_timeout = 5,
    };
}

static void
test_process_lifetime_budget (void)
{
    unsigned int total = 0;

    process_recovery = (Pecm30RadioRecovery) {};
    for (unsigned int generation = 0; generation < 5; generation++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30Radio *ports = g_new0 (Pecm30Radio, 1);

        ports->network = network;
        g_object_set_data (modem, PECM30_RADIO_DATA, ports);
        prepare_lifetime (network, ((gint64) generation * 10000 + 1) * G_USEC_PER_SEC);
        pecm30_radio_recovery_check (modem);
        environment.now += 180 * G_USEC_PER_SEC;
        pecm30_radio_recovery_check (modem);
        if (generation < 3)
            reply ();
        g_assert_cmpuint (environment.commands, ==, generation < 3);
        g_assert_cmpuint (environment.registrations, ==, generation < 3);
        total += environment.registrations;
        g_assert_cmpuint (process_recovery.attempts, ==, MIN (generation + 1, 3));
        g_assert_false (ports->recovery_pending);
        g_assert_false (ports->recovery_probe_pending);
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
        g_free (ports);
    }
    g_assert_cmpuint (total, ==, 3);
}

static void
test_recreated_object_does_not_shorten_backoff (void)
{
    g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30Radio first = { .network = network };
    Pecm30Radio second = { .network = network };

    process_recovery = (Pecm30RadioRecovery) {};
    g_object_set_data (modem, PECM30_RADIO_DATA, &first);
    prepare_lifetime (network, G_USEC_PER_SEC);
    pecm30_radio_recovery_check (modem);
    environment.now = 181 * G_USEC_PER_SEC;
    pecm30_radio_recovery_check (modem);
    reply ();
    g_assert_cmpuint (process_recovery.attempts, ==, 1);
    g_assert_cmpint (process_recovery.next_attempt, ==, 541 * G_USEC_PER_SEC);

    g_object_set_data (modem, PECM30_RADIO_DATA, &second);
    prepare_lifetime (network, 182 * G_USEC_PER_SEC);
    pecm30_radio_recovery_check (modem);
    environment.now = 362 * G_USEC_PER_SEC;
    pecm30_radio_recovery_check (modem);
    g_assert_cmpuint (environment.commands, ==, 0);
    environment.now = 540 * G_USEC_PER_SEC;
    pecm30_radio_recovery_check (modem);
    g_assert_cmpuint (environment.commands, ==, 0);
    environment.now = 541 * G_USEC_PER_SEC;
    pecm30_radio_recovery_check (modem);
    reply ();
    g_assert_cmpuint (process_recovery.attempts, ==, 2);
    g_assert_cmpint (process_recovery.next_attempt, ==, 1261 * G_USEC_PER_SEC);
    g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
}

static void
test_existing_intent_and_data_guards_do_not_consume_budget (void)
{
    process_recovery = (Pecm30RadioRecovery) { .attempts = 1, .next_attempt = 541 * G_USEC_PER_SEC };
    for (unsigned int scenario = 0; scenario < 6; scenario++) {
        g_autoptr(GObject) modem = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GObject) network = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30Radio ports = { .network = network };

        prepare_lifetime (network, 1000 * G_USEC_PER_SEC);
        if (scenario == 0)
            environment.response = "+COPS: 2";
        environment.bearer = scenario == 1;
        environment.data_module = scenario == 2;
        environment.network_interface = scenario == 3;
        if (scenario == 4)
            environment.state = MM_MODEM_STATE_DISABLED;
        environment.missing_exceptions = scenario == 5;
        g_object_set_data (modem, PECM30_RADIO_DATA, &ports);
        pecm30_radio_recovery_check (modem);
        environment.now = 1180 * G_USEC_PER_SEC;
        pecm30_radio_recovery_check (modem);
        if (scenario == 0)
            reply ();
        g_assert_cmpuint (environment.registrations, ==, 0);
        g_assert_cmpuint (process_recovery.attempts, ==, 1);
        g_assert_cmpint (process_recovery.next_attempt, ==, 541 * G_USEC_PER_SEC);
        g_object_set_data (modem, PECM30_RADIO_DATA, NULL);
    }
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/radio/recreated-objects-share-process-budget", test_process_lifetime_budget);
    g_test_add_func ("/radio/recreated-object-preserves-backoff", test_recreated_object_does_not_shorten_backoff);
    g_test_add_func ("/radio/intent-and-data-guards-preserve-budget", test_existing_intent_and_data_guards_do_not_consume_budget);
    return g_test_run ();
}
