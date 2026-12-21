#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <gio/gio.h>
#include <stdio.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static guint sync_calls, fail_sync;

static int
fixture_fsync (int descriptor)
{
    if (++sync_calls == fail_sync) {
        errno = EIO;
        return -1;
    }
    return fsync (descriptor);
}

#define fsync fixture_fsync
#include "pecm30-speech-media-latch.c"
#undef fsync

static struct {
    gchar *path;
    int directory;
    Pecm30SpeechMediaLatch *writer;
} fixture;

static void
begin (void)
{
    g_autoptr(GError) error = NULL;
    int descriptor;

    sync_calls = fail_sync = 0;
    fixture.path = g_dir_make_tmp ("media-latch-XXXXXX", &error);
    g_assert_no_error (error);
    g_assert_cmpint (chmod (fixture.path, 02750), ==, 0);
    fixture.directory = open (fixture.path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    g_assert_cmpint (fixture.directory, >=, 0);
    descriptor = openat (fixture.directory, LATCH_LOCK, O_RDONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0640);
    g_assert_cmpint (descriptor, >=, 0);
    g_assert_cmpint (fchmod (descriptor, 0640), ==, 0);
    close (descriptor);
    fixture.writer = pecm30_speech_media_latch_new (fixture.directory, fixture.path, getgid (),
        "37aad019-6866-45b0-ae34-1cb551309090", &error);
    g_assert_no_error (error);
    g_assert_nonnull (fixture.writer);
}

static void
end (void)
{
    g_clear_pointer (&fixture.writer, pecm30_speech_media_latch_free);
    close (fixture.directory);
    g_free (fixture.path);
}

static void
test_repeat_and_strict_readonly_reader (void)
{
    g_autoptr(GError) error = NULL;

    begin ();
    for (guint call = 0; call < 3; call++) {
        g_assert_true (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), &error));
        g_assert_true (pecm30_speech_media_latch_block (fixture.writer, &error));
        g_assert_no_error (error);
        g_assert_true (pecm30_speech_media_latch_check (fixture.writer, &error));
        g_assert_false (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), NULL));
        g_assert_true (pecm30_speech_media_latch_owned (fixture.writer));
        g_assert_true (pecm30_speech_media_latch_clear (fixture.writer, &error));
        g_assert_no_error (error);
        g_assert_false (pecm30_speech_media_latch_owned (fixture.writer));
    }
    g_assert_cmpuint (sync_calls, ==, 9);
    end ();
}

static void
test_actual_process_death_never_clears_or_adopts (void)
{
    pid_t child;
    int status;
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechMediaLatch) replacement = NULL;

    begin ();
    child = fork ();
    g_assert_cmpint (child, >=, 0);
    if (!child) {
        g_assert_true (pecm30_speech_media_latch_block (fixture.writer, NULL));
        _exit (0);
    }
    g_assert_cmpint (waitpid (child, &status, 0), ==, child);
    g_assert_true (WIFEXITED (status));
    g_assert_cmpint (WEXITSTATUS (status), ==, 0);
    g_clear_pointer (&fixture.writer, pecm30_speech_media_latch_free);
    g_assert_false (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), &error));
    g_assert_nonnull (error);
    g_clear_error (&error);
    replacement = pecm30_speech_media_latch_new (fixture.directory, fixture.path, getgid (),
        "ccab4b4c-dd70-4e40-b1d8-9d0e2b97976c", &error);
    g_assert_null (replacement);
    g_assert_nonnull (error);
    g_assert_cmpint (faccessat (fixture.directory, LATCH_RECORD, F_OK, 0), ==, 0);
    end ();
}

static void
test_sync_failure_preserves_fail_closed_state (void)
{
    for (guint boundary = 1; boundary <= 3; boundary++) {
        g_autoptr(GError) error = NULL;

        begin ();
        fail_sync = boundary;
        if (boundary < 3)
            g_assert_false (pecm30_speech_media_latch_block (fixture.writer, &error));
        else {
            g_assert_true (pecm30_speech_media_latch_block (fixture.writer, &error));
            g_assert_false (pecm30_speech_media_latch_clear (fixture.writer, &error));
        }
        g_assert_nonnull (error);
        g_assert_true (pecm30_speech_media_latch_owned (fixture.writer));
        g_assert_false (pecm30_speech_media_latch_check (fixture.writer, NULL));
        g_assert_false (pecm30_speech_media_latch_clear (fixture.writer, NULL));
        g_assert_false (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), NULL));
        g_clear_pointer (&fixture.writer, pecm30_speech_media_latch_free);
        g_assert_cmpint (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), NULL), ==, boundary == 3);
        end ();
    }
}

static void
test_markers_and_unsafe_metadata_never_allow_media (void)
{
    for (guint variant = 0; variant < 9; variant++) {
        int descriptor;

        begin ();
        g_clear_pointer (&fixture.writer, pecm30_speech_media_latch_free);
        if (variant < 2) {
            descriptor = openat (fixture.directory, variant ? LATCH_NEXT : LATCH_RECORD,
                O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0640);
            g_assert_cmpint (descriptor, >=, 0);
            close (descriptor);
        } else if (variant == 2)
            g_assert_cmpint (symlinkat ("/dev/null", fixture.directory, LATCH_RECORD), ==, 0);
        else if (variant == 3)
            g_assert_cmpint (mkfifoat (fixture.directory, LATCH_RECORD, 0640), ==, 0);
        else if (variant == 4)
            g_assert_cmpint (fchmodat (fixture.directory, LATCH_LOCK, 0660, 0), ==, 0);
        else if (variant == 5)
            g_assert_cmpint (chmod (fixture.path, 02770), ==, 0);
        else if (variant == 6)
            g_assert_cmpint (linkat (fixture.directory, LATCH_LOCK, fixture.directory, "lock-alias", 0), ==, 0);
        else if (variant == 7) {
            g_assert_cmpint (unlinkat (fixture.directory, LATCH_LOCK, 0), ==, 0);
            g_assert_cmpint (symlinkat ("/dev/zero", fixture.directory, LATCH_LOCK), ==, 0);
        } else {
            descriptor = openat (fixture.directory, LATCH_LOCK, O_WRONLY | O_CLOEXEC);
            g_assert_cmpint (descriptor, >=, 0);
            g_assert_cmpint (write (descriptor, "x", 1), ==, 1);
            close (descriptor);
        }
        g_assert_false (pecm30_speech_media_latch_allowed (fixture.directory, getgid (), NULL));
        fixture.writer = pecm30_speech_media_latch_new (fixture.directory, fixture.path, getgid (),
            "ccab4b4c-dd70-4e40-b1d8-9d0e2b97976c", NULL);
        g_assert_null (fixture.writer);
        end ();
    }
}

static void
test_own_record_tamper_is_not_erased (void)
{
    for (guint variant = 0; variant < 3; variant++) {
        int descriptor;

        begin ();
        g_assert_true (pecm30_speech_media_latch_block (fixture.writer, NULL));
        if (!variant) {
            descriptor = openat (fixture.directory, LATCH_RECORD, O_WRONLY | O_CLOEXEC);
            g_assert_cmpint (descriptor, >=, 0);
            g_assert_cmpint (write (descriptor, "X", 1), ==, 1);
            close (descriptor);
        } else if (variant == 1)
            g_assert_cmpint (linkat (fixture.directory, LATCH_RECORD, fixture.directory, "record-alias", 0), ==, 0);
        else {
            g_assert_cmpint (renameat (fixture.directory, LATCH_LOCK, fixture.directory, "old-lock"), ==, 0);
            descriptor = openat (fixture.directory, LATCH_LOCK, O_RDONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0640);
            g_assert_cmpint (descriptor, >=, 0);
            g_assert_cmpint (fchmod (descriptor, 0640), ==, 0);
            close (descriptor);
        }
        g_assert_false (pecm30_speech_media_latch_check (fixture.writer, NULL));
        g_assert_false (pecm30_speech_media_latch_clear (fixture.writer, NULL));
        g_assert_cmpint (faccessat (fixture.directory, LATCH_RECORD, F_OK, 0), ==, 0);
        end ();
    }
}

static void
test_named_directory_replacement_prevents_writer_progress (void)
{
    g_autofree gchar *moved = NULL;

    begin ();
    moved = g_strconcat (fixture.path, "-moved", NULL);
    g_assert_cmpint (rename (fixture.path, moved), ==, 0);
    g_assert_cmpint (mkdir (fixture.path, 02750), ==, 0);
    g_assert_false (pecm30_speech_media_latch_check (fixture.writer, NULL));
    g_assert_false (pecm30_speech_media_latch_block (fixture.writer, NULL));
    g_assert_cmpuint (sync_calls, ==, 0);
    end ();
}

int
main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech-media-latch/repeat-readonly", test_repeat_and_strict_readonly_reader);
    g_test_add_func ("/speech-media-latch/process-death", test_actual_process_death_never_clears_or_adopts);
    g_test_add_func ("/speech-media-latch/fsync-failure", test_sync_failure_preserves_fail_closed_state);
    g_test_add_func ("/speech-media-latch/unsafe-markers", test_markers_and_unsafe_metadata_never_allow_media);
    g_test_add_func ("/speech-media-latch/tamper-no-erase", test_own_record_tamper_is_not_erased);
    g_test_add_func ("/speech-media-latch/directory-replaced", test_named_directory_replacement_prevents_writer_progress);
    return g_test_run ();
}
