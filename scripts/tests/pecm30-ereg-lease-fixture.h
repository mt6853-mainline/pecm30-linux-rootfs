#define _GNU_SOURCE
#include <gio/gio.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static const gchar *failure_key;
static gboolean failure_hit;
static int injected_fsync (int descriptor);
static ssize_t injected_write (int descriptor, const void *buffer, size_t count);
static int injected_renameat (int old_directory, const char *old_name, int new_directory, const char *new_name);
static int injected_unlinkat (int directory, const char *name, int flags);

#define fsync injected_fsync
#define write injected_write
#define renameat injected_renameat
#define unlinkat injected_unlinkat
#include "pecm30-ereg-lease.c"
#undef fsync
#undef write
#undef renameat
#undef unlinkat

static gboolean
inject (const gchar *key)
{
    if (!failure_hit && !g_strcmp0 (failure_key, key)) {
        failure_hit = TRUE;
        errno = EIO;
        return TRUE;
    }
    return FALSE;
}

static int
injected_fsync (int descriptor)
{
    struct stat metadata;

    g_assert_cmpint (fstat (descriptor, &metadata), ==, 0);
    return inject (S_ISDIR (metadata.st_mode) ? "sync-directory" : "sync-file") ? -1 : fsync (descriptor);
}

static ssize_t
injected_write (int descriptor, const void *buffer, size_t count)
{
    if (inject ("write"))
        return -1;
    if (inject ("write-zero"))
        return 0;
    if (inject ("write-eintr")) {
        errno = EINTR;
        return -1;
    }
    if (inject ("write-short"))
        return write (descriptor, buffer, 1);
    return write (descriptor, buffer, count);
}

static int
injected_renameat (int old_directory, const char *old_name, int new_directory, const char *new_name)
{
    return inject ("rename") ? -1 : renameat (old_directory, old_name, new_directory, new_name);
}

static int
injected_unlinkat (int directory, const char *name, int flags)
{
    return inject ("unlink") ? -1 : unlinkat (directory, name, flags);
}

static int fixture_parent = -1;
static gchar *fixture_directory;
static const gchar *fixture_binding = "5521dcea-a22d-451d-85cf-b0f0ea8f848a:PECM30TEST000001:1234:5678:2";

static void
remove_fixture (const gchar *path)
{
    struct stat metadata;

    g_assert_cmpint (lstat (path, &metadata), ==, 0);
    if (S_ISDIR (metadata.st_mode)) {
        GDir *directory = g_dir_open (path, 0, NULL);
        const gchar *name;

        g_assert_nonnull (directory);
        while ((name = g_dir_read_name (directory))) {
            gchar *child = g_build_filename (path, name, NULL);

            remove_fixture (child);
            g_free (child);
        }
        g_dir_close (directory);
        g_assert_cmpint (rmdir (path), ==, 0);
    } else
        g_assert_cmpint (unlink (path), ==, 0);
}

static void
fixture_begin (void)
{
    failure_key = NULL;
    failure_hit = FALSE;
    fixture_directory = g_dir_make_tmp ("ereg-private-XXXXXX", NULL);
    g_assert_nonnull (fixture_directory);
    fixture_parent = open (fixture_directory, O_DIRECTORY | O_RDONLY | O_CLOEXEC);
    g_assert_cmpint (fixture_parent, >=, 0);
}

static void
fixture_end (void)
{
    close (fixture_parent);
    fixture_parent = -1;
    remove_fixture (fixture_directory);
    g_clear_pointer (&fixture_directory, g_free);
}

static gchar *
fixture_binding_load (GError **error)
{
    return g_strdup (fixture_binding);
}

static Pecm30EregLease *
fixture_lease_open (const gchar *binding, guint target, GError **error)
{
    return lease_open_at (fixture_parent, binding, target, error);
}

static void
fixture_record (Pecm30EregLease *lease, const gchar *contents, gssize length)
{
    int descriptor = openat (lease->directory, EREG_RECORD, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);

    g_assert_cmpint (descriptor, >=, 0);
    if (length < 0)
        length = strlen (contents);
    g_assert_cmpint (write (descriptor, contents, length), ==, length);
    g_assert_cmpint (close (descriptor), ==, 0);
}
