#include "pecm30-speech-media-guard.c"

#include <sys/wait.h>
#include <stdio.h>

static GObject *owner;
static gboolean provider_valid = TRUE;
static guint validations;
static const Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, 1000 };

static gboolean
validate (GObject *provider, const Pecm30SpeechScope *physical, GError **error)
{
    g_assert_true (provider == owner);
    g_assert_cmpstr (physical->binding, ==, scope.binding);
    g_assert_cmpuint (physical->epoch, ==, scope.epoch);
    g_assert_cmpuint (physical->generation, ==, scope.generation);
    validations++;
    return provider_valid;
}

static void
create_lock (void)
{
    int descriptor = open (MEDIA_GUARD_DIRECTORY "/route.lock", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0640);

    g_assert_cmpint (descriptor, >=, 0);
    g_assert_cmpint (fchmod (descriptor, 0640), ==, 0);
    g_assert_cmpint (close (descriptor), ==, 0);
}

static void
fixture_reset (void)
{
    g_assert_cmpuint (geteuid (), ==, 0);
    g_assert_cmpint (chmod (MEDIA_GUARD_DIRECTORY, 0750), ==, 0);
    unlink (MEDIA_GUARD_DIRECTORY "/route.lock");
    unlink (MEDIA_GUARD_DIRECTORY "/alias");
    unlink (MEDIA_GUARD_DIRECTORY "/old");
    unlink (MEDIA_GUARD_DIRECTORY "/target");
    create_lock ();
    provider_valid = TRUE;
    validations = 0;
}

static Pecm30SpeechMediaGuard *
new_guard (void)
{
    GError *error = NULL;
    Pecm30SpeechMediaGuard *guard = pecm30_speech_media_guard_new (owner, &scope, validate, &error);

    g_assert_no_error (error);
    g_assert_nonnull (guard);
    return guard;
}

static gboolean
status_flag (Pecm30SpeechMediaGuard *guard, const gchar *key)
{
    g_autoptr(GVariant) snapshot = pecm30_speech_media_guard_snapshot (guard);
    gboolean value = FALSE;

    g_assert_true (g_variant_lookup (snapshot, key, "b", &value));
    return value;
}

static int
peer_descriptor (const gchar *name)
{
    int descriptor = open (name, O_RDONLY | O_CLOEXEC);

    g_assert_cmpint (descriptor, >=, 0);
    return descriptor;
}

static void
assert_peer_blocked (const gchar *name)
{
    int descriptor = peer_descriptor (name);

    g_assert_cmpint (flock (descriptor, LOCK_SH | LOCK_NB), ==, -1);
    g_assert_cmpint (errno, ==, EWOULDBLOCK);
    close (descriptor);
}

static void
test_constructor_and_scope (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechMediaGuard) guard = NULL;

    fixture_reset ();
    unlink (MEDIA_GUARD_DIRECTORY "/route.lock");
    guard = new_guard ();
    g_assert_cmpint (guard->descriptor, ==, -1);
    g_assert_cmpuint (validations, ==, 0);
    g_assert_false (g_file_test (MEDIA_GUARD_DIRECTORY "/route.lock", G_FILE_TEST_EXISTS));
    provider_valid = FALSE;
    g_assert_false (pecm30_speech_media_guard_try_acquire (guard, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_false (status_flag (guard, "cooperating-writers-excluded"));
}

static void
test_actual_lock_and_explicit_release (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechMediaGuard) guard = NULL;
    int descriptor;

    fixture_reset ();
    guard = new_guard ();
    g_assert_true (pecm30_speech_media_guard_try_acquire (guard, &error));
    g_assert_true (pecm30_speech_media_guard_check (guard, &error));
    g_assert_true (status_flag (guard, "cooperating-writers-excluded"));
    g_assert_false (status_flag (guard, "raw-alsa-clients-excluded"));
    g_assert_false (status_flag (guard, "modem-channel-released"));
    g_assert_true (fcntl (guard->descriptor, F_GETFD) & FD_CLOEXEC);
    g_assert_true (fcntl (guard->directory, F_GETFD) & FD_CLOEXEC);
    assert_peer_blocked (MEDIA_GUARD_DIRECTORY "/route.lock");
    g_assert_true (pecm30_speech_media_guard_release (guard, &error));
    g_assert_no_error (error);
    descriptor = peer_descriptor (MEDIA_GUARD_DIRECTORY "/route.lock");
    g_assert_cmpint (flock (descriptor, LOCK_SH | LOCK_NB), ==, 0);
    close (descriptor);
    g_assert_false (pecm30_speech_media_guard_try_acquire (guard, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
}

static void
test_busy_is_nonblocking_and_revalidates (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechMediaGuard) guard = NULL;
    int notification[2], gate[2], status;
    pid_t child;
    char byte;

    fixture_reset ();
    g_assert_cmpint (pipe (notification), ==, 0);
    g_assert_cmpint (pipe (gate), ==, 0);
    child = fork ();
    g_assert_cmpint (child, >=, 0);
    if (!child) {
        int descriptor = open (MEDIA_GUARD_DIRECTORY "/route.lock", O_RDONLY | O_CLOEXEC);

        close (notification[0]);
        close (gate[1]);
        if (descriptor < 0 || flock (descriptor, LOCK_SH) < 0 || write (notification[1], "1", 1) != 1 ||
            read (gate[0], &byte, 1) != 1)
            _exit (2);
        close (descriptor);
        _exit (0);
    }
    close (notification[1]);
    close (gate[0]);
    g_assert_cmpint (read (notification[0], &byte, 1), ==, 1);
    guard = new_guard ();
    g_assert_false (pecm30_speech_media_guard_try_acquire (guard, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_false (status_flag (guard, "fault-history"));
    g_clear_error (&error);
    g_assert_cmpint (write (gate[1], "1", 1), ==, 1);
    g_assert_cmpint (waitpid (child, &status, 0), ==, child);
    g_assert_cmpint (status, ==, 0);
    close (notification[0]);
    close (gate[1]);
    g_assert_true (pecm30_speech_media_guard_try_acquire (guard, &error));
    g_assert_true (pecm30_speech_media_guard_release (guard, &error));
}

static void
test_reject_unsafe_real_files (void)
{
    for (guint scenario = 0; scenario < 7; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechMediaGuard) guard = NULL;

        fixture_reset ();
        if (scenario == 0)
            unlink (MEDIA_GUARD_DIRECTORY "/route.lock");
        if (scenario == 1) {
            rename (MEDIA_GUARD_DIRECTORY "/route.lock", MEDIA_GUARD_DIRECTORY "/target");
            g_assert_cmpint (symlink ("target", MEDIA_GUARD_DIRECTORY "/route.lock"), ==, 0);
        }
        if (scenario == 2)
            g_assert_cmpint (link (MEDIA_GUARD_DIRECTORY "/route.lock", MEDIA_GUARD_DIRECTORY "/alias"), ==, 0);
        if (scenario == 3)
            g_assert_cmpint (chmod (MEDIA_GUARD_DIRECTORY "/route.lock", 0660), ==, 0);
        if (scenario == 4)
            g_assert_cmpint (chmod (MEDIA_GUARD_DIRECTORY, 0770), ==, 0);
        if (scenario == 5) {
            int descriptor = open (MEDIA_GUARD_DIRECTORY "/route.lock", O_WRONLY);

            g_assert_cmpint (write (descriptor, "1", 1), ==, 1);
            close (descriptor);
        }
        if (scenario == 6) {
            unlink (MEDIA_GUARD_DIRECTORY "/route.lock");
            g_assert_cmpint (mkfifo (MEDIA_GUARD_DIRECTORY "/route.lock", 0640), ==, 0);
        }
        guard = new_guard ();
        g_assert_false (pecm30_speech_media_guard_try_acquire (guard, &error));
        g_assert_nonnull (error);
        g_assert_false (status_flag (guard, "cooperating-writers-excluded"));
        g_assert_cmpint (guard->descriptor, ==, -1);
    }
    fixture_reset ();
}

static void
test_changed_inode_and_provider_keep_old_lock_until_cleanup (void)
{
    for (guint scenario = 0; scenario < 2; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechMediaGuard) guard = NULL;
        const gchar *locked_path = MEDIA_GUARD_DIRECTORY "/route.lock";

        fixture_reset ();
        guard = new_guard ();
        g_assert_true (pecm30_speech_media_guard_try_acquire (guard, &error));
        if (scenario == 0) {
            g_assert_cmpint (rename (locked_path, MEDIA_GUARD_DIRECTORY "/old"), ==, 0);
            create_lock ();
            locked_path = MEDIA_GUARD_DIRECTORY "/old";
        } else {
            provider_valid = FALSE;
        }
        g_assert_false (pecm30_speech_media_guard_check (guard, &error));
        g_assert_nonnull (error);
        g_assert_true (status_flag (guard, "fault-history"));
        assert_peer_blocked (locked_path);
        g_clear_error (&error);
        g_assert_true (pecm30_speech_media_guard_release (guard, &error));
        g_assert_true (status_flag (guard, "fault-history"));
        g_assert_false (status_flag (guard, "modem-channel-released"));
    }
}

static gpointer
foreign_thread (gpointer data)
{
    g_autoptr(GError) error = NULL;

    g_assert_false (pecm30_speech_media_guard_check (data, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_FAILED);
    return NULL;
}

static void
test_thread_and_dispose (void)
{
    g_autoptr(GError) error = NULL;
    Pecm30SpeechMediaGuard *guard;
    GThread *thread;
    int descriptor;

    fixture_reset ();
    guard = new_guard ();
    g_assert_true (pecm30_speech_media_guard_try_acquire (guard, &error));
    thread = g_thread_new ("foreign-media-guard", foreign_thread, guard);
    g_thread_join (thread);
    g_assert_true (pecm30_speech_media_guard_check (guard, &error));
    pecm30_speech_media_guard_free (guard);
    descriptor = peer_descriptor (MEDIA_GUARD_DIRECTORY "/route.lock");
    g_assert_cmpint (flock (descriptor, LOCK_SH | LOCK_NB), ==, 0);
    close (descriptor);
}

static int
command_mode (gboolean hold)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechMediaGuard) guard = new_guard ();

    if (!pecm30_speech_media_guard_try_acquire (guard, &error)) {
        if (g_error_matches (error, G_IO_ERROR, G_IO_ERROR_BUSY))
            return 75;
        g_printerr ("%s\n", error->message);
        return 1;
    }
    if (hold) {
        char byte;

        g_print ("held\n");
        if (read (STDIN_FILENO, &byte, 1) != 1)
            return 2;
    }
    return pecm30_speech_media_guard_release (guard, &error) ? 0 : 1;
}

int
main (int argc, char **argv)
{
    int result;

    owner = g_object_new (G_TYPE_OBJECT, NULL);
    if (argc == 2 && (!strcmp (argv[1], "--try") || !strcmp (argv[1], "--hold"))) {
        result = command_mode (!strcmp (argv[1], "--hold"));
        g_object_unref (owner);
        return result;
    }
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/speech-media-guard/constructor-scope", test_constructor_and_scope);
    g_test_add_func ("/speech-media-guard/actual-lock-release", test_actual_lock_and_explicit_release);
    g_test_add_func ("/speech-media-guard/busy-real-process", test_busy_is_nonblocking_and_revalidates);
    g_test_add_func ("/speech-media-guard/unsafe-real-files", test_reject_unsafe_real_files);
    g_test_add_func ("/speech-media-guard/changed-inode-provider", test_changed_inode_and_provider_keep_old_lock_until_cleanup);
    g_test_add_func ("/speech-media-guard/thread-dispose", test_thread_and_dispose);
    result = g_test_run ();
    g_object_unref (owner);
    return result;
}
