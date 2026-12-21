#include <gio/gio.h>
#include <sys/wait.h>
#include <unistd.h>

#define PECM30_TEST_IMS_REAL_LEASE
#define main ims_core_unused_main
#include "pecm30-ims-runtime.c"
#undef main

gchar *
__wrap_pecm30_ims_control_binding_load (GError **error)
{
    return g_strdup (environment.binding);
}

gchar *
__wrap_pecm30_ims_notify_binding_load (GError **error)
{
    return g_strdup (environment.binding);
}

static void
fixture_real_registration (GObject *modem)
{
    Pecm30ImsConfig profile = control_profile ();
    BearerResult activation = { 0 };

    pecm30_ims_control_start (modem, &profile, (GAsyncReadyCallback) control_done, &activation);
    for (guint index = 0; index < G_N_ELEMENTS (prerequisite_responses); index++)
        reply (prerequisite_responses[index]);
    reply ("+CIREG: 2,0,0");
    reply_on (1, prerequisite_responses[0]);
    reply_on (1, "");
    reply ("");
    reply ("");
    reply ("");
    reply ("+CIREG: 2,1,5");
    g_assert_true (activation.success);
    g_assert_no_error (activation.error);
}

static void
fixture_wait_dead (pid_t child)
{
    gint status;

    g_assert_cmpint (child, >, 0);
    g_assert_cmpint (waitpid (child, &status, 0), ==, child);
    g_assert_cmpint (status, ==, 0);
}

static gchar *
fixture_record (const gchar *directory)
{
    g_autofree gchar *path = g_build_filename ("/run", directory, "lease", NULL);
    g_autoptr(GError) error = NULL;
    gchar *record = NULL;

    g_assert_true (g_file_get_contents (path, &record, NULL, &error));
    g_assert_no_error (error);
    return record;
}

static void
test_actual_controller_and_both_filesystem_leases_after_real_process_death (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        pid_t producer = fork ();
        GObject *modem;
        BearerResult recovery = { 0 };
        g_autofree gchar *configuration = NULL;
        g_autofree gchar *notification = NULL;

        g_assert_cmpint (producer, >=, 0);
        if (!producer) {
            modem = start ();
            fixture_real_registration (modem);
            if (scenario == 2)
                receive (modem, 5, "+EIMSPDN: \"notify\",18,1,\"ims\",4");
            _exit (0);
        }
        fixture_wait_dead (producer);
        if (scenario == 1) {
            pid_t intermediary = fork ();

            g_assert_cmpint (intermediary, >=, 0);
            if (!intermediary) {
                g_autoptr(GError) error = NULL;
                Pecm30ImsControlLease *lease = pecm30_ims_control_lease_open ("fixture-modem-generation", 1, &error);

                g_assert_nonnull (lease);
                g_assert_true (pecm30_ims_control_lease_claim (lease, "fixture-modem-generation", &error));
                _exit (0);
            }
            fixture_wait_dead (intermediary);
        }
        configuration = fixture_record ("pecm30-ims-control");
        notification = fixture_record ("pecm30-ims-notification");
        g_assert_true (g_str_has_prefix (configuration, "PECM30-IMS-CONTROL2\n"));
        g_assert_true (g_str_has_prefix (notification, "PECM30-IMS-NOTIFY2\n"));
        modem = start ();
        pecm30_ims_control_recover (modem, (GAsyncReadyCallback) control_done, &recovery);
        if (scenario == 2) {
            g_autofree gchar *after_configuration = fixture_record ("pecm30-ims-control");
            g_autofree gchar *after_notification = fixture_record ("pecm30-ims-notification");

            while (g_main_context_iteration (NULL, FALSE)) {}
            g_assert_true (recovery.done);
            g_assert_nonnull (recovery.error);
            g_clear_error (&recovery.error);
            g_assert_cmpuint (environment.commands, ==, 0);
            g_assert_cmpstr (configuration, ==, after_configuration);
            g_assert_cmpstr (notification, ==, after_notification);
        } else {
            g_assert_cmpuint (environment.commands, ==, 1);
            reply ("+CIREG: 2,1,5");
            receive (modem, 1, "+EIMCFLAG: 0");
            reply ("");
            reply ("+CIREG: 2,0,0");
            g_assert_cmpstr (g_ptr_array_index (environment.wire, environment.wire->len - 1), ==, "+CIREG=2");
            reply ("");
            reply ("+CIREG: 2,0,0");
            reply_on (1, "");
            g_assert_true (recovery.success);
            g_assert_no_error (recovery.error);
            g_assert_false (pecm30_ims_control_intent_pending (NULL));
            g_assert_false (pecm30_ims_notify_intent_pending (NULL));
        }
        stop (modem);
    }
}

int
main (int argc, char **argv)
{
    g_autofree gchar *mounts = NULL;
    g_autofree gchar *namespace = NULL;
    g_autoptr(GError) error = NULL;

    g_test_init (&argc, &argv, NULL);
    g_assert_cmpuint (geteuid (), ==, 0);
    g_assert_nonnull (g_getenv ("PECM30_PRIVATE_RUN_NAMESPACE"));
    g_assert_nonnull (g_getenv ("PECM30_TEST_PARENT_MNT_NAMESPACE"));
    namespace = g_file_read_link ("/proc/self/ns/mnt", &error);
    g_assert_no_error (error);
    g_assert_cmpstr (namespace, !=, g_getenv ("PECM30_TEST_PARENT_MNT_NAMESPACE"));
    g_assert_true (g_file_get_contents ("/proc/self/mountinfo", &mounts, NULL, &error));
    g_assert_no_error (error);
    g_assert_true (g_regex_match_simple (" /run [^\\n]* - tmpfs pecm30-test ", mounts, G_REGEX_RAW, 0));
    g_test_add_func ("/pecm30/ims-recovery/actual-controller-real-filesystem-and-process-death",
        test_actual_controller_and_both_filesystem_leases_after_real_process_death);
    return g_test_run ();
}
