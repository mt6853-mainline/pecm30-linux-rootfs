#define _GNU_SOURCE
#include <gio/gio.h>
#include <glib/gstdio.h>
#include <sys/wait.h>
#include "pecm30-ims-notify-lease.c"

#ifndef PECM30_OTHER_IMS_DIRECTORY
#define PECM30_OTHER_IMS_DIRECTORY "pecm30-ims-control"
#endif

static gchar *fixture_path;

static int
fixture_open (void)
{
    g_autofree gchar *pattern = g_build_filename (g_getenv ("TMPDIR"), "ims-notify-XXXXXX", NULL);
    gint descriptor;

    g_clear_pointer (&fixture_path, g_free);
    fixture_path = g_strdup (g_mkdtemp (pattern));
    g_assert_nonnull (fixture_path);
    descriptor = open (fixture_path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    g_assert_cmpint (descriptor, >=, 0);
    return descriptor;
}

static void
test_roundtrip_and_namespace_isolation (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    g_autofree gchar *ereg = g_build_filename (fixture_path, "pecm30-ereg", NULL);
    g_autofree gchar *ereg_record = g_build_filename (ereg, "lease", NULL);
    g_autofree gchar *path = g_build_filename (fixture_path, "pecm30-ims-notification", "lease", NULL);
    g_autofree gchar *contents = NULL;
    g_autofree gchar *other = g_build_filename (fixture_path, PECM30_OTHER_IMS_DIRECTORY, NULL);
    g_autofree gchar *other_record = g_build_filename (other, "lease", NULL);
    Pecm30ImsNotifyLease *lease;

    g_assert_cmpint (g_mkdir (ereg, 0700), ==, 0);
    g_assert_true (g_file_set_contents (ereg_record, "native-EREG-must-not-change", -1, &error));
    g_assert_cmpint (g_mkdir (other, 0700), ==, 0);
    g_assert_true (g_file_set_contents (other_record, "other-IMS-must-not-change", -1, &error));
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_false (pecm30_ims_notify_lease_existing (lease));
    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    g_assert_true (g_file_get_contents (path, &contents, NULL, &error));
    g_assert_true (g_str_has_prefix (contents, "PECM30-IMS-NOTIFY1\nfixture-binding\n"));
    g_assert_true (g_str_has_suffix (contents, "\n0\n1\n"));
    g_assert_true (pecm30_ims_notify_lease_validate (lease, "fixture-binding", &error));
    g_assert_true (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    g_assert_false (g_file_test (path, G_FILE_TEST_EXISTS));
    pecm30_ims_notify_lease_free (lease);
    g_clear_pointer (&contents, g_free);
    g_assert_true (g_file_get_contents (ereg_record, &contents, NULL, &error));
    g_assert_cmpstr (contents, ==, "native-EREG-must-not-change");
    g_clear_pointer (&contents, g_free);
    g_assert_true (g_file_get_contents (other_record, &contents, NULL, &error));
    g_assert_cmpstr (contents, ==, "other-IMS-must-not-change");
    g_assert_no_error (error);
    close (parent);
}

static void
test_competing_and_live_prior_owners (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    Pecm30ImsNotifyLease *lease = lease_open_at (parent, "fixture-binding", 1, &error);
    Pecm30ImsNotifyLease *second;
    pid_t child;
    gint status;

    g_assert_nonnull (lease);
    second = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_null (second);
    g_assert_nonnull (error);
    g_clear_error (&error);
    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    pecm30_ims_notify_lease_free (lease);
    child = fork ();
    g_assert_cmpint (child, >=, 0);
    if (child == 0) {
        second = lease_open_at (parent, "fixture-binding", 1, &error);
        _exit (second ? 1 : 0);
    }
    g_assert_cmpint (waitpid (child, &status, 0), ==, child);
    g_assert_true (WIFEXITED (status));
    g_assert_cmpint (WEXITSTATUS (status), ==, 0);
    close (parent);
}

static void
test_crashed_owner_intent_persists (void)
{
    gint parent = fixture_open ();
    pid_t child = fork ();
    gint status;
    g_autoptr(GError) error = NULL;
    Pecm30ImsNotifyLease *lease;

    g_assert_cmpint (child, >=, 0);
    if (child == 0) {
        lease = lease_open_at (parent, "fixture-binding", 1, &error);
        if (!lease || !pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error))
            _exit (2);
        _exit (0);
    }
    g_assert_cmpint (waitpid (child, &status, 0), ==, child);
    g_assert_true (WIFEXITED (status));
    g_assert_cmpint (WEXITSTATUS (status), ==, 0);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_true (pecm30_ims_notify_lease_existing (lease));
    pecm30_ims_notify_lease_free (lease);
    g_assert_no_error (error);
    close (parent);
}

static void
test_foreign_generation_and_tampering (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    Pecm30ImsNotifyLease *lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_autofree gchar *path = g_build_filename (fixture_path, "pecm30-ims-notification", "lease", NULL);

    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    pecm30_ims_notify_lease_free (lease);
    lease = lease_open_at (parent, "different-generation", 1, &error);
    g_assert_null (lease);
    g_assert_nonnull (error);
    g_clear_error (&error);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_true (g_file_set_contents (path, "changed-outside-owner\n", -1, &error));
    g_assert_cmpint (chmod (path, 0600), ==, 0);
    g_assert_false (pecm30_ims_notify_lease_validate (lease, "fixture-binding", &error));
    g_clear_error (&error);
    g_assert_false (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    g_assert_true (g_file_test (path, G_FILE_TEST_EXISTS));
    pecm30_ims_notify_lease_free (lease);
    close (parent);
}

static void
test_symlinks_hardlinks_and_wrong_target (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    g_autofree gchar *path = NULL;
    g_autofree gchar *link_path = NULL;
    Pecm30ImsNotifyLease *lease;

    lease = lease_open_at (parent, "fixture-binding", 5, &error);
    g_assert_null (lease);
    g_clear_error (&error);
    g_assert_cmpint (mkdirat (parent, "alternate", 0700), ==, 0);
    g_assert_cmpint (symlinkat ("alternate", parent, "pecm30-ims-notification"), ==, 0);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_null (lease);
    g_clear_error (&error);
    g_assert_cmpint (unlinkat (parent, "pecm30-ims-notification", 0), ==, 0);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    pecm30_ims_notify_lease_free (lease);
    path = g_build_filename (fixture_path, "pecm30-ims-notification", "lock", NULL);
    link_path = g_build_filename (fixture_path, "duplicate-lock", NULL);
    g_assert_cmpint (link (path, link_path), ==, 0);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_null (lease);
    g_assert_nonnull (error);
    close (parent);
}

static void
test_pending_probe_is_readonly_and_cannot_hide_orphan_or_symlink (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    Pecm30ImsNotifyLease *lease;

    g_assert_false (intent_pending_at (parent, &error));
    g_assert_cmpint (faccessat (parent, "pecm30-ims-notification", F_OK, AT_SYMLINK_NOFOLLOW), ==, -1);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_false (intent_pending_at (parent, &error));
    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    g_assert_true (intent_pending_at (parent, &error));
    g_assert_true (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    g_assert_false (intent_pending_at (parent, &error));
    g_assert_cmpint (symlinkat ("missing", lease->directory, "lease"), ==, 0);
    g_assert_true (intent_pending_at (parent, &error));
    g_assert_no_error (error);
    pecm30_ims_notify_lease_free (lease);
    close (parent);
}

static void
test_v2_metadata_and_command_boundaries_roundtrip (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    g_autofree gchar *transaction = g_uuid_string_random ();
    Pecm30ImsNotifyLease *lease = lease_open_at (parent, "fixture-binding", 1, &error);
    guint original = 0;

#ifdef PECM30_TEST_IMS_CONTROL_LEASE
    original = 2;
#endif
    g_assert_nonnull (lease);
    g_assert_false (pecm30_ims_notify_lease_prepare (lease, 3, transaction, &error));
    g_clear_error (&error);
    g_assert_true (pecm30_ims_notify_lease_prepare (lease, original, transaction, &error));
    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    g_assert_true (g_str_has_prefix (lease->record, "PECM30-IMS-NOTIFY2\n"));
    pecm30_ims_notify_lease_free (lease);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_cmpint (pecm30_ims_notify_lease_original (lease), ==, original);
    g_assert_cmpstr (pecm30_ims_notify_lease_transaction (lease), ==, transaction);
    g_assert_false (pecm30_ims_notify_lease_busy (lease));
    g_assert_true (pecm30_ims_notify_lease_mark_busy (lease, "fixture-binding", TRUE, &error));
    pecm30_ims_notify_lease_free (lease);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_true (pecm30_ims_notify_lease_busy (lease));
    g_assert_false (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    g_clear_error (&error);
    g_assert_true (pecm30_ims_notify_lease_mark_busy (lease, "fixture-binding", FALSE, &error));
    g_assert_true (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    g_assert_no_error (error);
    pecm30_ims_notify_lease_free (lease);
    close (parent);
}

static void
test_v2_actual_crash_preserves_quiet_or_uncertain_boundary (void)
{
    for (guint busy = 0; busy < 2; busy++) {
        gint parent = fixture_open ();
        g_autoptr(GError) error = NULL;
        g_autofree gchar *transaction = g_uuid_string_random ();
        pid_t child = fork ();
        gint status;
        Pecm30ImsNotifyLease *lease;

        g_assert_cmpint (child, >=, 0);
        if (!child) {
            lease = lease_open_at (parent, "fixture-binding", 1, &error);
            if (!lease || !pecm30_ims_notify_lease_prepare (lease, 0, transaction, &error) ||
                !pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error) ||
                (busy && !pecm30_ims_notify_lease_mark_busy (lease, "fixture-binding", TRUE, &error)))
                _exit (21);
            _exit (0);
        }
        g_assert_cmpint (waitpid (child, &status, 0), ==, child);
        g_assert_cmpint (status, ==, 0);
        lease = lease_open_at (parent, "fixture-binding", 1, &error);
        g_assert_nonnull (lease);
        g_assert_no_error (error);
        g_assert_cmpstr (pecm30_ims_notify_lease_transaction (lease), ==, transaction);
        g_assert_cmpint (pecm30_ims_notify_lease_busy (lease), ==, busy);
        g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
        g_assert_cmpint (pecm30_ims_notify_lease_busy (lease), ==, busy);
        pecm30_ims_notify_lease_free (lease);
        close (parent);
    }
}

static void
test_v2_malformed_metadata_and_legacy_are_not_recovery_proof (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    Pecm30ImsNotifyLease *lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_autofree gchar *record = NULL;
    g_autofree gchar *path = g_build_filename (fixture_path, "pecm30-ims-notification", "lease", NULL);
    g_autofree gchar *transaction = g_uuid_string_random ();

    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    g_assert_null (pecm30_ims_notify_lease_transaction (lease));
    g_assert_cmpint (pecm30_ims_notify_lease_original (lease), ==, -1);
    g_assert_true (pecm30_ims_notify_lease_busy (lease));
    g_assert_true (pecm30_ims_notify_lease_remove (lease, "fixture-binding", &error));
    pecm30_ims_notify_lease_free (lease);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_true (pecm30_ims_notify_lease_prepare (lease, 0, transaction, &error));
    g_assert_true (pecm30_ims_notify_lease_claim (lease, "fixture-binding", &error));
    record = g_strdup (lease->record);
    pecm30_ims_notify_lease_free (lease);
    for (guint fault = 0; fault < 4; fault++) {
        g_auto(GStrv) fields = g_strsplit (record, "\n", -1);
        g_autofree gchar *malformed = NULL;
        guint field = fault == 0 ? 4 : fault == 1 ? 6 : fault == 2 ? 7 : 5;

        g_free (fields[field]);
        fields[field] = g_strdup (fault == 0 ? "3" : fault == 1 ? "NOT-A-UUID" : fault == 2 ? "2" : "01");
        malformed = g_strjoinv ("\n", fields);
        g_assert_true (g_file_set_contents (path, malformed, -1, &error));
        g_assert_cmpint (chmod (path, 0600), ==, 0);
        lease = lease_open_at (parent, "fixture-binding", 1, &error);
        g_assert_null (lease);
        g_assert_nonnull (error);
        g_clear_error (&error);
    }
    close (parent);
}

int
main (int argc, char **argv)
{
    g_test_init (&argc, &argv, NULL);
    g_assert_cmpuint (geteuid (), ==, 0);
    g_test_add_func ("/pecm30/ims-lease/roundtrip-and-EREG-isolation", test_roundtrip_and_namespace_isolation);
    g_test_add_func ("/pecm30/ims-lease/competing-live-owners", test_competing_and_live_prior_owners);
    g_test_add_func ("/pecm30/ims-lease/crashed-owner", test_crashed_owner_intent_persists);
    g_test_add_func ("/pecm30/ims-lease/generation-tampering", test_foreign_generation_and_tampering);
    g_test_add_func ("/pecm30/ims-lease/link-target-attacks", test_symlinks_hardlinks_and_wrong_target);
    g_test_add_func ("/pecm30/ims-lease/pending-probe", test_pending_probe_is_readonly_and_cannot_hide_orphan_or_symlink);
    g_test_add_func ("/pecm30/ims-lease/v2-metadata-boundaries", test_v2_metadata_and_command_boundaries_roundtrip);
    g_test_add_func ("/pecm30/ims-lease/v2-real-crash", test_v2_actual_crash_preserves_quiet_or_uncertain_boundary);
    g_test_add_func ("/pecm30/ims-lease/v2-malformed-and-legacy", test_v2_malformed_metadata_and_legacy_are_not_recovery_proof);
    gint result = g_test_run ();

    g_clear_pointer (&fixture_path, g_free);
    return result;
}
