#include <gio/gio.h>
#include <glib/gstdio.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "pecm30-speech-parameter-pool.h"

static gchar *
private_pool (void)
{
    g_autoptr(GError) error = NULL;
    gchar *directory = g_dir_make_tmp ("pool-fixture-XXXXXX", &error);
    const gchar *names[] = {"catalog.ini", "normal-volume0.bin", "handsfree-volume0.bin"};

    g_assert_no_error (error);
    for (guint index = 0; index < G_N_ELEMENTS (names); index++) {
        g_autofree gchar *source = g_build_filename (g_getenv ("PECM30_SPEECH_POOL"), names[index], NULL);
        g_autofree gchar *target = g_build_filename (directory, names[index], NULL);
        g_autofree gchar *bytes = NULL;
        gsize length;

        g_assert_true (g_file_get_contents (source, &bytes, &length, &error));
        g_assert_true (g_file_set_contents (target, bytes, (gssize) length, &error));
        g_assert_cmpint (g_chmod (target, 0600), ==, 0);
    }
    return directory;
}

static void
remove_pool (gchar *directory)
{
    GDir *listing = g_dir_open (directory, 0, NULL);
    const gchar *name;

    while ((name = g_dir_read_name (listing))) {
        g_autofree gchar *path = g_build_filename (directory, name, NULL);

        g_assert_cmpint (g_unlink (path), ==, 0);
    }
    g_dir_close (listing);
    g_assert_cmpint (g_rmdir (directory), ==, 0);
    g_free (directory);
}

static Pecm30SpeechParameterPool *
open_pool (const gchar *directory, const gchar *sha256, GError **error)
{
    int descriptor = open (directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    Pecm30SpeechParameterPool *pool;

    g_assert_cmpint (descriptor, >=, 0);
    pool = pecm30_speech_parameter_pool_new_from_fd (descriptor, sha256, error);
    close (descriptor);
    return pool;
}

static void
test_all_28_actual_profiles_have_pinned_hash_and_identity_without_md_claims (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechParameterPool) pool = open_pool (g_getenv ("PECM30_SPEECH_POOL"), g_getenv ("PECM30_SPEECH_CATALOG_SHA"), &error);
    const guint outputs[] = {1, 2, 4, 8};
    g_autoptr(GVariant) status = NULL;
    guint loaded;
    gboolean calibrated = TRUE;

    g_assert_nonnull (pool);
    g_assert_no_error (error);
    for (guint profile = 0; profile < G_N_ELEMENTS (outputs); profile++) {
        for (guint volume = 0; volume < 7; volume++) {
            g_autoptr(GBytes) bytes = NULL;
            Pecm30SpeechParameterIdentity identity;
            g_autofree gchar *sha256 = NULL;
            gsize length;
            gconstpointer data;

            g_assert_true (pecm30_speech_parameter_pool_select (pool, outputs[profile], volume, &bytes, &identity, &error));
            g_assert_cmpuint (identity.output_device, ==, outputs[profile]);
            g_assert_cmpuint (identity.volume, ==, volume);
            data = g_bytes_get_data (bytes, &length);
            g_assert_cmpuint (length, ==, 49152);
            sha256 = g_compute_checksum_for_data (G_CHECKSUM_SHA256, data, length);
            g_assert_cmpstr (sha256, ==, identity.sha256);
        }
    }
    status = pecm30_speech_parameter_pool_snapshot (pool);
    g_assert_true (g_variant_lookup (status, "loaded-profiles", "u", &loaded));
    g_assert_cmpuint (loaded, ==, 28);
    g_assert_true (g_variant_lookup (status, "runtime-calibrated", "b", &calibrated));
    g_assert_false (calibrated);
}

static void
test_external_catalog_pin_is_not_taken_from_the_untrusted_file (void)
{
    gchar *directory = private_pool ();
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechParameterPool) pool = open_pool (directory,
        "0000000000000000000000000000000000000000000000000000000000000000", &error);

    g_assert_null (pool);
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
    remove_pool (directory);
}

static void
test_tampered_blob_symlink_hardlink_and_writable_storage_are_refused (void)
{
    for (guint fault = 0; fault < 5; fault++) {
        gchar *directory = private_pool ();
        g_autofree gchar *normal = g_build_filename (directory, "normal-volume0.bin", NULL);
        g_autofree gchar *handsfree = g_build_filename (directory, "handsfree-volume0.bin", NULL);
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechParameterPool) pool = open_pool (directory, g_getenv ("PECM30_SPEECH_CATALOG_SHA"), &error);
        g_autoptr(GBytes) original = g_bytes_new_static ("sentinel", 8);
        GBytes *selected = original;
        Pecm30SpeechParameterIdentity identity, unchanged;

        g_assert_nonnull (pool);
        memset (&identity, 0x5a, sizeof (identity));
        unchanged = identity;
        if (fault == 0) {
            int descriptor = open (normal, O_WRONLY);

            g_assert_cmpint (write (descriptor, "x", 1), ==, 1);
            close (descriptor);
        } else if (fault == 1 || fault == 2) {
            g_assert_cmpint (g_unlink (normal), ==, 0);
            g_assert_cmpint (fault == 1 ? symlink (handsfree, normal) : link (handsfree, normal), ==, 0);
        } else
            g_assert_cmpint (g_chmod (fault == 3 ? normal : directory, 0777), ==, 0);
        g_assert_false (pecm30_speech_parameter_pool_select (pool, 1, 0, &selected, &identity, &error));
        g_assert_nonnull (error);
        g_assert_true (selected == original);
        g_assert_cmpmem (&identity, sizeof (identity), &unchanged, sizeof (unchanged));
        remove_pool (directory);
    }
}

static void
test_catalog_symlink_and_authenticated_path_escape_or_wrong_identity_are_refused (void)
{
    for (guint fault = 0; fault < 3; fault++) {
        gchar *directory = private_pool ();
        g_autofree gchar *catalog_path = g_build_filename (directory, "catalog.ini", NULL);
        g_autofree gchar *pin = NULL;
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechParameterPool) pool = NULL;

        if (fault == 0) {
            g_autofree gchar *source = g_build_filename (g_getenv ("PECM30_SPEECH_POOL"), "catalog.ini", NULL);

            g_assert_cmpint (g_unlink (catalog_path), ==, 0);
            g_assert_cmpint (symlink (source, catalog_path), ==, 0);
            pin = g_strdup (g_getenv ("PECM30_SPEECH_CATALOG_SHA"));
        } else {
            g_autoptr(GKeyFile) catalog = g_key_file_new ();
            g_autofree gchar *bytes = NULL;
            gsize length;

            g_assert_true (g_key_file_load_from_file (catalog, catalog_path, G_KEY_FILE_NONE, &error));
            if (fault == 1)
                g_key_file_set_string (catalog, "device1-volume0", "file", "../normal-volume0.bin");
            else
                g_key_file_set_uint64 (catalog, "device1-volume0", "output-device", 2);
            bytes = g_key_file_to_data (catalog, &length, &error);
            g_assert_true (g_file_set_contents (catalog_path, bytes, (gssize) length, &error));
            pin = g_compute_checksum_for_data (G_CHECKSUM_SHA256, (const guchar *) bytes, length);
        }
        pool = open_pool (directory, pin, &error);
        g_assert_null (pool);
        g_assert_nonnull (error);
        remove_pool (directory);
    }
}

static void
test_verified_memory_cache_survives_disk_replacement_without_adopting_new_bytes (void)
{
    gchar *directory = private_pool ();
    g_autofree gchar *path = g_build_filename (directory, "normal-volume0.bin", NULL);
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechParameterPool) pool = open_pool (directory, g_getenv ("PECM30_SPEECH_CATALOG_SHA"), &error);
    g_autoptr(GBytes) first = NULL;
    g_autoptr(GBytes) second = NULL;
    Pecm30SpeechParameterIdentity first_id, second_id;

    g_assert_true (pecm30_speech_parameter_pool_select (pool, 1, 0, &first, &first_id, &error));
    g_assert_cmpint (g_unlink (path), ==, 0);
    g_assert_true (g_file_set_contents (path, "changed", 7, &error));
    g_assert_true (pecm30_speech_parameter_pool_select (pool, 1, 0, &second, &second_id, &error));
    g_assert_true (g_bytes_equal (first, second));
    g_assert_cmpmem (&first_id, sizeof (first_id), &second_id, sizeof (second_id));
    remove_pool (directory);
}

static void
test_authenticated_catalog_cannot_mislabel_blob_layout_profile_or_volume (void)
{
    for (guint fault = 0; fault < 3; fault++) {
        gchar *directory = private_pool ();
        g_autofree gchar *blob_path = g_build_filename (directory, "normal-volume0.bin", NULL);
        g_autofree gchar *catalog_path = g_build_filename (directory, "catalog.ini", NULL);
        g_autofree gchar *blob = NULL;
        g_autofree gchar *catalog_bytes = NULL;
        g_autofree gchar *blob_sha256 = NULL;
        g_autofree gchar *catalog_sha256 = NULL;
        g_autoptr(GKeyFile) catalog = g_key_file_new ();
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechParameterPool) pool = NULL;
        g_autoptr(GBytes) selected = NULL;
        Pecm30SpeechParameterIdentity identity;
        gsize length, catalog_length;

        g_assert_true (g_file_get_contents (blob_path, &blob, &length, &error));
        blob[fault == 0 ? 3072 : fault == 1 ? 3084 : 3086] ^= 1;
        blob_sha256 = g_compute_checksum_for_data (G_CHECKSUM_SHA256, (const guchar *) blob, length);
        g_assert_true (g_file_set_contents (blob_path, blob, (gssize) length, &error));
        g_assert_true (g_key_file_load_from_file (catalog, catalog_path, G_KEY_FILE_NONE, &error));
        g_key_file_set_string (catalog, "device1-volume0", "sha256", blob_sha256);
        catalog_bytes = g_key_file_to_data (catalog, &catalog_length, &error);
        catalog_sha256 = g_compute_checksum_for_data (G_CHECKSUM_SHA256, (const guchar *) catalog_bytes, catalog_length);
        g_assert_true (g_file_set_contents (catalog_path, catalog_bytes, (gssize) catalog_length, &error));
        pool = open_pool (directory, catalog_sha256, &error);
        g_assert_nonnull (pool);
        g_assert_false (pecm30_speech_parameter_pool_select (pool, 1, 0, &selected, &identity, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
        g_assert_null (selected);
        remove_pool (directory);
    }
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    umask (0077);
    g_assert_cmpuint (geteuid (), ==, 0);
    g_test_add_func ("/speech-pool/all-28-profiles", test_all_28_actual_profiles_have_pinned_hash_and_identity_without_md_claims);
    g_test_add_func ("/speech-pool/external-trust-anchor", test_external_catalog_pin_is_not_taken_from_the_untrusted_file);
    g_test_add_func ("/speech-pool/file-boundaries", test_tampered_blob_symlink_hardlink_and_writable_storage_are_refused);
    g_test_add_func ("/speech-pool/catalog-boundaries", test_catalog_symlink_and_authenticated_path_escape_or_wrong_identity_are_refused);
    g_test_add_func ("/speech-pool/immutable-cache", test_verified_memory_cache_survives_disk_replacement_without_adopting_new_bytes);
    g_test_add_func ("/speech-pool/authenticated-layout-identity", test_authenticated_catalog_cannot_mislabel_blob_layout_profile_or_volume);
    return g_test_run ();
}
