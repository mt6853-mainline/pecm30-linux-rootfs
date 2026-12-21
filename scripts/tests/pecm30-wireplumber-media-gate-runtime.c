#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "pecm30-wireplumber-media-gate.c"

static gboolean activated;
static guint changes;

static void
activation_done (GObject *object, GAsyncResult *result, gpointer data)
{
    g_autoptr(GError) error = NULL;

    g_assert_true (wp_object_activate_finish (WP_OBJECT (object), result, &error));
    g_assert_no_error (error);
    activated = TRUE;
}

static void
changed (GObject *object, gpointer data)
{
    changes++;
}

static gboolean
allowed (GObject *object)
{
    gboolean value = FALSE;

    g_signal_emit_by_name (object, "media-allowed", &value);
    return value;
}

static void
wait_change (guint before)
{
    gint64 deadline = g_get_monotonic_time () + 2000000;

    while (changes == before && g_get_monotonic_time () < deadline) {
        while (g_main_context_iteration (NULL, FALSE)) {}
        g_usleep (1000);
    }
    g_assert_cmpuint (changes, >, before);
}

static void
test_native_plugin_action_and_real_file_monitor (void)
{
    g_autoptr(WpCore) core = wp_core_new (NULL, NULL, NULL);
    g_autoptr(GObject) object = wireplumber__module_init (core, NULL, NULL);
    guint before;
    guint64 generation = 0;
    gboolean bound = FALSE;
    int descriptor;

    g_assert_nonnull (object);
    g_assert_false (allowed (object));
    g_signal_connect (object, "changed", G_CALLBACK (changed), NULL);
    wp_object_activate (WP_OBJECT (object), WP_PLUGIN_FEATURE_ENABLED, NULL, activation_done, NULL);
    while (!activated)
        g_main_context_iteration (NULL, TRUE);
    {
        g_autoptr(GError) error = NULL;
        gboolean clear = pecm30_speech_media_latch_system_allowed (&error);

        g_assert_no_error (error);
        g_assert_true (clear);
    }
    g_assert_false (allowed (object));
    g_signal_emit_by_name (object, "bind-monitor", PECM30_MEDIA_GATE_POLICY, &generation);
    g_assert_cmpuint (generation, >, 0);
    g_signal_emit_by_name (object, "bind-card", generation, 5U, PECM30_MEDIA_GATE_CARD_ID, &bound);
    g_assert_true (bound);
    g_assert_true (allowed (object));
    before = changes;
    descriptor = open (PECM30_SPEECH_MEDIA_DIRECTORY "/blocked.next", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0640);
    g_assert_cmpint (descriptor, >=, 0);
    close (descriptor);
    g_assert_false (allowed (object));
    wait_change (before);
    before = changes;
    g_assert_cmpint (unlink (PECM30_SPEECH_MEDIA_DIRECTORY "/blocked.next"), ==, 0);
    g_assert_true (allowed (object));
    wait_change (before);
    before = changes;
    g_assert_cmpint (chmod (PECM30_SPEECH_MEDIA_DIRECTORY, 02770), ==, 0);
    g_assert_false (allowed (object));
    wait_change (before);
    g_assert_cmpint (chmod (PECM30_SPEECH_MEDIA_DIRECTORY, 02750), ==, 0);
    g_assert_true (allowed (object));
    wp_object_deactivate (WP_OBJECT (object), WP_PLUGIN_FEATURE_ENABLED);
    g_assert_false (allowed (object));
}

int
main (int count, char **arguments)
{
    wp_init (WP_INIT_ALL);
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech-media-gate/native-monitor", test_native_plugin_action_and_real_file_monitor);
    return g_test_run ();
}
