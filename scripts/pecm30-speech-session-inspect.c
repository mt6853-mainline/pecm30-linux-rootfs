#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "pecm30-speech-session.h"
#include "pecm30-speech-bus.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct {
    GMainLoop *loop;
    gboolean success;
    GError *error;
} Inspection;

static void
completed (GObject *source, GAsyncResult *result, gpointer user_data)
{
    Inspection *inspection = user_data;

    inspection->success = pecm30_speech_session_finish (PECM30_SPEECH_SESSION (source), result, &inspection->error);
    g_main_loop_quit (inspection->loop);
}

int
main (int argc, char **argv)
{
    g_autofree gchar *command_line = NULL, *status = NULL, *printed = NULL;
    g_auto(GStrv) arguments = NULL, fields = NULL;
    g_autoptr(GDBusConnection) bus = NULL;
    g_autoptr(GDBusConnection) user_bus = NULL;
    g_autoptr(Pecm30SpeechSession) session = NULL;
    g_autoptr(GVariant) snapshot = NULL;
    g_autoptr(GError) error = NULL;
    g_autoptr(GMainLoop) loop = g_main_loop_new (NULL, FALSE);
    Inspection inspection = { .loop = loop };
    guint serial_count = 0;
    int descriptor = -1;
    guint32 uid = G_MAXUINT32;
    struct stat metadata;

    gboolean connect_bus = argc == 3 && !g_strcmp0 (argv[1], "--probe-user-bus");

    if ((!connect_bus && (argc != 2 || g_strcmp0 (argv[1], "--probe"))) || geteuid ()) {
        g_printerr ("Requires root and explicit --probe or --probe-user-bus HELPER; no audio or modem operations\n");
        return 2;
    }
    if (!g_file_get_contents ("/proc/cmdline", &command_line, NULL, &error))
        goto failed;
    arguments = g_strsplit_set (command_line, " \t\r\n", -1);
    for (guint index = 0; arguments[index]; index++)
        serial_count += !g_strcmp0 (arguments[index], "androidboot.serialno=PECM30TEST000001");
    if (serial_count != 1) {
        g_printerr ("Target serial mismatch; no bus query performed\n");
        return 3;
    }
    if (!g_file_get_contents ("/proc/self/status", &status, NULL, &error))
        goto failed;
    fields = g_strsplit (status, "\n", -1);
    for (guint index = 0; fields[index]; index++)
        if (g_str_has_prefix (fields[index], "CapEff:") || g_str_has_prefix (fields[index], "CapBnd:") ||
            g_str_has_prefix (fields[index], "NoNewPrivs:"))
            g_print ("%s\n", fields[index]);
    bus = g_dbus_connection_new_for_address_sync ("unix:path=/run/dbus/system_bus_socket",
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);
    if (!bus)
        goto failed;
    g_dbus_connection_set_exit_on_close (bus, FALSE);
    session = pecm30_speech_session_new (bus, 10000, &error);
    if (!session)
        goto failed;
    pecm30_speech_session_resolve (session, NULL, completed, &inspection);
    g_main_loop_run (loop);
    if (!inspection.success) {
        error = g_steal_pointer (&inspection.error);
        goto failed;
    }
    inspection.success = FALSE;
    pecm30_speech_session_check (session, NULL, completed, &inspection);
    g_main_loop_run (loop);
    if (!inspection.success) {
        error = g_steal_pointer (&inspection.error);
        goto failed;
    }
    if (!pecm30_speech_session_dup_runtime (session, &descriptor, &uid, &error))
        goto failed;
    if (fstat (descriptor, &metadata) < 0 || !S_ISDIR (metadata.st_mode) || metadata.st_uid != uid ||
        !(fcntl (descriptor, F_GETFL) & O_PATH) || !(fcntl (descriptor, F_GETFD) & FD_CLOEXEC)) {
        close (descriptor);
        g_printerr ("Runtime directory receipt does not match the validated UID/O_PATH policy\n");
        return 4;
    }
    if (connect_bus) {
        user_bus = pecm30_speech_bus_connect_sync (descriptor, uid, argv[2], 10000, NULL, &error);
        close (descriptor);
        descriptor = -1;
        if (!user_bus)
            goto failed;
        inspection.success = FALSE;
        pecm30_speech_session_check (session, NULL, completed, &inspection);
        g_main_loop_run (loop);
        if (!inspection.success) {
            error = g_steal_pointer (&inspection.error);
            goto failed;
        }
        g_print ("authenticated-user-bus uid=%u unique=%s fd-passing=%u reservation-requested=false audio-ready=false\n",
                 uid, g_dbus_connection_get_unique_name (user_bus), g_dbus_connection_get_capabilities (user_bus));
        g_dbus_connection_close_sync (user_bus, NULL, NULL);
        g_clear_object (&user_bus);
    } else
        close (descriptor);
    snapshot = pecm30_speech_session_snapshot (session);
    printed = g_variant_print (snapshot, TRUE);
    g_print ("%s\n", printed);
    g_clear_object (&session);
    g_dbus_connection_close_sync (bus, NULL, NULL);
    return 0;

failed:
    if (user_bus)
        g_dbus_connection_close_sync (user_bus, NULL, NULL);
    g_printerr ("Read-only session inspection failed: %s\n", error ? error->message : "unknown error");
    return 1;
}
