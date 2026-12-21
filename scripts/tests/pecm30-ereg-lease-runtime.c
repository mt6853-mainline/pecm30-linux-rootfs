#include "pecm30-ereg-lease-fixture.h"

static guint cases;

static Pecm30EregLease *
open_fixture (void)
{
    GError *error = NULL;
    Pecm30EregLease *lease = fixture_lease_open (fixture_binding, 5, &error);

    g_assert_no_error (error);
    g_assert_nonnull (lease);
    return lease;
}

static void
claim_fixture (Pecm30EregLease *lease)
{
    GError *error = NULL;

    g_assert_true (pecm30_ereg_lease_claim (lease, fixture_binding, &error));
    g_assert_no_error (error);
}

static void
reject_open (const gchar *binding, guint target)
{
    GError *error = NULL;

    g_assert_null (fixture_lease_open (binding, target, &error));
    g_assert_nonnull (error);
    g_clear_error (&error);
}

static void
complete_fixture (Pecm30EregLease *lease)
{
    pecm30_ereg_lease_free (lease);
    fixture_end ();
    cases++;
}

static void
test_normal_and_lock (void)
{
    GError *error = NULL;
    Pecm30EregLease *lease;
    struct stat before, after;

    fixture_begin ();
    lease = open_fixture ();
    g_assert_false (pecm30_ereg_lease_existing (lease));
    g_assert_cmpint (fcntl (lease->lock, F_GETFD) & FD_CLOEXEC, !=, 0);
    g_assert_cmpint (fcntl (lease->directory, F_GETFD) & FD_CLOEXEC, !=, 0);
    claim_fixture (lease);
    g_assert_true (pecm30_ereg_lease_existing (lease));
    reject_open (fixture_binding, 5);
    g_assert_cmpint (fstat (lease->lock, &before), ==, 0);
    pecm30_ereg_lease_free (lease);
    lease = open_fixture ();
    g_assert_true (pecm30_ereg_lease_existing (lease));
    claim_fixture (lease);
    g_assert_true (pecm30_ereg_lease_remove (lease, fixture_binding, &error));
    g_assert_no_error (error);
    g_assert_false (pecm30_ereg_lease_existing (lease));
    pecm30_ereg_lease_free (lease);
    lease = open_fixture ();
    g_assert_cmpint (fstat (lease->lock, &after), ==, 0);
    g_assert_cmpuint (before.st_ino, ==, after.st_ino);
    complete_fixture (lease);
}

static void
test_record_rejection (void)
{
    const gchar *invalid[] = {"", "garbage", "PECM30-EREG1\n", "\xff", "PECM30-EREG1\nother\n1\n1\n0\n5\n"};

    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        fixture_begin ();
        Pecm30EregLease *lease = open_fixture ();
        fixture_record (lease, invalid[index], -1);
        pecm30_ereg_lease_free (lease);
        reject_open (fixture_binding, 5);
        complete_fixture (NULL);
    }
    const gchar *changed[] = {"original", "target", "leading-zero", "extra", "NUL", "oversize", "binding"};
    for (guint index = 0; index < G_N_ELEMENTS (changed); index++) {
        fixture_begin ();
        Pecm30EregLease *lease = open_fixture ();
        claim_fixture (lease);
        g_autofree gchar *data = NULL;
        if (!g_strcmp0 (changed[index], "original")) {
            data = g_strdup (lease->record);
            gchar *suffix = g_strrstr (data, "\n0\n5\n");
            g_assert_nonnull (suffix);
            suffix[1] = '3';
        } else if (!g_strcmp0 (changed[index], "leading-zero")) {
            g_auto(GStrv) fields = g_strsplit (lease->record, "\n", -1);
            data = g_strdup_printf ("PECM30-EREG1\n%s\n0%s\n%s\n0\n5\n", fixture_binding, fields[2], fields[3]);
        } else if (!g_strcmp0 (changed[index], "extra"))
            data = g_strconcat (lease->record, "\n", NULL);
        else if (!g_strcmp0 (changed[index], "oversize"))
            data = g_strnfill (EREG_LIMIT + 1, 'x');
        else if (!g_strcmp0 (changed[index], "binding"))
            data = g_strdup_printf ("PECM30-EREG1\n%s:other\n1\n1\n0\n5\n", fixture_binding);
        else {
            data = g_strdup (lease->record);
            if (!g_strcmp0 (changed[index], "target"))
                data[strlen (data) - 2] = '9';
        }
        if (!g_strcmp0 (changed[index], "NUL")) {
            gsize length = strlen (data);
            data[3] = '\0';
            fixture_record (lease, data, length);
        } else
            fixture_record (lease, data, -1);
        pecm30_ereg_lease_free (lease);
        reject_open (fixture_binding, 5);
        complete_fixture (NULL);
    }
}

static void
test_unsafe_assets (void)
{
    const gchar *names[] = {EREG_RECORD, "lock", EREG_PENDING};
    const gchar *types[] = {"symlink", "hardlink", "mode", "fifo", "directory"};

    for (guint name_index = 0; name_index < G_N_ELEMENTS (names); name_index++) {
        for (guint type_index = 0; type_index < G_N_ELEMENTS (types); type_index++) {
            fixture_begin ();
            Pecm30EregLease *lease = open_fixture ();
            g_autofree gchar *name = g_build_filename (fixture_directory, EREG_DIRECTORY, names[name_index], NULL);
            g_autofree gchar *other = g_build_filename (fixture_directory, "other", NULL);
            const gchar *type = types[type_index];
            g_assert_true (g_file_set_contents (other, "untouched", -1, NULL));
            g_assert_cmpint (chmod (other, 0600), ==, 0);
            if (!g_strcmp0 (names[name_index], "lock")) {
                pecm30_ereg_lease_free (lease);
                lease = NULL;
                g_assert_cmpint (unlink (name), ==, 0);
            }
            if (!g_strcmp0 (type, "symlink"))
                g_assert_cmpint (symlink (other, name), ==, 0);
            else if (!g_strcmp0 (type, "hardlink"))
                g_assert_cmpint (link (other, name), ==, 0);
            else if (!g_strcmp0 (type, "mode")) {
                g_assert_true (g_file_set_contents (name, "bad", -1, NULL));
                g_assert_cmpint (chmod (name, 0644), ==, 0);
            } else if (!g_strcmp0 (type, "fifo"))
                g_assert_cmpint (mkfifo (name, 0600), ==, 0);
            else
                g_assert_cmpint (mkdir (name, 0700), ==, 0);
            if (!g_strcmp0 (names[name_index], EREG_PENDING)) {
                GError *error = NULL;
                g_assert_false (pecm30_ereg_lease_claim (lease, fixture_binding, &error));
                g_assert_nonnull (error);
                g_clear_error (&error);
                g_assert_true (g_file_test (name, G_FILE_TEST_EXISTS));
            } else {
                pecm30_ereg_lease_free (lease);
                lease = NULL;
                reject_open (fixture_binding, 5);
            }
            gchar *contents = NULL;
            g_assert_true (g_file_get_contents (other, &contents, NULL, NULL));
            g_assert_cmpstr (contents, ==, "untouched");
            g_free (contents);
            complete_fixture (lease);
        }
    }
    for (guint index = 0; index < 3; index++) {
        fixture_begin ();
        g_autofree gchar *name = g_build_filename (fixture_directory, EREG_DIRECTORY, NULL);
        if (index == 0)
            g_assert_cmpint (symlink (fixture_directory, name), ==, 0);
        else if (index == 1)
            g_assert_cmpint (mkdir (name, 0755), ==, 0);
        else
            g_assert_cmpint (chmod (fixture_directory, 0777), ==, 0);
        reject_open (fixture_binding, 5);
        complete_fixture (NULL);
    }
}

static void
test_tampering_and_identity (void)
{
    for (guint index = 0; index < 4; index++) {
        fixture_begin ();
        Pecm30EregLease *lease = open_fixture ();
        GError *error = NULL;
        claim_fixture (lease);
        if (index == 0)
            fixture_record (lease, "changed", -1);
        else if (index == 1) {
            g_assert_cmpint (unlinkat (lease->directory, "lock", 0), ==, 0);
            int descriptor = openat (lease->directory, "lock", O_CREAT | O_RDWR, 0600);
            g_assert_cmpint (descriptor, >=, 0);
            close (descriptor);
        } else if (index == 2) {
            g_assert_cmpint (renameat (fixture_parent, EREG_DIRECTORY, fixture_parent, "retired"), ==, 0);
            g_assert_cmpint (mkdirat (fixture_parent, EREG_DIRECTORY, 0700), ==, 0);
        }
        const gchar *binding = index == 3 ? "another-boot-or-generation" : fixture_binding;
        g_assert_false (pecm30_ereg_lease_validate (lease, binding, &error));
        g_clear_error (&error);
        g_assert_false (pecm30_ereg_lease_remove (lease, binding, &error));
        g_clear_error (&error);
        complete_fixture (lease);
    }
    fixture_begin ();
    Pecm30EregLease *lease = open_fixture ();
    claim_fixture (lease);
    pecm30_ereg_lease_free (lease);
    reject_open ("another-boot-or-generation", 5);
    reject_open (fixture_binding, 9);
    reject_open (fixture_binding, 3);
    reject_open ("binding\nforged", 5);
    complete_fixture (NULL);
    g_assert_true (target_serial ("x androidboot.serialno=" EREG_SERIAL));
    g_assert_true (target_serial ("oplusboot.serialno=" EREG_SERIAL " androidboot.serialno=" EREG_SERIAL));
    g_assert_false (target_serial ("androidboot.serialno=other"));
    g_assert_false (target_serial ("androidboot.serialno=" EREG_SERIAL " oplusboot.serialno=other"));
    g_assert_false (target_serial ("no-serial"));
}

static void
test_faults_and_abandoned_temporary (void)
{
    const gchar *faults[] = {"write", "write-zero", "sync-file", "rename", "sync-directory", "write-eintr", "write-short"};

    for (guint index = 0; index < G_N_ELEMENTS (faults); index++) {
        fixture_begin ();
        Pecm30EregLease *lease = open_fixture ();
        GError *error = NULL;
        failure_key = faults[index];
        gboolean success = pecm30_ereg_lease_claim (lease, fixture_binding, &error);
        g_assert_cmpint (success, ==, index >= 5);
        g_assert_true (failure_hit);
        if (!success)
            g_assert_nonnull (error);
        g_clear_error (&error);
        pecm30_ereg_lease_free (lease);
        failure_key = NULL;
        lease = open_fixture ();
        claim_fixture (lease);
        g_assert_true (pecm30_ereg_lease_remove (lease, fixture_binding, &error));
        g_assert_no_error (error);
        complete_fixture (lease);
    }
    fixture_begin ();
    Pecm30EregLease *lease = open_fixture ();
    int pending = openat (lease->directory, EREG_PENDING, O_CREAT | O_RDWR, 0600);
    g_assert_cmpint (pending, >=, 0);
    g_assert_cmpint (write (pending, "incomplete", 10), ==, 10);
    close (pending);
    pecm30_ereg_lease_free (lease);
    lease = open_fixture ();
    g_assert_false (pecm30_ereg_lease_existing (lease));
    claim_fixture (lease);
    complete_fixture (lease);
    for (guint index = 0; index < 2; index++) {
        fixture_begin ();
        lease = open_fixture ();
        claim_fixture (lease);
        GError *error = NULL;
        failure_key = index ? "sync-directory" : "unlink";
        g_assert_false (pecm30_ereg_lease_remove (lease, fixture_binding, &error));
        g_assert_nonnull (error);
        g_assert_true (failure_hit);
        g_clear_error (&error);
        failure_key = NULL;
        g_assert_true (pecm30_ereg_lease_remove (lease, fixture_binding, &error));
        g_assert_no_error (error);
        complete_fixture (lease);
    }
}

static void
test_live_dead_owner_and_crash (void)
{
    for (guint phase = 0; phase < 3; phase++) {
        fixture_begin ();
        int channel[2];
        g_assert_cmpint (pipe (channel), ==, 0);
        pid_t child = fork ();
        g_assert_cmpint (child, >=, 0);
        if (!child) {
            close (channel[0]);
            Pecm30EregLease *lease = open_fixture ();
            if (phase > 0)
                claim_fixture (lease);
            if (phase == 2)
                pecm30_ereg_lease_free (lease);
            g_assert_cmpint (write (channel[1], "x", 1), ==, 1);
            close (channel[1]);
            pause ();
            _exit (77);
        }
        close (channel[1]);
        gchar ready;
        g_assert_cmpint (read (channel[0], &ready, 1), ==, 1);
        close (channel[0]);
        reject_open (fixture_binding, 5);
        g_assert_cmpint (kill (child, SIGKILL), ==, 0);
        int status;
        g_assert_cmpint (waitpid (child, &status, 0), ==, child);
        g_assert_true (WIFSIGNALED (status));
        Pecm30EregLease *lease = open_fixture ();
        g_assert_cmpint (pecm30_ereg_lease_existing (lease), ==, phase > 0);
        claim_fixture (lease);
        GError *error = NULL;
        g_assert_true (pecm30_ereg_lease_remove (lease, fixture_binding, &error));
        g_assert_no_error (error);
        complete_fixture (lease);
    }
}

int
main (void)
{
    g_assert_cmpint (geteuid (), ==, 0);
    test_normal_and_lock ();
    test_record_rejection ();
    test_unsafe_assets ();
    test_tampering_and_identity ();
    test_faults_and_abandoned_temporary ();
    test_live_dead_owner_and_crash ();
    g_print ("EREG secure lease: %u actual filesystem/process cases passed; no hardware access\n", cases);
    return 0;
}
