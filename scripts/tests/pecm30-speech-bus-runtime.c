#include "pecm30-speech-bus.c"

#include <dirent.h>

static guint
descriptor_count (void)
{
    DIR *directory = opendir ("/proc/self/fd");
    guint count = 0;

    g_assert_nonnull (directory);
    while (readdir (directory))
        count++;
    closedir (directory);
    return count;
}

static void
packet_checks (void)
{
    guint initial = descriptor_count ();

    for (guint variant = 0; variant < 5; variant++) {
        int channels[2], received = -1, descriptors[2];
        Pecm30BusPacket packet = { .version = PECM30_BUS_PROTOCOL }, result;
        struct iovec vector = { .iov_base = &packet, .iov_len = sizeof (packet) };
        union { struct cmsghdr alignment; unsigned char bytes[CMSG_SPACE (sizeof (descriptors))]; } ancillary = { 0 };
        struct msghdr message = { .msg_iov = &vector, .msg_iovlen = 1 };
        g_autoptr(GError) error = NULL;

        g_assert_cmpint (socketpair (AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, channels), ==, 0);
        descriptors[0] = open ("/dev/null", O_RDONLY | O_CLOEXEC);
        descriptors[1] = open ("/dev/null", O_RDONLY | O_CLOEXEC);
        g_assert_cmpint (descriptors[0], >=, 0);
        g_assert_cmpint (descriptors[1], >=, 0);
        if (variant) {
            struct cmsghdr *control;

            message.msg_control = ancillary.bytes;
            message.msg_controllen = sizeof (ancillary.bytes);
            control = CMSG_FIRSTHDR (&message);
            control->cmsg_level = SOL_SOCKET;
            control->cmsg_type = SCM_RIGHTS;
            control->cmsg_len = CMSG_LEN (sizeof (descriptors));
            memcpy (CMSG_DATA (control), descriptors, sizeof (descriptors));
        }
        if (variant == 2)
            vector.iov_len--;
        if (variant == 3)
            packet.version++;
        if (variant == 4)
            packet.failure = EPERM;
        g_assert_cmpint (sendmsg (channels[0], &message, MSG_NOSIGNAL), >, 0);
        g_assert_false (receive_packet (channels[1], g_get_monotonic_time () + G_TIME_SPAN_SECOND, NULL,
                                       &result, &received, &error));
        g_assert_nonnull (error);
        g_assert_cmpint (received, ==, -1);
        close (descriptors[0]);
        close (descriptors[1]);
        close (channels[0]);
        close (channels[1]);
        g_assert_cmpuint (descriptor_count (), ==, initial);
    }
}

static gpointer
cancel_later (gpointer data)
{
    g_usleep (100 * G_TIME_SPAN_MILLISECOND);
    g_cancellable_cancel (data);
    return NULL;
}

static void
closed_in_context (GDBusConnection *bus, gboolean vanished, GError *error, gpointer user_data)
{
    GMainContext *context = user_data;

    g_assert_true (g_main_context_is_owner (context));
    g_object_set_data (G_OBJECT (bus), "closed-received", GINT_TO_POINTER (1));
}

int
main (int argc, char **argv)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GDBusConnection) bus = NULL;
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    g_autoptr(GThread) cancellation = NULL;
    g_autoptr(GMainContext) caller_context = NULL;
    int runtime;

    if (argc == 2 && !strcmp (argv[1], "--packet-tests")) {
        packet_checks ();
        return 0;
    }
    if (argc != 6)
        return 2;
    runtime = open (argv[1], O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (runtime < 0)
        return 3;
    if (!strcmp (argv[5], "pre-cancel"))
        g_cancellable_cancel (cancellable);
    else if (!strcmp (argv[5], "cancel"))
        cancellation = g_thread_new ("cancel-bus", cancel_later, cancellable);
    if (!strcmp (argv[5], "closed-context")) {
        caller_context = g_main_context_new ();
        g_main_context_push_thread_default (caller_context);
    }
    bus = pecm30_speech_bus_connect_sync (runtime, (guint32) g_ascii_strtoull (argv[2], NULL, 10), argv[3],
                                         (guint) g_ascii_strtoull (argv[4], NULL, 10), cancellable, &error);
    close (runtime);
    if (cancellation)
        g_thread_join (g_steal_pointer (&cancellation));
    if (!bus) {
        if (caller_context)
            g_main_context_pop_thread_default (caller_context);
        g_printerr ("domain=%s code=%d error=%s\n", error ? g_quark_to_string (error->domain) : "none",
                    error ? error->code : -1, error ? error->message : "missing error");
        return 1;
    }
    g_autoptr(GVariant) reply = g_dbus_connection_call_sync (bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
        "org.freedesktop.DBus", "GetConnectionUnixUser", g_variant_new ("(s)", g_dbus_connection_get_unique_name (bus)),
        G_VARIANT_TYPE ("(u)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, &error);
    guint32 authenticated_uid = G_MAXUINT32;

    g_assert_no_error (error);
    g_assert_nonnull (reply);
    g_variant_get (reply, "(u)", &authenticated_uid);
    g_print ("parent-uid=%u bus-uid=%u unique=%s fd-passing=%d\n", (guint) geteuid (), authenticated_uid,
             g_dbus_connection_get_unique_name (bus), g_dbus_connection_get_capabilities (bus));
    if (caller_context)
        g_signal_connect (bus, "closed", G_CALLBACK (closed_in_context), caller_context);
    g_dbus_connection_close_sync (bus, NULL, NULL);
    if (caller_context) {
        gint64 deadline = g_get_monotonic_time () + 100 * G_TIME_SPAN_MILLISECOND;

        while (!g_object_get_data (G_OBJECT (bus), "closed-received") && g_get_monotonic_time () < deadline) {
            while (g_main_context_iteration (caller_context, FALSE)) {}
            g_usleep (1000);
        }
        g_assert_nonnull (g_object_get_data (G_OBJECT (bus), "closed-received"));
        g_main_context_pop_thread_default (caller_context);
    }
    return 0;
}
