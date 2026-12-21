#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <gio/gio.h>
#include <linux/capability.h>
#include <linux/fs.h>
#include <stdarg.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include "pecm30-speech-platform.h"

static guint block_queries;
static gint writable_nv = -1, wrong_size = -1, alias_nv = -1;
static gchar *catalog_hash;
static GDBusConnection *connection;
static guint binding_calls, binding_drift_at;

static gint
nv_path_index (const gchar *path)
{
    const gchar *names[] = {"nvram", "nvdata", "nvcfg", "protect1", "protect2"};
    const gchar *prefix = "/dev/disk/by-partlabel/";

    if (!g_str_has_prefix (path, prefix))
        return -1;
    for (guint index = 0; index < G_N_ELEMENTS (names); index++)
        if (!g_strcmp0 (path + strlen (prefix), names[index]))
            return index;
    return -1;
}

static gint
nv_fd_index (int descriptor)
{
    gchar path[64], target[4096];
    ssize_t length;

    g_snprintf (path, sizeof (path), "/proc/self/fd/%d", descriptor);
    length = readlink (path, target, sizeof (target) - 1);
    if (length < 0)
        return -1;
    target[length] = 0;
    return nv_path_index (target);
}

static void
block_metadata (struct stat *metadata, gint index)
{
    if (index >= 0) {
        metadata->st_mode = (metadata->st_mode & 07777) | S_IFBLK;
        metadata->st_rdev = makedev (179, index == alias_nv ? 1 : index + 1);
    }
}

static int
fixture_fstat (int descriptor, struct stat *metadata)
{
    int result = fstat (descriptor, metadata);

    if (!result)
        block_metadata (metadata, nv_fd_index (descriptor));
    return result;
}

static int
fixture_stat (const char *path, struct stat *metadata)
{
    int result = stat (path, metadata);

    if (!result)
        block_metadata (metadata, nv_path_index (path));
    return result;
}

static int
fixture_ioctl (int descriptor, unsigned long operation, ...)
{
    const guint64 sizes[] = {67108864, 67108864, 33554432, 8388608, 8388608};
    gint index = nv_fd_index (descriptor);
    gpointer result;
    va_list arguments;

    g_assert_cmpint (index, >=, 0);
    g_assert_cmpint (fcntl (descriptor, F_GETFL) & O_ACCMODE, ==, O_RDONLY);
    va_start (arguments, operation);
    result = va_arg (arguments, gpointer);
    va_end (arguments);
    block_queries++;
    if (operation == BLKROGET)
        *(int *) result = index != writable_nv;
    else if (operation == BLKGETSIZE64)
        *(guint64 *) result = sizes[index] + (index == wrong_size);
    else
        g_error ("Product attempted an unexpected NV ioctl instead of a readonly query");
    return 0;
}

#define fstat(...) fixture_fstat (__VA_ARGS__)
#define stat(...) fixture_stat (__VA_ARGS__)
#define ioctl(...) fixture_ioctl (__VA_ARGS__)
#include "pecm30-speech-platform.c"
#undef fstat
#undef stat
#undef ioctl

typedef GObject MMBaseModem;
typedef GObject MMIfaceModemVoice;
typedef GObject MMPort;
typedef GObject MMCallAudioFormat;
#define MM_IFACE_MODEM_VOICE(owner) G_OBJECT (owner)
#define MM_BASE_MODEM(owner) G_OBJECT (owner)
#define MM_BASE_MODEM_CONNECTION "base-modem-connection"

static gchar *
pecm30_ims_control_binding_load (GError **error)
{
    struct stat loader, owner;
    gchar *generation = NULL;
    gsize length;

    if (++binding_calls == binding_drift_at)
        g_assert_true (g_file_set_contents ("/sys/module/pecm30_md_loader/parameters/speech_epoch", "6", -1, NULL));
    g_assert_cmpint (stat ("/sys/module/pecm30_md_loader", &loader), ==, 0);
    g_assert_cmpint (stat ("/sys/module/pecm30_md_resource_owner", &owner), ==, 0);
    g_assert_true (g_file_get_contents ("/sys/module/pecm30_md_resource_owner/parameters/generation", &generation, &length, NULL));
    g_strchomp (generation);
    {
        gchar *binding = g_strdup_printf ("12345678-1234-4234-8234-123456789abc:PECM30TEST000001:%" G_GUINT64_FORMAT ":%" G_GUINT64_FORMAT ":%s",
            (guint64) owner.st_ino, (guint64) loader.st_ino, generation);

        g_free (generation);
        return binding;
    }
}

#include "mm-speech-actual.inc"
#include "mm-speech-platform-actual.inc"

void fixture_idle_begin (void (*released) (void));
void fixture_idle_end (void);

typedef struct { GObject parent; } FixtureModem;
typedef struct { GObjectClass parent; } FixtureModemClass;
G_DEFINE_TYPE (FixtureModem, fixture_modem, G_TYPE_OBJECT)

static void
modem_get_property (GObject *object, guint identifier, GValue *value, GParamSpec *property)
{
    g_value_set_object (value, connection);
}

static void
modem_dispose (GObject *object)
{
    pecm30_mm_speech_platform_dispose (object);
    pecm30_mm_speech_dispose (object);
    G_OBJECT_CLASS (fixture_modem_parent_class)->dispose (object);
}

static void
fixture_modem_class_init (FixtureModemClass *klass)
{
    GObjectClass *object = G_OBJECT_CLASS (klass);

    object->get_property = modem_get_property;
    object->dispose = modem_dispose;
    g_object_class_install_property (object, 1, g_param_spec_object (MM_BASE_MODEM_CONNECTION, "connection", "fixture connection",
        G_TYPE_DBUS_CONNECTION, G_PARAM_READABLE | G_PARAM_STATIC_STRINGS));
}

static void fixture_modem_init (FixtureModem *self) {}

static void
write_file (const gchar *path, const gchar *text, mode_t mode)
{
    g_autoptr(GError) error = NULL;

    g_assert_true (g_file_set_contents (path, text, -1, &error));
    g_assert_no_error (error);
    g_assert_cmpint (chmod (path, mode), ==, 0);
}

static void
configure (gboolean enabled)
{
    g_autofree gchar *text = enabled ? g_strdup_printf (
        "[speech]\nschema=1\nenabled=true\npolicy=fixed-profile-bringup\ncatalog-sha256=%s\n"
        "sample-rate=16000\noutput-device=1\nvolume=0\noperation-timeout-ms=15000\nack-timeout-ms=3000\n", catalog_hash) :
        g_strdup ("[speech]\nschema=1\nenabled=false\n");

    write_file (PECM30_SPEECH_CONFIG, text, 0600);
}

static void
provider_reset (void)
{
    const struct {const gchar *name, *value;} loader[] = {
        {"speech_epoch", "5"}, {"resource_generation", "7"}, {"speech_client", "N"},
        {"speech_port", "Y"}, {"speech_online", "Y"}, {"speech_released", "N"}, {"speech_fault", "0"},
        {"md_exceptions", "0"}, {"md_src_error", "0"}, {"ccism_hs2_seen", "Y"}, {"svc_irq_active", "Y"}, {"fs_write_inplace", "0"},
    };
    const struct {const gchar *name, *value;} owner[] = {
        {"generation", "7"}, {"available", "Y"}, {"pinned", "Y"}, {"client_ready", "Y"},
        {"release_attempted", "N"}, {"last_error", "0"}, {"fault_events", "0"},
    };

    writable_nv = wrong_size = alias_nv = -1;
    binding_calls = binding_drift_at = 0;
    for (guint index = 0; index < G_N_ELEMENTS (loader); index++) {
        g_autofree gchar *path = g_build_filename ("/sys/module/pecm30_md_loader/parameters", loader[index].name, NULL);

        write_file (path, loader[index].value, 0644);
    }
    for (guint index = 0; index < G_N_ELEMENTS (owner); index++) {
        g_autofree gchar *path = g_build_filename ("/sys/module/pecm30_md_resource_owner/parameters", owner[index].name, NULL);

        write_file (path, owner[index].value, 0644);
    }
    configure (TRUE);
}

static Pecm30SpeechPlatform *
create (GError **error)
{
    return pecm30_speech_platform_new (connection, pecm30_ims_control_binding_load, error);
}

static void
test_absent_disabled_and_once_only_mm_setup_never_enable_on_hot_file_change (void)
{
    guint before = block_queries;
    g_autoptr(GObject) modem = g_object_new (fixture_modem_get_type (), NULL);
    g_autoptr(Pecm30SpeechPlatform) platform = NULL;
    g_autoptr(GError) error = NULL;
    g_autoptr(GVariant) status = NULL;
    g_autoptr(GVariant) bootstrap = NULL;
    gboolean attached = TRUE;
    const gchar *state = NULL;

    unlink (PECM30_SPEECH_CONFIG);
    platform = pecm30_speech_platform_new (NULL, NULL, &error);
    g_assert_no_error (error);
    g_assert_false (pecm30_speech_platform_enabled (platform));
    pecm30_mm_speech_setup (modem);
    pecm30_mm_speech_platform_setup (modem);
    configure (TRUE);
    pecm30_mm_speech_platform_setup (modem);
    status = pecm30_mm_speech_snapshot (modem);
    g_assert_true (g_variant_lookup (status, "backend-attached", "b", &attached));
    g_assert_false (attached);
    bootstrap = g_variant_lookup_value (status, "cold-platform", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (bootstrap, "state", "&s", &state));
    g_assert_cmpstr (state, ==, "passive");
    configure (FALSE);
    g_clear_object (&platform);
    platform = create (&error);
    g_assert_no_error (error);
    g_assert_false (pecm30_speech_platform_enabled (platform));
    g_assert_cmpuint (block_queries, ==, before);
}

static void
test_real_factory_scope_pool_and_real_mm_binding_without_start (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GObject) modem = g_object_new (fixture_modem_get_type (), NULL);
    g_autoptr(GVariant) status = NULL, bootstrap = NULL;
    Pecm30SpeechPlatform *platform;
    gboolean attached = FALSE;
    const gchar *state = NULL;

    provider_reset ();
    pecm30_mm_speech_setup (modem);
    pecm30_mm_speech_platform_setup (modem);
    status = pecm30_mm_speech_snapshot (modem);
    bootstrap = g_variant_lookup_value (status, "cold-platform", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (bootstrap, "state", "&s", &state));
    if (g_strcmp0 (state, "bound")) {
        const gchar *failure = NULL;

        g_variant_lookup (bootstrap, "failure", "&s", &failure);
        g_test_message ("Factory failure: %s", failure ? failure : "missing diagnostic");
    }
    g_assert_cmpstr (state, ==, "bound");
    g_assert_true (g_variant_lookup (status, "backend-attached", "b", &attached));
    g_assert_true (attached);
    platform = g_object_get_data (modem, "pecm30-speech-platform");
    g_assert_nonnull (platform);
    g_assert_cmpuint (platform->scope.epoch, ==, 5);
    g_assert_cmpuint (platform->scope.generation, ==, 7);
    g_assert_true (pecm30_speech_platform_get_ops ()->validate (platform, &platform->scope, &error));
    g_assert_no_error (error);
    g_assert_false (g_file_test (PECM30_SPEECH_JOURNAL "/intent", G_FILE_TEST_EXISTS));
    g_assert_false (g_file_test (PECM30_MEDIA_GATE_DIRECTORY "/blocked", G_FILE_TEST_EXISTS));
    g_assert_false (g_file_test ("/dev/ccci_aud", G_FILE_TEST_EXISTS));
    g_assert_false (pecm30_speech_platform_retire (platform, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_clear_error (&error);
    g_assert_false (platform->retired);
}

static void
publish_release (void)
{
    write_file ("/sys/module/pecm30_md_loader/parameters/speech_released", "Y", 0644);
}

static void
test_cold_rate_requires_handset_policy_before_binding (void)
{
    const struct {const gchar *policy; guint rate, output;} rejected[] = {
        {"fixed-profile-cold-idle", 16000, 1}, {"fixed-profile-cold-idle", 48000, 1},
        {"handset-nonbt-cold-idle", 8000, 1}, {"handset-nonbt-cold-idle", 16000, 2},
        {"handset-nonbt-cold-idle", 32000, 4}, {"handset-nonbt-cold-idle", 16000, 8},
        {"handset-nonbt-cold-idle", 48000, 3}, {"handset-nonbt-cold-idle", 48000, 16},
        {"handset-wired-cold-idle", 48000, 2}, {"handset-wired-cold-idle", 16000, 1},
    };

    for (guint index = 0; index < G_N_ELEMENTS (rejected); index++) {
        g_autoptr(GError) error = NULL;
        g_autofree gchar *text = g_strdup_printf (
            "[speech]\nschema=1\nenabled=true\npolicy=%s\ncatalog-sha256=%s\n"
            "sample-rate=%u\noutput-device=%u\nvolume=0\noperation-timeout-ms=2000\nack-timeout-ms=3000\n",
            rejected[index].policy, catalog_hash, rejected[index].rate, rejected[index].output);

        provider_reset ();
        write_file (PECM30_SPEECH_CONFIG, text, 0600);
        g_assert_null (create (&error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PERMISSION_DENIED);
        g_assert_cmpuint (binding_calls, ==, 0);
        g_assert_false (g_file_test (PECM30_SPEECH_JOURNAL "/intent", G_FILE_TEST_EXISTS));
    }
}

static void
test_cold_mm_claim_and_terminal_release_with_real_backend (void)
{
    for (guint variant = 0; variant < 3; variant++) {
        gboolean missing = variant == 2;
        const gchar *requested = variant == 1 ? "handset-wired-cold-idle" : "handset-nonbt-cold-idle";
        g_autoptr(GObject) modem = g_object_new (fixture_modem_get_type (), NULL);
        g_autoptr(GError) error = NULL;
        g_autoptr(GVariant) snapshot = NULL;
        g_autofree gchar *text = g_strdup_printf (
            "[speech]\nschema=1\nenabled=true\npolicy=%s\ncatalog-sha256=%s\n"
            "sample-rate=48000\noutput-device=1\nvolume=0\noperation-timeout-ms=2000\nack-timeout-ms=3000\n", requested, catalog_hash);
        gboolean inhibited = FALSE, retired = FALSE;
        gint64 deadline = g_get_monotonic_time () + 3 * G_TIME_SPAN_SECOND;

        provider_reset ();
        write_file ("/sys/module/pecm30_md_loader/parameters/speech_epoch", "3", 0644);
        write_file ("/sys/module/pecm30_md_loader/parameters/resource_generation", "9", 0644);
        write_file ("/sys/module/pecm30_md_resource_owner/parameters/generation", "9", 0644);
        write_file (PECM30_SPEECH_CONFIG, text, 0600);
        fixture_idle_begin (missing ? NULL : publish_release);
        pecm30_mm_speech_setup (modem);
        pecm30_mm_speech_platform_setup (modem);
        snapshot = pecm30_mm_speech_snapshot (modem);
        g_assert_true (g_variant_lookup (snapshot, "start-inhibited", "b", &inhibited) && inhibited);
        g_assert_true (g_variant_lookup (snapshot, "backend-attached", "b", &inhibited) && inhibited);
        while (g_object_get_data (modem, "pecm30-speech-claim-guard") && g_get_monotonic_time () < deadline) {
            while (g_main_context_iteration (NULL, FALSE)) {}
            g_usleep (1000);
        }
        g_clear_pointer (&snapshot, g_variant_unref);
        snapshot = pecm30_mm_speech_snapshot (modem);
        if (g_object_get_data (modem, "pecm30-speech-claim-guard")) {
            g_autofree gchar *detail = g_variant_print (snapshot, TRUE);
            g_test_message ("Cold claim failed: %s", detail);
        }
        g_assert_true (g_variant_lookup (snapshot, "start-inhibited", "b", &inhibited) && !inhibited);
        {
            g_autoptr(GVariant) cold = g_variant_lookup_value (snapshot, "cold-platform", G_VARIANT_TYPE_VARDICT);
            g_autoptr(GVariant) profile = g_variant_lookup_value (cold, "configured-profile", G_VARIANT_TYPE_VARDICT);
            const gchar *policy = NULL;
            gboolean negotiated = TRUE;
            guint rate, output, volume;

            g_assert_true (g_variant_lookup (cold, "negotiated-profile", "b", &negotiated) && !negotiated);
            g_assert_true (g_variant_lookup (profile, "policy", "&s", &policy));
            g_assert_cmpstr (policy, ==, requested);
            g_assert_true (g_variant_lookup (profile, "modem-pcm-hz", "u", &rate) && rate == 48000);
            g_assert_true (g_variant_lookup (profile, "output-device", "u", &output) && output == 1);
            g_assert_true (g_variant_lookup (profile, "volume", "u", &volume) && volume == 0);
        }
        g_assert_true (g_file_test (PECM30_SPEECH_JOURNAL "/intent", G_FILE_TEST_EXISTS));
        g_assert_false (g_file_test (PECM30_MEDIA_GATE_DIRECTORY "/blocked", G_FILE_TEST_EXISTS));
        g_assert_true (pecm30_speech_lifecycle_begin_shutdown (modem, &error));
        g_assert_cmpint (pecm30_mm_speech_retire (modem, &error), ==, !missing);
        g_assert_cmpint (!!error, ==, missing);
        g_clear_error (&error);
        g_clear_pointer (&snapshot, g_variant_unref);
        snapshot = pecm30_mm_speech_snapshot (modem);
        g_assert_true (g_variant_lookup (snapshot, "channel-retired", "b", &retired));
        g_assert_cmpint (retired, ==, !missing);
        g_assert_cmpint (g_file_test (PECM30_SPEECH_JOURNAL "/intent", G_FILE_TEST_EXISTS), ==, missing);
        if (!missing) {
            g_assert_true (pecm30_mm_speech_retire (modem, &error));
            g_assert_no_error (error);
            writable_nv = 0;
            g_assert_false (pecm30_mm_speech_retire (modem, &error));
            g_assert_nonnull (error);
        }
        pecm30_mm_speech_platform_dispose (modem);
        pecm30_mm_speech_dispose (modem);
        g_clear_object (&modem);
        fixture_idle_end ();
    }
}

static void
test_nv_and_scope_changes_are_not_repaired_or_adopted (void)
{
    for (guint variant = 0; variant < 8; variant++) {
        g_autoptr(Pecm30SpeechPlatform) platform = NULL;
        g_autoptr(GError) error = NULL;

        provider_reset ();
        platform = create (&error);
        g_assert_no_error (error);
        g_assert_nonnull (platform);
        if (variant < 5)
            writable_nv = variant;
        else if (variant == 5)
            write_file ("/sys/module/pecm30_md_loader/parameters/speech_epoch", "6", 0644);
        else if (variant == 6)
            write_file ("/sys/module/pecm30_md_resource_owner/parameters/generation", "8", 0644);
        else
            write_file ("/sys/module/pecm30_md_loader/parameters/fs_write_inplace", "1", 0644);
        g_assert_false (pecm30_speech_platform_get_ops ()->validate (platform, &platform->scope, &error));
        g_assert_nonnull (error);
    }
}

static void
test_initial_nv_health_and_incarnation_fail_closed (void)
{
    const struct {const gchar *path, *value;} faults[] = {
        {"speech_client", "Y"}, {"speech_epoch", "0"}, {"speech_epoch", "05"},
        {"speech_released", "Y"}, {"speech_fault", "-5"}, {"md_exceptions", "1"},
        {"md_src_error", "-5"}, {"speech_online", "N"}, {"resource_generation", "8"},
        {"fs_write_inplace", "1"},
    };

    for (guint variant = 0; variant < G_N_ELEMENTS (faults) + 3; variant++) {
        g_autoptr(Pecm30SpeechPlatform) platform = NULL;
        g_autoptr(GError) error = NULL;

        provider_reset ();
        if (variant < G_N_ELEMENTS (faults)) {
            g_autofree gchar *path = g_build_filename ("/sys/module/pecm30_md_loader/parameters", faults[variant].path, NULL);

            write_file (path, faults[variant].value, 0644);
        } else if (variant == G_N_ELEMENTS (faults))
            writable_nv = 2;
        else if (variant == G_N_ELEMENTS (faults) + 1)
            wrong_size = 2;
        else
            alias_nv = 4;
        platform = create (&error);
        g_assert_null (platform);
        g_assert_nonnull (error);
    }
}

static void
test_config_policy_and_stale_journal_are_rejected_before_binding (void)
{
    for (guint variant = 0; variant < 10; variant++) {
        g_autoptr(Pecm30SpeechPlatform) platform = NULL;
        g_autoptr(GError) error = NULL;
        g_autofree gchar *helper = g_build_filename (g_get_tmp_dir (), "helper", NULL);
        g_autofree gchar *blob_path = g_build_filename (g_get_tmp_dir (), "pool", "normal-volume0.bin", NULL);
        g_autofree gchar *blob = NULL;
        gsize blob_size = 0;

        provider_reset ();
        if (!variant)
            chmod (PECM30_SPEECH_CONFIG, 0644);
        else if (variant == 1)
            write_file (PECM30_SPEECH_CONFIG, "[speech]\nschema=1\nenabled=true\n", 0600);
        else if (variant == 2)
            write_file (PECM30_SPEECH_JOURNAL "/intent", "preserved", 0600);
        else if (variant == 3)
            write_file (PECM30_SPEECH_JOURNAL "/intent.next", "preserved", 0600);
        else if (variant == 4)
            chmod (PECM30_SPEECH_JOURNAL, 0750);
        else if (variant == 5)
            g_assert_cmpint (mkfifo (PECM30_SPEECH_JOURNAL "/owner.lock", 0600), ==, 0);
        else if (variant == 6)
            write_file (PECM30_SPEECH_CONFIG, "[speech]\nschema=1\nenabled=false\nenabled=false\n", 0600);
        else if (variant == 7)
            g_assert_cmpint (chmod (helper, 0600), ==, 0);
        else if (variant == 8) {
            g_assert_true (g_file_get_contents (blob_path, &blob, &blob_size, NULL));
            write_file (blob_path, "bad", 0600);
        } else {
            gchar *original = catalog_hash;

            catalog_hash = g_strnfill (64, '0');
            configure (TRUE);
            g_free (catalog_hash);
            catalog_hash = original;
        }
        platform = create (&error);
        g_assert_null (platform);
        g_assert_nonnull (error);
        unlink (PECM30_SPEECH_JOURNAL "/intent");
        unlink (PECM30_SPEECH_JOURNAL "/intent.next");
        unlink (PECM30_SPEECH_JOURNAL "/owner.lock");
        chmod (PECM30_SPEECH_JOURNAL, 0700);
        g_assert_cmpint (chmod (helper, 0755), ==, 0);
        if (blob)
            g_assert_true (g_file_set_contents (blob_path, blob, blob_size, NULL));
    }
}

static void
test_live_loss_of_required_capability_is_not_a_valid_scope (void)
{
    struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
    struct __user_cap_data_struct data[2] = {{0}};
    g_autoptr(Pecm30SpeechPlatform) platform = NULL;
    g_autoptr(GError) error = NULL;

    provider_reset ();
    platform = create (&error);
    g_assert_no_error (error);
    g_assert_cmpint (syscall (SYS_capget, &header, data), ==, 0);
    data[0].effective &= ~(1U << CAP_SYS_RAWIO);
    g_assert_cmpint (syscall (SYS_capset, &header, data), ==, 0);
    g_assert_false (pecm30_speech_platform_get_ops ()->validate (platform, &platform->scope, &error));
    g_assert_nonnull (error);
    data[0].effective = PECM30_SPEECH_CAPABILITIES;
    g_assert_cmpint (syscall (SYS_capset, &header, data), ==, 0);
}

static void
test_last_binding_validation_and_failed_bootstrap_are_once_only (void)
{
    g_autoptr(GObject) modem = g_object_new (fixture_modem_get_type (), NULL);
    g_autoptr(GVariant) status = NULL, bootstrap = NULL;
    const gchar *state = NULL;
    gboolean attached = TRUE;

    provider_reset ();
    binding_drift_at = 3;
    pecm30_mm_speech_setup (modem);
    pecm30_mm_speech_platform_setup (modem);
    status = pecm30_mm_speech_snapshot (modem);
    bootstrap = g_variant_lookup_value (status, "cold-platform", G_VARIANT_TYPE_VARDICT);
    g_assert_true (g_variant_lookup (bootstrap, "state", "&s", &state));
    g_assert_cmpstr (state, ==, "failed");
    provider_reset ();
    pecm30_mm_speech_platform_setup (modem);
    g_clear_pointer (&status, g_variant_unref);
    status = pecm30_mm_speech_snapshot (modem);
    g_assert_true (g_variant_lookup (status, "backend-attached", "b", &attached));
    g_assert_false (attached);
    g_assert_false (g_file_test (PECM30_SPEECH_JOURNAL "/intent", G_FILE_TEST_EXISTS));
}

static void
contract_privileges (void)
{
    struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
    struct __user_cap_data_struct data[2] = {{0}};

    g_assert_false (platform_capabilities (NULL));
    g_assert_cmpint (prctl (PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), ==, 0);
    g_assert_cmpint (prctl (PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0), ==, 0);
    for (guint capability = 0; capability < 64; capability++) {
        if (capability < 32 && (PECM30_SPEECH_CAPABILITIES & (1U << capability)))
            continue;
        if (prctl (PR_CAPBSET_DROP, capability, 0, 0, 0) < 0)
            g_assert_cmpint (errno, ==, EINVAL);
    }
    data[0].effective = data[0].permitted = PECM30_SPEECH_CAPABILITIES;
    g_assert_cmpint (syscall (SYS_capset, &header, data), ==, 0);
    g_assert_true (platform_capabilities (NULL));
    g_assert_cmpint (prctl (PR_SET_DUMPABLE, 1, 0, 0, 0), ==, 0);
}

int
main (int count, char **arguments)
{
    GTestDBus *bus;
    g_autoptr(GError) error = NULL;
    int result;

    g_test_init (&count, &arguments, NULL);
    catalog_hash = g_strdup (g_getenv ("PECM30_TEST_CATALOG_SHA256"));
    contract_privileges ();
    bus = g_test_dbus_new (G_TEST_DBUS_NONE);
    g_test_dbus_up (bus);
    connection = g_dbus_connection_new_for_address_sync (g_test_dbus_get_bus_address (bus),
        G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT | G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION, NULL, NULL, &error);
    g_assert_no_error (error);
    g_test_add_func ("/speech-platform/passive-once-only", test_absent_disabled_and_once_only_mm_setup_never_enable_on_hot_file_change);
    g_test_add_func ("/speech-platform/real-factory-mm-bind", test_real_factory_scope_pool_and_real_mm_binding_without_start);
    g_test_add_func ("/speech-platform/nv-scope-drift", test_nv_and_scope_changes_are_not_repaired_or_adopted);
    g_test_add_func ("/speech-platform/initial-physical-faults", test_initial_nv_health_and_incarnation_fail_closed);
    g_test_add_func ("/speech-platform/config-and-stale-journal", test_config_policy_and_stale_journal_are_rejected_before_binding);
    g_test_add_func ("/speech-platform/handset-rate", test_cold_rate_requires_handset_policy_before_binding);
    g_test_add_func ("/speech-platform/live-capability-loss", test_live_loss_of_required_capability_is_not_a_valid_scope);
    g_test_add_func ("/speech-platform/final-validation-no-retry", test_last_binding_validation_and_failed_bootstrap_are_once_only);
    g_test_add_func ("/speech-platform/auto-idle-and-release-readback", test_cold_mm_claim_and_terminal_release_with_real_backend);
    result = g_test_run ();
    g_dbus_connection_close_sync (connection, NULL, NULL);
    g_clear_object (&connection);
    g_test_dbus_down (bus);
    g_object_unref (bus);
    g_free (catalog_hash);
    return result;
}
