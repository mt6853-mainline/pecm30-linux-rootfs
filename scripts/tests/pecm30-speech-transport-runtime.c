#include <gio/gio.h>
#include <glib-unix.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#include "pecm30-speech-transport.h"

static struct {
    int sockets[2];
    int descriptor;
    int open_error;
    int ioctl_error;
    guint opens, closes, writes, ioctls, mutations, packets, faults;
    gboolean valid, replaced, wrong_kind, partial, change_after_write, change_after_read, retry_once, corrupt_receipt;
    gboolean observation_changes;
    gboolean enforce_prepare, hold_publish, alive_published, claim_changes_then_busy;
    gboolean claim_probe_unavailable, claim_replaces_node, claim_probe_pending;
    guint claim_busy;
    guint claim_timeout_ms;
    guint query_calls;
    guint release_corruption;
    void (*publish_release) (void);
    gboolean release_changes_owner, release_replaces_node;
    gboolean release_busy, release_probe_pending, release_probe_unavailable;
    guint64 call_id, transaction_id;
    int close_error;
    guint32 memory_flags;
    guint32 call_flags;
    guint32 phase;
    guint32 cursor;
    GThread *packet_thread;
    gboolean close_on_packet;
} fixture;

static int test_open (const char *path, int flags);
static int test_fstat (int descriptor, struct stat *metadata);
static int test_lstat (const char *path, struct stat *metadata);
static int test_ioctl (int descriptor, unsigned long command, void *request);
static int test_close (int descriptor);
static ssize_t test_write (int descriptor, const void *bytes, size_t length);
static ssize_t test_read (int descriptor, void *bytes, size_t length);
static gboolean test_contents (const gchar *path, gchar **contents, gsize *length, GError **error);

#define open test_open
#define fstat test_fstat
#define lstat test_lstat
#define ioctl test_ioctl
#define close test_close
#define write test_write
#define read test_read
#define g_file_get_contents test_contents
#include "pecm30-speech-transport.c"
#undef open
#undef fstat
#undef lstat
#undef ioctl
#undef close
#undef write
#undef read
#undef g_file_get_contents

typedef struct {
    gboolean done;
    gboolean accepted;
    GError *error;
} SendResult;

static int
test_open (const char *path, int flags)
{
    g_assert_cmpstr (path, ==, SPEECH_DEVICE);
    g_assert_cmpint (flags, ==, O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    fixture.opens++;
    if (fixture.open_error) {
        errno = fixture.open_error;
        return -1;
    }
    fixture.descriptor = fcntl (fixture.sockets[0], F_DUPFD_CLOEXEC, 3);
    return fixture.descriptor;
}

static int
test_fstat (int descriptor, struct stat *metadata)
{
    g_assert_cmpint (descriptor, ==, fixture.descriptor);
    *metadata = (struct stat){.st_mode = (fixture.wrong_kind ? S_IFREG : S_IFCHR) | 0600,
        .st_uid = 0, .st_rdev = makedev (10, 247), .st_dev = 77, .st_ino = 101};
    return 0;
}

static int
test_lstat (const char *path, struct stat *metadata)
{
    g_assert_cmpstr (path, ==, SPEECH_DEVICE);
    test_fstat (fixture.descriptor, metadata);
    if (fixture.replaced)
        metadata->st_ino++;
    return 0;
}

static gboolean
test_contents (const gchar *path, gchar **contents, gsize *length, GError **error)
{
    g_assert_cmpstr (path, ==, SPEECH_DEVICE_NUMBER);
    *contents = g_strdup ("10:247\n");
    if (length)
        *length = strlen (*contents);
    return TRUE;
}

static int
test_close (int descriptor)
{
    int result;

    g_assert_cmpint (descriptor, ==, fixture.descriptor);
    fixture.closes++;
    fixture.descriptor = -1;
    result = close (descriptor);
    if (fixture.close_error) {
        errno = fixture.close_error;
        return -1;
    }
    return result;
}

static ssize_t
test_write (int descriptor, const void *bytes, size_t length)
{
    ssize_t result;

    fixture.writes++;
    if (fixture.retry_once) {
        fixture.retry_once = FALSE;
        errno = EAGAIN;
        return -1;
    }
    result = write (descriptor, bytes, length);
    if (result > 0 && fixture.enforce_prepare) {
        const guint8 *packet = bytes;

        g_assert_cmpuint (length, ==, 16);
        g_assert_cmpuint (packet[6], ==, 0xa0);
        g_assert_cmpuint (packet[7], ==, 0x2f);
        fixture.alive_published = !fixture.hold_publish;
    }
    if (fixture.change_after_write)
        fixture.valid = FALSE;
    return fixture.partial && result > 0 ? result - 1 : result;
}

static ssize_t
test_read (int descriptor, void *bytes, size_t length)
{
    ssize_t result = read (descriptor, bytes, length);

    if (result > 0 && fixture.change_after_read)
        fixture.valid = FALSE;
    return result;
}

static int
test_ioctl (int descriptor, unsigned long command, void *value)
{
    gboolean inspect = command == PECM30_SPEECH_CALL_INFO || command == PECM30_SPEECH_SHM_INFO || command == PECM30_SPEECH_USIP_INFO;

    g_assert_cmpint (descriptor, ==, fixture.descriptor);
    fixture.ioctls++;
    if (command == PECM30_SPEECH_CALL_INFO && fixture.release_probe_pending) {
        fixture.release_probe_pending = FALSE;
        if (fixture.release_probe_unavailable) {
            errno = EBUSY;
            return -1;
        }
    }
    if (command == PECM30_SPEECH_CALL_INFO && fixture.claim_probe_pending) {
        fixture.claim_probe_pending = FALSE;
        if (fixture.claim_probe_unavailable) {
            errno = EBUSY;
            return -1;
        }
    }
    if (!inspect)
        fixture.mutations++;
    if (command == PECM30_SPEECH_CALL_RELEASE && fixture.release_busy) {
        fixture.release_busy = FALSE;
        fixture.release_probe_pending = TRUE;
        if (fixture.release_replaces_node)
            fixture.replaced = TRUE;
        if (fixture.release_changes_owner)
            fixture.valid = FALSE;
        errno = EBUSY;
        return -1;
    }
    if (fixture.ioctl_error) {
        errno = fixture.ioctl_error;
        return -1;
    }
    if (command == PECM30_SPEECH_CALL_CLAIM &&
        (fixture.claim_busy || (fixture.enforce_prepare && !fixture.alive_published))) {
        if (fixture.claim_busy)
            fixture.claim_busy--;
        fixture.claim_probe_pending = TRUE;
        if (fixture.claim_replaces_node)
            fixture.replaced = TRUE;
        if (fixture.claim_changes_then_busy) {
            fixture.call_flags = PECM30_SPEECH_CALL_MANAGED;
            fixture.claim_timeout_ms = 3000;
        }
        errno = EBUSY;
        return -1;
    }
    if (command == PECM30_SPEECH_CALL_INFO || command == PECM30_SPEECH_CALL_CLAIM ||
        command == PECM30_SPEECH_CALL_CANCEL || command == PECM30_SPEECH_CALL_RESET ||
        command == PECM30_SPEECH_CALL_RELEASE) {
        struct pecm30_speech_call_request *request = value;

        g_assert_cmpuint (request->version, ==, 1);
        g_assert_cmpuint (request->flags | request->phase | request->pending_id | request->last_ack_id, ==, 0);
        g_assert_cmpuint (request->last_ack_param16 | request->last_ack_param32 | request->reserved[0] | request->reserved[1], ==, 0);
        if (command == PECM30_SPEECH_CALL_INFO) {
            g_assert_cmpuint (request->epoch | request->generation | request->timeout_ms, ==, 0);
            fixture.query_calls++;
            request->call_id = fixture.call_id;
            request->transaction_id = fixture.transaction_id;
        } else {
            g_assert_cmpuint (request->epoch, ==, 3);
            g_assert_cmpuint (request->generation, ==, 9);
            fixture.call_flags = PECM30_SPEECH_CALL_MANAGED;
            if (command == PECM30_SPEECH_CALL_CLAIM)
                fixture.claim_timeout_ms = request->timeout_ms;
            if (command != PECM30_SPEECH_CALL_CLAIM)
                g_assert_cmpuint (request->timeout_ms, ==, 0);
        }
        request->epoch = 3;
        request->generation = fixture.corrupt_receipt ? 10 : 9;
        request->flags = fixture.call_flags;
        request->phase = fixture.phase;
        request->timeout_ms = fixture.claim_timeout_ms;
        if (command == PECM30_SPEECH_CALL_RELEASE) {
            request->flags |= PECM30_SPEECH_CALL_RELEASED;
            if (fixture.publish_release)
                fixture.publish_release ();
            switch (fixture.release_corruption) {
            case 1: request->flags &= ~PECM30_SPEECH_CALL_RELEASED; break;
            case 2: request->flags &= ~PECM30_SPEECH_CALL_MANAGED; break;
            case 3: request->flags |= PECM30_SPEECH_CALL_PARAMETERS_STAGED; break;
            case 4: request->flags |= 1U << 7; break;
            case 5: request->phase = PECM30_SPEECH_CALL_ACTIVE; break;
            case 6: request->pending_id = 0x2f21; break;
            case 7: request->call_id++; break;
            case 8: request->transaction_id++; break;
            case 9: request->timeout_ms = 99; break;
            case 10: request->timeout_ms = 30001; break;
            case 11: request->reserved[0] = 1; break;
            case 12: request->reserved[1] = 1; break;
            case 13: request->epoch++; break;
            case 14: request->version++; break;
            case 15: request->flags |= PECM30_SPEECH_CALL_LAST_ASYNC; break;
            }
            if (fixture.release_changes_owner)
                fixture.valid = FALSE;
            if (fixture.release_replaces_node)
                fixture.replaced = TRUE;
        }
        if (command == PECM30_SPEECH_CALL_INFO && fixture.observation_changes && fixture.query_calls % 2 == 0)
            request->transaction_id++;
        return 0;
    }
    if (command == PECM30_SPEECH_USIP_STAGE) {
        struct pecm30_speech_stage_request *request = value;
        const guint8 *blob = (const guint8 *)(uintptr_t) request->data;

        g_assert_cmpuint (request->version, ==, 1);
        g_assert_cmpuint (request->flags | request->next_index | request->output_device | request->reserved, ==, 0);
        g_assert_cmpuint (request->epoch, ==, 3);
        g_assert_cmpuint (request->generation, ==, 9);
        g_assert_cmpuint (request->call_id, ==, 1);
        g_assert_cmpuint (request->transaction_id, ==, 4);
        g_assert_cmpuint (request->length, ==, 49152);
        g_assert_cmpuint (request->write_index, ==, fixture.cursor);
        request->flags = 31;
        request->write_index = fixture.cursor;
        request->next_index = (fixture.cursor + request->length) % PECM30_SPEECH_USIP_PARAM_SIZE;
        request->output_device = blob[3084];
        fixture.cursor = request->next_index;
        return 0;
    }
    {
        struct pecm30_speech_shm_request *request = value;

        g_assert_cmpuint (request->version, ==, 1);
        g_assert_cmpuint (request->flags | request->next_index | request->reserved[0] | request->reserved[1], ==, 0);
        if (inspect) {
            g_assert_cmpuint (request->epoch | request->generation | request->length | request->write_index, ==, 0);
            g_assert_cmpuint (request->data, ==, 0);
        } else {
            g_assert_cmpuint (request->epoch, ==, 3);
            g_assert_cmpuint (request->generation, ==, 9);
            g_assert_cmpuint (request->header_version, ==, 0xaa55);
            g_assert_cmpuint (request->modem_version, ==, 0x3000);
        }
        if (command == PECM30_SPEECH_SHM_INIT)
            fixture.memory_flags = 3;
        else if (command == PECM30_SPEECH_USIP_INIT)
            fixture.memory_flags = 19;
        else if (command == PECM30_SPEECH_USIP_PARAMS) {
            g_assert_cmpuint (request->length, ==, 49152);
            g_assert_cmpuint (request->data, !=, 0);
            g_assert_cmpuint (request->write_index, ==, fixture.cursor);
            fixture.memory_flags = 23;
            request->next_index = (fixture.cursor + request->length) % PECM30_SPEECH_USIP_PARAM_SIZE;
            fixture.cursor = request->next_index;
        } else
            g_assert_true (inspect);
        request->epoch = 3;
        request->generation = fixture.corrupt_receipt ? 10 : 9;
        request->flags = fixture.memory_flags;
        if (command == PECM30_SPEECH_USIP_INFO)
            request->write_index = fixture.cursor;
        request->header_version = 0xaa55;
        request->modem_version = 0x3000;
        return 0;
    }
}

static gboolean
test_validate (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    g_assert_cmpstr (scope->binding, ==, "transport-physical-test");
    if (!fixture.valid) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "Fixture physical provider changed");
        return FALSE;
    }
    return TRUE;
}

static void
drain_context (GMainContext *context)
{
    while (g_main_context_iteration (context, FALSE)) {}
}

static void
received_packet (Pecm30SpeechTransport *transport, GBytes *bytes, gpointer user_data)
{
    gsize length;
    const guint8 *packet = g_bytes_get_data (bytes, &length);
    struct pecm30_speech_message message;

    g_assert_cmpint (pecm30_speech_decode_md (packet, length, &message), ==, 0);
    fixture.packets++;
    fixture.packet_thread = g_thread_self ();
    if (fixture.close_on_packet)
        pecm30_speech_transport_close (transport);
}

static void
received_fault (Pecm30SpeechTransport *transport, GError *error, gpointer user_data)
{
    fixture.faults++;
}

static Pecm30SpeechTransport *
new_transport (GObject *owner)
{
    Pecm30SpeechScope scope = {.binding = "transport-physical-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    g_autoptr(GError) error = NULL;
    Pecm30SpeechTransport *transport;

    memset (&fixture, 0, sizeof (fixture));
    fixture.valid = TRUE;
    fixture.descriptor = -1;
    fixture.memory_flags = 1;
    g_assert_cmpint (socketpair (AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, fixture.sockets), ==, 0);
    transport = pecm30_speech_transport_new (owner, &scope, test_validate, &error);
    g_assert_nonnull (transport);
    g_assert_no_error (error);
    g_signal_connect (transport, "packet", G_CALLBACK (received_packet), NULL);
    g_signal_connect (transport, "fault", G_CALLBACK (received_fault), NULL);
    return transport;
}

static void
fixture_finish (Pecm30SpeechTransport *transport)
{
    g_object_unref (transport);
    drain_context (NULL);
    g_assert_cmpint (fixture.descriptor, ==, -1);
    close (fixture.sockets[0]);
    if (fixture.sockets[1] >= 0)
        close (fixture.sockets[1]);
}

static gboolean
snapshot_flag (Pecm30SpeechTransport *transport, const gchar *name)
{
    g_autoptr(GVariant) status = pecm30_speech_transport_snapshot (transport);
    gboolean result;

    g_assert_true (g_variant_lookup (status, name, "b", &result));
    return result;
}

static void
send_done (GObject *transport, GAsyncResult *result, gpointer data)
{
    SendResult *operation = data;

    operation->done = TRUE;
    operation->accepted = pecm30_speech_transport_send_finish (PECM30_SPEECH_TRANSPORT (transport), result, &operation->error);
}

static struct pecm30_speech_message
mailbox (void)
{
    return (struct pecm30_speech_message){.buffer_type = PECM30_SPEECH_MAILBOX, .message_id = PECM30_SPEECH_MD_ALIVE_ACK};
}

static void
peer_packet (void)
{
    const guint8 packet[16] = {255, 255, 255, 255, 0, 0, 0x20, 0xaf, 4};

    g_assert_cmpint (write (fixture.sockets[1], packet, sizeof (packet)), ==, sizeof (packet));
}

static void
test_default_passive_and_permission_denial (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;

    g_assert_false (snapshot_flag (transport, "attempted"));
    g_assert_cmpuint (fixture.opens + fixture.ioctls + fixture.writes, ==, 0);
    fixture.open_error = EPERM;
    g_assert_false (pecm30_speech_transport_open (transport, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PERMISSION_DENIED);
    g_assert_cmpuint (fixture.ioctls + fixture.writes, ==, 0);
    g_assert_true (snapshot_flag (transport, "normal-release-supported"));
    g_assert_false (snapshot_flag (transport, "normal-release-receipt"));
    g_assert_false (snapshot_flag (transport, "audio-hardware-quiet-proved"));
    fixture_finish (transport);
}

static void
test_open_rejects_wrong_node_and_bad_scope_receipts (void)
{
    for (guint fault = 0; fault < 3; fault++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;

        fixture.wrong_kind = fault == 0;
        fixture.replaced = fault == 1;
        fixture.corrupt_receipt = fault == 2;
        g_assert_false (pecm30_speech_transport_open (transport, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.mutations + fixture.writes, ==, 0);
        g_assert_cmpuint (fixture.closes, ==, 1);
        fixture_finish (transport);
    }
}

static void
test_real_poll_and_record_framing_do_not_auto_ack (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_start_receiver (transport, &error));
    peer_packet ();
    drain_context (NULL);
    g_assert_cmpuint (fixture.packets, ==, 1);
    g_assert_cmpuint (fixture.writes + fixture.mutations, ==, 0);
    g_assert_false (snapshot_flag (transport, "modem-acceptance-proved"));
    fixture_finish (transport);
}

static void
test_enqueue_success_is_not_modem_ack_and_eagain_is_not_replayed_after_success (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    SendResult sent = {0};
    struct pecm30_speech_message message = mailbox ();
    guint8 packet[32];

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    fixture.retry_once = TRUE;
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
    drain_context (NULL);
    g_assert_true (sent.done && sent.accepted);
    g_assert_no_error (sent.error);
    g_assert_cmpuint (fixture.writes, ==, 2);
    g_assert_cmpint (read (fixture.sockets[1], packet, sizeof (packet)), ==, 16);
    g_assert_cmpuint (packet[6], ==, 0xa0);
    g_assert_cmpuint (packet[7], ==, 0x2f);
    g_assert_cmpint (read (fixture.sockets[1], packet, sizeof (packet)), ==, -1);
    g_assert_cmpint (errno, ==, EAGAIN);
    g_assert_false (snapshot_flag (transport, "modem-acceptance-proved"));
    fixture_finish (transport);
}

static void
test_partial_or_scope_changed_acceptance_faults_without_replay (void)
{
    for (guint fault = 0; fault < 2; fault++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        SendResult sent = {0}, retry = {0};
        struct pecm30_speech_message message = mailbox ();

        g_assert_true (pecm30_speech_transport_open (transport, &error));
        fixture.partial = !fault;
        fixture.change_after_write = fault;
        pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
        drain_context (NULL);
        g_assert_true (sent.done);
        g_assert_nonnull (sent.error);
        g_clear_error (&sent.error);
        g_assert_true (snapshot_flag (transport, "uncertain"));
        pecm30_speech_transport_send (transport, &message, NULL, send_done, &retry);
        drain_context (NULL);
        g_assert_error (retry.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        g_clear_error (&retry.error);
        g_assert_cmpuint (fixture.writes, ==, 1);
        g_assert_cmpuint (fixture.faults, ==, 1);
        fixture_finish (transport);
    }
}

static void
test_cancellation_before_and_after_kernel_acceptance_differ (void)
{
    for (guint after = 0; after < 2; after++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GCancellable) cancellable = g_cancellable_new ();
        g_autoptr(GError) error = NULL;
        SendResult sent = {0};
        struct pecm30_speech_message message = mailbox ();

        g_assert_true (pecm30_speech_transport_open (transport, &error));
        pecm30_speech_transport_send (transport, &message, cancellable, send_done, &sent);
        if (after) {
            g_main_context_iteration (NULL, FALSE);
            g_assert_cmpuint (fixture.writes, ==, 1);
        }
        g_cancellable_cancel (cancellable);
        drain_context (NULL);
        g_assert_true (sent.done);
        if (after) {
            g_assert_true (sent.accepted);
            g_assert_no_error (sent.error);
        } else {
            g_assert_error (sent.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
            g_clear_error (&sent.error);
            g_assert_cmpuint (fixture.writes, ==, 0);
        }
        fixture_finish (transport);
    }
}

static void
test_live_deadline_and_close_complete_pending_send_once (void)
{
    for (guint closed = 0; closed < 2; closed++) {
        gint expected = closed ? (gint) G_IO_ERROR_CLOSED : (gint) G_IO_ERROR_TIMED_OUT;
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        SendResult sent = {0};
        struct pecm30_speech_message message = mailbox ();

        g_assert_true (pecm30_speech_transport_open (transport, &error));
        pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
        if (closed)
            pecm30_speech_transport_close (transport);
        else
            g_source_set_ready_time (transport->deadline, 0);
        drain_context (NULL);
        g_assert_true (sent.done);
        g_assert_error (sent.error, G_IO_ERROR, expected);
        g_clear_error (&sent.error);
        g_assert_cmpuint (fixture.writes, ==, 0);
        g_assert_false (snapshot_flag (transport, "enqueue-pending"));
        fixture_finish (transport);
    }
}

static void
test_malformed_records_and_owner_loss_never_deliver_old_packets (void)
{
    for (guint fault = 0; fault < 4; fault++) {
        GObject *owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        guint8 corrupt[16] = {0};

        g_assert_true (pecm30_speech_transport_open (transport, &error));
        g_assert_true (pecm30_speech_transport_start_receiver (transport, &error));
        if (!fault)
            g_assert_cmpint (write (fixture.sockets[1], corrupt, sizeof (corrupt)), ==, sizeof (corrupt));
        else {
            if (fault == 1)
                g_clear_object (&owner);
            else if (fault == 2)
                fixture.replaced = TRUE;
            else
                fixture.change_after_read = TRUE;
            peer_packet ();
        }
        drain_context (NULL);
        g_assert_cmpuint (fixture.packets, ==, 0);
        g_assert_cmpuint (fixture.faults, ==, 1);
        g_assert_false (snapshot_flag (transport, "receiving"));
        g_clear_object (&owner);
        fixture_finish (transport);
    }
}

static void
test_ioctl_adapters_use_exact_scope_tokens_blob_and_output_only_stage_profile (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_shm_request receipt;
    struct pecm30_speech_call_request call;
    struct pecm30_speech_stage_request stage;
    gchar *blob = NULL;
    gsize length;
    g_autoptr(GBytes) parameters = NULL;

    g_assert_true (g_file_get_contents (g_getenv ("PECM30_SPEECH_TEST_BLOB"), &blob, &length, &error));
    g_assert_cmpuint (length, ==, 49152);
    parameters = g_bytes_new_take (blob, length);
    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_initialize (transport, FALSE, &receipt, &error));
    g_assert_cmpuint (receipt.flags, ==, 3);
    g_assert_true (pecm30_speech_transport_initialize (transport, TRUE, &receipt, &error));
    g_assert_cmpuint (receipt.flags, ==, 19);
    g_assert_true (pecm30_speech_transport_claim (transport, 3000, &call, &error));
    g_assert_true (pecm30_speech_transport_copy_parameters (transport, parameters, 0, &receipt, &error));
    g_assert_cmpuint (receipt.flags, ==, 23);
    g_assert_true (pecm30_speech_transport_stage (transport, parameters, 1, 4, 49152, 2, &stage, &error));
    g_assert_cmpuint (stage.output_device, ==, 2);
    g_assert_cmpuint (stage.next_index, ==, 98304);
    g_assert_true (pecm30_speech_transport_cancel (transport, 1, 4, &call, &error));
    g_assert_true (pecm30_speech_transport_reset (transport, 1, 4, &call, &error));
    g_assert_cmpuint (fixture.mutations, ==, 7);
    g_assert_cmpuint (fixture.writes, ==, 0);
    g_assert_no_error (error);
    fixture_finish (transport);
}

static void
test_busy_query_and_observation_race_leave_outputs_untouched (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    Pecm30SpeechTransportInfo info, original;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    memset (&info, 0x5a, sizeof (info));
    original = info;
    fixture.ioctl_error = EBUSY;
    g_assert_false (pecm30_speech_transport_inspect (transport, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&error);
    g_assert_cmpmem (&info, sizeof (info), &original, sizeof (original));
    fixture.ioctl_error = 0;
    fixture.observation_changes = TRUE;
    g_assert_false (pecm30_speech_transport_inspect (transport, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&error);
    g_assert_cmpmem (&info, sizeof (info), &original, sizeof (original));
    fixture.observation_changes = FALSE;
    g_assert_true (pecm30_speech_transport_inspect (transport, &info, &error));
    fixture_finish (transport);
}

static void
test_mutation_error_is_not_retried_or_reported_as_quiet (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_call_request receipt, original;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    memset (&receipt, 0x5a, sizeof (receipt));
    original = receipt;
    fixture.ioctl_error = EFAULT;
    g_assert_false (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
    g_clear_error (&error);
    g_assert_cmpmem (&receipt, sizeof (receipt), &original, sizeof (original));
    g_assert_true (snapshot_flag (transport, "uncertain"));
    g_assert_false (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.mutations, ==, 1);
    fixture_finish (transport);
}

static void
test_private_context_receive_budget_and_close_from_handler (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GMainContext) context = g_main_context_new ();
    g_autoptr(GError) error = NULL;
    Pecm30SpeechTransport *transport;

    g_main_context_push_thread_default (context);
    transport = new_transport (owner);
    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_start_receiver (transport, &error));
    for (guint packet = 0; packet < 10; packet++)
        peer_packet ();
    drain_context (NULL);
    g_assert_cmpuint (fixture.packets, ==, 0);
    g_main_context_iteration (context, FALSE);
    g_assert_cmpuint (fixture.packets, ==, SPEECH_RECEIVE_BUDGET);
    fixture.close_on_packet = TRUE;
    drain_context (context);
    g_assert_cmpuint (fixture.packets, ==, 9);
    g_assert_true (fixture.packet_thread == g_thread_self ());
    g_main_context_pop_thread_default (context);
    fixture_finish (transport);
}

static void
test_actual_socket_backpressure_serializes_send_and_ioctl (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    SendResult sent = {0}, second = {0};
    struct pecm30_speech_message message = mailbox ();
    struct pecm30_speech_call_request call;
    guint8 filler[1024] = {0};

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    while (write (fixture.sockets[0], filler, sizeof (filler)) > 0) {}
    g_assert_cmpint (errno, ==, EAGAIN);
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &second);
    g_assert_false (pecm30_speech_transport_claim (transport, 3000, &call, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&error);
    drain_context (NULL);
    g_assert_false (sent.done);
    g_assert_error (second.error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&second.error);
    g_assert_cmpuint (fixture.writes + fixture.mutations, ==, 0);
    while (read (fixture.sockets[1], filler, sizeof (filler)) > 0) {}
    g_assert_cmpint (errno, ==, EAGAIN);
    drain_context (NULL);
    g_assert_true (sent.accepted);
    g_assert_cmpuint (fixture.writes, ==, 1);
    fixture_finish (transport);
}

static gpointer
cancel_from_worker (gpointer data)
{
    g_cancellable_cancel (data);
    return NULL;
}

static void
test_worker_cancellation_completes_only_on_owner_context (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GCancellable) cancellable = g_cancellable_new ();
    g_autoptr(GError) error = NULL;
    SendResult sent = {0};
    struct pecm30_speech_message message = mailbox ();
    GThread *worker;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    pecm30_speech_transport_send (transport, &message, cancellable, send_done, &sent);
    worker = g_thread_new ("cancel-speech-enqueue", cancel_from_worker, cancellable);
    g_thread_join (worker);
    g_assert_false (sent.done);
    g_assert_cmpuint (fixture.writes, ==, 0);
    drain_context (NULL);
    g_assert_error (sent.error, G_IO_ERROR, G_IO_ERROR_CANCELLED);
    g_clear_error (&sent.error);
    g_assert_cmpuint (fixture.writes, ==, 0);
    fixture_finish (transport);
}

static void
test_fault_completion_survives_last_external_reference (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    gpointer weak_transport = transport;
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_message message = mailbox ();

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    fixture.partial = TRUE;
    g_object_add_weak_pointer (G_OBJECT (transport), &weak_transport);
    pecm30_speech_transport_send (transport, &message, NULL, NULL, NULL);
    g_object_unref (transport);
    g_assert_nonnull (weak_transport);
    drain_context (NULL);
    g_assert_null (weak_transport);
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_assert_cmpuint (fixture.closes, ==, 1);
    close (fixture.sockets[0]);
    close (fixture.sockets[1]);
}

static void
test_peer_hangup_retires_receiver_without_treating_eof_as_a_record (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_start_receiver (transport, &error));
    close (fixture.sockets[1]);
    fixture.sockets[1] = -1;
    drain_context (NULL);
    g_assert_cmpuint (fixture.packets, ==, 0);
    g_assert_cmpuint (fixture.faults, ==, 1);
    g_assert_false (snapshot_flag (transport, "receiving"));
    fixture_finish (transport);
}

static void
test_local_input_rejections_have_no_mutating_ioctl_or_enqueue (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_call_request call;
    struct pecm30_speech_shm_request memory;
    struct pecm30_speech_stage_request stage;
    guint8 blob[49152] = {0};
    g_autoptr(GBytes) parameters = g_bytes_new (blob, sizeof (blob));

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_false (pecm30_speech_transport_claim (transport, 99, &call, &error));
    g_clear_error (&error);
    g_assert_false (pecm30_speech_transport_copy_parameters (transport, parameters, PECM30_SPEECH_USIP_PARAM_SIZE, &memory, &error));
    g_clear_error (&error);
    g_assert_false (pecm30_speech_transport_stage (transport, parameters, 1, 4, 0, 2, &stage, &error));
    g_clear_error (&error);
    g_assert_cmpuint (fixture.writes + fixture.mutations, ==, 0);
    g_assert_false (snapshot_flag (transport, "attempted"));
    fixture_finish (transport);
}

static void
drop_transport_on_fault (Pecm30SpeechTransport *self, GError *error, gpointer data)
{
    Pecm30SpeechTransport **transport = data;

    g_clear_object (transport);
}

static void
test_failed_open_survives_owner_releasing_transport_in_fault_signal (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    gpointer weak_transport = transport;
    g_autoptr(GError) error = NULL;

    fixture.corrupt_receipt = TRUE;
    g_object_add_weak_pointer (G_OBJECT (transport), &weak_transport);
    g_signal_connect (transport, "fault", G_CALLBACK (drop_transport_on_fault), &transport);
    g_assert_false (pecm30_speech_transport_open (transport, &error));
    g_assert_nonnull (error);
    g_assert_null (transport);
    g_assert_null (weak_transport);
    g_assert_cmpuint (fixture.closes, ==, 1);
    close (fixture.sockets[0]);
    close (fixture.sockets[1]);
}

static void
test_send_completion_uses_original_context_after_thread_default_changes (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GMainContext) context = g_main_context_new ();
    g_autoptr(GError) error = NULL;
    Pecm30SpeechTransport *transport;
    SendResult sent = {0};
    struct pecm30_speech_message message = mailbox ();

    g_main_context_push_thread_default (context);
    transport = new_transport (owner);
    g_main_context_pop_thread_default (context);
    g_assert_true (pecm30_speech_transport_open (transport, &error));
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
    drain_context (NULL);
    g_assert_false (sent.done);
    g_assert_cmpuint (fixture.writes, ==, 0);
    drain_context (context);
    g_assert_true (sent.done && sent.accepted);
    g_assert_no_error (sent.error);
    fixture_finish (transport);
}

static void
test_claim_busy_needs_fresh_unclaimed_kernel_evidence_before_retry (void)
{
    for (guint changed = 0; changed < 4; changed++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        struct pecm30_speech_call_request receipt;

        g_assert_true (pecm30_speech_transport_open (transport, &error));
        fixture.claim_busy = 1;
        fixture.claim_changes_then_busy = changed == 1;
        fixture.claim_probe_unavailable = changed == 2;
        fixture.claim_replaces_node = changed == 3;
        g_assert_false (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
        g_clear_error (&error);
        g_assert_cmpuint (fixture.faults, ==, changed ? 1 : 0);
        if (!changed) {
            g_assert_true (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
            g_assert_no_error (error);
        } else {
            g_assert_false (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
            g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        }
        fixture_finish (transport);
    }
}

static void
test_explicit_terminal_release_clears_receiver_and_close_does_not_invent_uncertainty (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_call_request receipt;
    Pecm30SpeechTransportInfo info;
    struct pecm30_speech_message message = mailbox ();
    SendResult sent = {0};
    guint mutations;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_start_receiver (transport, &error));
    g_assert_true (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
    g_assert_true (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
    g_assert_cmpuint (receipt.call_id, ==, 1);
    g_assert_cmpuint (receipt.transaction_id, ==, 4);
    g_assert_cmpuint (receipt.flags, ==, PECM30_SPEECH_CALL_MANAGED | PECM30_SPEECH_CALL_RELEASED);
    g_assert_cmpint (transport->mode, ==, TRANSPORT_RELEASED);
    g_assert_true (snapshot_flag (transport, "normal-release-receipt"));
    g_assert_false (snapshot_flag (transport, "receiving"));
    g_assert_false (snapshot_flag (transport, "uncertain"));
    g_assert_false (snapshot_flag (transport, "audio-hardware-quiet-proved"));
    g_assert_false (snapshot_flag (transport, "same-generation-reopen-supported"));
    mutations = fixture.mutations;
    g_assert_false (pecm30_speech_transport_inspect (transport, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&error);
    g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&error);
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
    drain_context (NULL);
    g_assert_error (sent.error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_clear_error (&sent.error);
    g_assert_cmpuint (fixture.mutations, ==, mutations);
    g_assert_cmpuint (fixture.writes, ==, 0);
    pecm30_speech_transport_close (transport);
    pecm30_speech_transport_close (transport);
    g_assert_false (snapshot_flag (transport, "uncertain"));
    g_assert_true (snapshot_flag (transport, "normal-release-receipt"));
    g_assert_cmpuint (fixture.closes, ==, 1);
    g_assert_cmpuint (fixture.faults, ==, 0);
    fixture_finish (transport);
}

static void
test_release_never_cancels_a_pending_enqueue_or_accepts_no_receipt (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_call_request receipt;
    struct pecm30_speech_message message = mailbox ();
    SendResult sent = {0};

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_false (pecm30_speech_transport_release (transport, 0, 0, NULL, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    g_clear_error (&error);
    pecm30_speech_transport_send (transport, &message, NULL, send_done, &sent);
    g_assert_false (pecm30_speech_transport_release (transport, 0, 0, &receipt, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&error);
    g_assert_cmpuint (fixture.mutations, ==, 0);
    g_assert_true (snapshot_flag (transport, "enqueue-pending"));
    g_assert_false (snapshot_flag (transport, "normal-release-receipt"));
    drain_context (NULL);
    g_assert_true (sent.done && sent.accepted);
    fixture_finish (transport);
}

static void
test_release_errors_and_old_kernel_are_never_retried_or_treated_as_quiet (void)
{
    const int errors[] = {EBUSY, ESTALE, EFAULT, EPERM, ENOTTY, ENODEV, EIO};

    for (guint scenario = 0; scenario < G_N_ELEMENTS (errors); scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        struct pecm30_speech_call_request receipt, original;

        memset (&receipt, 0xa5, sizeof (receipt));
        original = receipt;
        g_assert_true (pecm30_speech_transport_open (transport, &error));
        fixture.ioctl_error = errors[scenario];
        g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
        g_assert_nonnull (error);
        g_clear_error (&error);
        g_assert_cmpmem (&receipt, sizeof (receipt), &original, sizeof (original));
        g_assert_true (snapshot_flag (transport, "uncertain"));
        g_assert_false (snapshot_flag (transport, "normal-release-receipt"));
        g_assert_cmpuint (fixture.faults, ==, 1);
        fixture.ioctl_error = 0;
        g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        g_assert_cmpuint (fixture.mutations, ==, 1);
        fixture_finish (transport);
    }
}

static void
test_release_checks_all_receipt_fields_and_provider_after_kernel_acceptance (void)
{
    for (guint scenario = 0; scenario < 18; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        struct pecm30_speech_call_request receipt, original;

        memset (&receipt, 0xa5, sizeof (receipt));
        original = receipt;
        g_assert_true (pecm30_speech_transport_open (transport, &error));
        fixture.claim_timeout_ms = 3000;
        fixture.corrupt_receipt = !scenario;
        fixture.release_corruption = scenario <= 15 ? scenario : 0;
        fixture.release_changes_owner = scenario == 16;
        fixture.release_replaces_node = scenario == 17;
        g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
        g_assert_nonnull (error);
        g_assert_cmpmem (&receipt, sizeof (receipt), &original, sizeof (original));
        g_assert_true (snapshot_flag (transport, "uncertain"));
        g_assert_false (snapshot_flag (transport, "normal-release-receipt"));
        g_assert_cmpuint (fixture.faults, ==, 1);
        g_assert_cmpuint (fixture.mutations, ==, 1);
        fixture_finish (transport);
    }
}

static void
test_release_receipt_does_not_hide_descriptor_close_failure (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    Pecm30SpeechTransport *transport = new_transport (owner);
    g_autoptr(GError) error = NULL;
    struct pecm30_speech_call_request receipt;

    g_assert_true (pecm30_speech_transport_open (transport, &error));
    g_assert_true (pecm30_speech_transport_claim (transport, 3000, &receipt, &error));
    g_assert_true (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
    fixture.close_error = EINTR;
    pecm30_speech_transport_close (transport);
    g_assert_true (snapshot_flag (transport, "normal-release-receipt"));
    g_assert_true (snapshot_flag (transport, "uncertain"));
    g_assert_false (snapshot_flag (transport, "audio-hardware-quiet-proved"));
    g_assert_cmpuint (fixture.closes, ==, 1);
    fixture_finish (transport);
}

static void
test_release_busy_is_retryable_only_after_fresh_same_idle_owner_evidence (void)
{
    for (guint scenario = 0; scenario < 8; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        Pecm30SpeechTransport *transport = new_transport (owner);
        g_autoptr(GError) error = NULL;
        struct pecm30_speech_call_request receipt, original;

        memset (&receipt, 0xa5, sizeof (receipt));
        original = receipt;
        g_assert_true (pecm30_speech_transport_open (transport, &error));
        fixture.call_flags = PECM30_SPEECH_CALL_MANAGED;
        fixture.claim_timeout_ms = 3000;
        fixture.call_id = scenario == 1 ? 2 : 1;
        fixture.transaction_id = scenario == 2 ? 5 : 4;
        fixture.phase = scenario == 3 ? PECM30_SPEECH_CALL_ACTIVE : PECM30_SPEECH_CALL_IDLE;
        fixture.release_probe_unavailable = scenario == 4;
        fixture.release_replaces_node = scenario == 5;
        fixture.release_changes_owner = scenario == 6;
        if (scenario == 7)
            fixture.call_flags |= PECM30_SPEECH_CALL_PARAMETERS_STAGED;
        fixture.release_busy = TRUE;
        g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
        g_clear_error (&error);
        g_assert_cmpmem (&receipt, sizeof (receipt), &original, sizeof (original));
        g_assert_false (snapshot_flag (transport, "normal-release-receipt"));
        g_assert_false (snapshot_flag (transport, "audio-hardware-quiet-proved"));
        g_assert_cmpuint (fixture.faults, ==, scenario ? 1 : 0);
        if (!scenario) {
            g_assert_false (snapshot_flag (transport, "uncertain"));
            g_assert_true (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
            g_assert_true (snapshot_flag (transport, "normal-release-receipt"));
        } else {
            g_assert_true (snapshot_flag (transport, "uncertain"));
            g_assert_false (pecm30_speech_transport_release (transport, 1, 4, &receipt, &error));
            g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
        }
        fixture_finish (transport);
    }
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech-transport/passive-permission", test_default_passive_and_permission_denial);
    g_test_add_func ("/speech-transport/open-identity-scope", test_open_rejects_wrong_node_and_bad_scope_receipts);
    g_test_add_func ("/speech-transport/poll-no-auto-ack", test_real_poll_and_record_framing_do_not_auto_ack);
    g_test_add_func ("/speech-transport/enqueue-not-ack", test_enqueue_success_is_not_modem_ack_and_eagain_is_not_replayed_after_success);
    g_test_add_func ("/speech-transport/partial-no-replay", test_partial_or_scope_changed_acceptance_faults_without_replay);
    g_test_add_func ("/speech-transport/cancel-boundary", test_cancellation_before_and_after_kernel_acceptance_differ);
    g_test_add_func ("/speech-transport/deadline-close", test_live_deadline_and_close_complete_pending_send_once);
    g_test_add_func ("/speech-transport/invalid-owner-loss", test_malformed_records_and_owner_loss_never_deliver_old_packets);
    g_test_add_func ("/speech-transport/ioctl-encoding", test_ioctl_adapters_use_exact_scope_tokens_blob_and_output_only_stage_profile);
    g_test_add_func ("/speech-transport/query-race", test_busy_query_and_observation_race_leave_outputs_untouched);
    g_test_add_func ("/speech-transport/mutation-uncertain", test_mutation_error_is_not_retried_or_reported_as_quiet);
    g_test_add_func ("/speech-transport/private-context-budget", test_private_context_receive_budget_and_close_from_handler);
    g_test_add_func ("/speech-transport/socket-backpressure", test_actual_socket_backpressure_serializes_send_and_ioctl);
    g_test_add_func ("/speech-transport/worker-cancel", test_worker_cancellation_completes_only_on_owner_context);
    g_test_add_func ("/speech-transport/last-reference-fault", test_fault_completion_survives_last_external_reference);
    g_test_add_func ("/speech-transport/peer-hangup", test_peer_hangup_retires_receiver_without_treating_eof_as_a_record);
    g_test_add_func ("/speech-transport/local-input-rejections", test_local_input_rejections_have_no_mutating_ioctl_or_enqueue);
    g_test_add_func ("/speech-transport/open-fault-lifetime", test_failed_open_survives_owner_releasing_transport_in_fault_signal);
    g_test_add_func ("/speech-transport/original-completion-context", test_send_completion_uses_original_context_after_thread_default_changes);
    g_test_add_func ("/speech-transport/claim-busy-evidence", test_claim_busy_needs_fresh_unclaimed_kernel_evidence_before_retry);
    g_test_add_func ("/speech-transport/terminal-release", test_explicit_terminal_release_clears_receiver_and_close_does_not_invent_uncertainty);
    g_test_add_func ("/speech-transport/release-pending", test_release_never_cancels_a_pending_enqueue_or_accepts_no_receipt);
    g_test_add_func ("/speech-transport/release-error", test_release_errors_and_old_kernel_are_never_retried_or_treated_as_quiet);
    g_test_add_func ("/speech-transport/release-receipt", test_release_checks_all_receipt_fields_and_provider_after_kernel_acceptance);
    g_test_add_func ("/speech-transport/release-close-failure", test_release_receipt_does_not_hide_descriptor_close_failure);
    g_test_add_func ("/speech-transport/release-busy-evidence", test_release_busy_is_retryable_only_after_fresh_same_idle_owner_evidence);
    return g_test_run ();
}
