#include <gio/gio.h>
#include <glib/gstdio.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

static gboolean deny_descriptor_link;

static gchar *
fixture_read_link (const gchar *path, GError **error)
{
    if (deny_descriptor_link) {
        g_set_error_literal (error, G_FILE_ERROR, G_FILE_ERROR_PERM, "explicit proc ptrace-read permission fixture");
        return NULL;
    }
    return g_file_read_link (path, error);
}

#define g_file_read_link fixture_read_link
#include "ims-transport-actual.inc"
#undef g_file_read_link

static const gchar *valid_record =
    "{\"serial\": \"PECM30TEST000001\", \"pid\": 123, \"starttime\": \"456\", \"base\": 0, "
    "\"ports\": [\"gsmtty1\", \"gsmtty2\", \"gsmtty3\", \"gsmtty5\", \"gsmtty59\", \"gsmtty45\", \"gsmtty44\", \"gsmtty58\"], "
    "\"physical\": \"/dev/ttyCCCI0\", \"pdp_activated\": false, \"ims_anchor\": \"cold-before-probe-v1\"}";

typedef struct {
    gchar *root;
    gchar *runtime;
    gchar *proc;
    gchar *record;
    gchar *process;
    gchar *stat;
    gchar *descriptors;
} Fixture;

static void
remove_tree (const gchar *path)
{
    g_autoptr(GDir) directory = g_dir_open (path, 0, NULL);
    const gchar *entry;

    while (directory && (entry = g_dir_read_name (directory))) {
        g_autofree gchar *child = g_build_filename (path, entry, NULL);

        if (g_file_test (child, G_FILE_TEST_IS_DIR) && !g_file_test (child, G_FILE_TEST_IS_SYMLINK))
            remove_tree (child);
        else
            g_assert_cmpint (g_unlink (child), ==, 0);
    }
    g_assert_cmpint (g_rmdir (path), ==, 0);
}

static Fixture
fixture_new (void)
{
    Fixture fixture = { 0 };
    g_autoptr(GString) stat = g_string_new ("123 (MUX process) S");

    fixture.root = g_dir_make_tmp ("ims-transport-XXXXXX", NULL);
    g_assert_nonnull (fixture.root);
    fixture.runtime = g_build_filename (fixture.root, "runtime", NULL);
    fixture.proc = g_build_filename (fixture.root, "proc", NULL);
    fixture.record = g_build_filename (fixture.runtime, "ready.json", NULL);
    fixture.process = g_build_filename (fixture.proc, "123", NULL);
    fixture.stat = g_build_filename (fixture.process, "stat", NULL);
    fixture.descriptors = g_build_filename (fixture.process, "fd", NULL);
    g_assert_cmpint (g_mkdir_with_parents (fixture.runtime, 0700), ==, 0);
    g_assert_cmpint (g_mkdir_with_parents (fixture.descriptors, 0700), ==, 0);
    for (guint index = 0; index < 18; index++)
        g_string_append (stat, " 0");
    g_string_append (stat, " 456 0\n");
    g_assert_true (g_file_set_contents (fixture.stat, stat->str, -1, NULL));
    g_assert_true (g_file_set_contents (fixture.record, valid_record, -1, NULL));
    g_assert_cmpint (g_chmod (fixture.record, 0600), ==, 0);
    for (guint index = 0; index < G_N_ELEMENTS (anchor_ports); index++) {
        g_autofree gchar *name = g_strdup_printf ("%u", index);
        g_autofree gchar *path = g_build_filename (fixture.descriptors, name, NULL);

        g_assert_cmpint (symlink (anchor_ports[index], path), ==, 0);
    }
    return fixture;
}

static void
fixture_end (Fixture *fixture)
{
    remove_tree (fixture->root);
    g_free (fixture->root);
    g_free (fixture->runtime);
    g_free (fixture->proc);
    g_free (fixture->record);
    g_free (fixture->process);
    g_free (fixture->stat);
    g_free (fixture->descriptors);
}

static void
expect_refusal (Fixture *fixture)
{
    g_autoptr(GError) error = NULL;

    g_assert_false (transport_check_at (fixture->runtime, fixture->proc, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_NOT_INITIALIZED);
}

static void
test_exact_anchor_and_original_lifetime (void)
{
    Fixture fixture = fixture_new ();
    g_autoptr(GError) error = NULL;

    g_assert_true (transport_check_at (fixture.runtime, fixture.proc, &error));
    g_assert_no_error (error);
    fixture_end (&fixture);
}

static void
test_missing_duplicate_or_wrong_original_descriptor (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        Fixture fixture = fixture_new ();
        g_autofree gchar *path = g_build_filename (fixture.descriptors, scenario ? "9" : "8", NULL);

        if (!scenario)
            g_assert_cmpint (g_unlink (path), ==, 0);
        else
            g_assert_cmpint (symlink (scenario == 1 ? "/dev/gsmtty58" : "/dev/gsmtty5", path), ==, 0);
        expect_refusal (&fixture);
        fixture_end (&fixture);
    }
}

static void
test_stale_or_exited_mux_identity (void)
{
    const gchar *invalid[] = { "123 (old MUX) S 0 0", "123 (MUX) Z 0 0", "124 (MUX) S 0 0", "123 no brackets" };

    for (guint index = 0; index < G_N_ELEMENTS (invalid); index++) {
        Fixture fixture = fixture_new ();

        g_assert_true (g_file_set_contents (fixture.stat, invalid[index], -1, NULL));
        expect_refusal (&fixture);
        fixture_end (&fixture);
    }
}

static void
test_proc_permission_error_is_not_reported_as_missing_anchors (void)
{
    Fixture fixture = fixture_new ();
    g_autoptr(GError) error = NULL;

    deny_descriptor_link = TRUE;
    g_assert_false (transport_check_at (fixture.runtime, fixture.proc, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PERMISSION_DENIED);
    g_assert_nonnull (strstr (error->message, "Cannot inspect IMS MUX anchor descriptor"));
    deny_descriptor_link = FALSE;
    g_clear_error (&error);
    g_assert_true (transport_check_at (fixture.runtime, fixture.proc, &error));
    g_assert_no_error (error);
    fixture_end (&fixture);
}

static void
test_record_and_directory_integrity (void)
{
    for (guint scenario = 0; scenario < 7; scenario++) {
        Fixture fixture = fixture_new ();
        g_autofree gchar *extra = g_build_filename (fixture.runtime, "other", NULL);

        if (scenario == 0)
            g_assert_cmpint (g_chmod (fixture.record, 0644), ==, 0);
        else if (scenario == 1)
            g_assert_cmpint (g_chmod (fixture.runtime, 0755), ==, 0);
        else if (scenario == 2)
            g_assert_cmpint (link (fixture.record, extra), ==, 0);
        else if (scenario == 3) {
            g_assert_cmpint (g_rename (fixture.record, extra), ==, 0);
            g_assert_cmpint (symlink (extra, fixture.record), ==, 0);
        } else if (scenario == 4) {
            g_assert_cmpint (g_unlink (fixture.record), ==, 0);
            g_assert_cmpint (mkfifo (fixture.record, 0600), ==, 0);
        } else if (scenario == 5)
            g_assert_true (g_file_set_contents (fixture.record, "{\"ports\":[\"gsmtty58\"]}", -1, NULL));
        else {
            g_autofree gchar *oversize = g_strnfill (4096, 'x');

            g_assert_true (g_file_set_contents (fixture.record, oversize, -1, NULL));
        }
        expect_refusal (&fixture);
        fixture_end (&fixture);
    }
}

int
main (int argc, char **argv)
{
    g_autofree gchar *generated_record = NULL;

    g_test_init (&argc, &argv, NULL);
    if (g_getenv ("PECM30_IMS_TEST_GENERATED_RECORD")) {
        g_assert_true (g_file_get_contents (g_getenv ("PECM30_IMS_TEST_GENERATED_RECORD"), &generated_record, NULL, NULL));
        valid_record = generated_record;
    }
    g_test_add_func ("/pecm30/ims-transport/exact-anchor", test_exact_anchor_and_original_lifetime);
    g_test_add_func ("/pecm30/ims-transport/original-fd-set", test_missing_duplicate_or_wrong_original_descriptor);
    g_test_add_func ("/pecm30/ims-transport/process-identity", test_stale_or_exited_mux_identity);
    g_test_add_func ("/pecm30/ims-transport/record-integrity", test_record_and_directory_integrity);
    g_test_add_func ("/pecm30/ims-transport/proc-permission", test_proc_permission_error_is_not_reported_as_missing_anchors);
    return g_test_run ();
}
