#include <alsa/asoundlib.h>
#include <gio/gio.h>
#include <errno.h>
#include "pecm30-speech-pcm.h"

static struct {
    GObject *owner;
    snd_pcm_t *streams[2];
    GString *events;
    gboolean valid, missing, duplicate, wrong_capture, plugin, wrong_open_identity, wrong_card;
    gboolean wrong_rate, wrong_threshold, lose_on_start, lose_on_close;
    gboolean invalid_availability, lose_during_availability;
    int busy_device;
    gboolean wakeup[2];
    int status_override[2];
    int info_device, info_stream, last_status;
    gboolean info_open;
    const gchar *fail_stage;
    int fail_direction;
    guint control_opens, control_closes, opens, closes, configurations, starts, validations;
    guint jack_bits, jack_reads;
} fixture;

static int test_ctl_open (snd_ctl_t **control, const char *name, int mode, snd_config_t *configuration);
static int test_ctl_close (snd_ctl_t *control);
static snd_ctl_type_t test_ctl_type (snd_ctl_t *control);
static int test_card_info (snd_ctl_t *control, snd_ctl_card_info_t *info);
static const char *test_card_id (const snd_ctl_card_info_t *info);
static int test_card_number (const snd_ctl_card_info_t *info);
static int test_next_device (snd_ctl_t *control, int *device);
static int test_ctl_pcm_info (snd_ctl_t *control, snd_pcm_info_t *info);
static const char *test_info_id (const snd_pcm_info_t *info);
static int test_info_card (const snd_pcm_info_t *info);
static unsigned int test_info_device (const snd_pcm_info_t *info);
static unsigned int test_info_subdevices (const snd_pcm_info_t *info);
static unsigned int test_info_available (const snd_pcm_info_t *info);
static int test_pcm_open (snd_pcm_t **stream, const char *name, snd_pcm_stream_t direction, int mode, snd_config_t *configuration);
static int test_pcm_close (snd_pcm_t *stream);
static snd_pcm_type_t test_pcm_type (snd_pcm_t *stream);
static int test_pcm_info (snd_pcm_t *stream, snd_pcm_info_t *info);
static int test_hardware (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters);
static int test_set_wakeup (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters, unsigned int value);
static int test_get_wakeup (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters, unsigned int *value);
static int test_get_rate (const snd_pcm_hw_params_t *parameters, unsigned int *rate, int *direction);
static int test_get_threshold (const snd_pcm_sw_params_t *parameters, snd_pcm_uframes_t *threshold);
static int test_start (snd_pcm_t *stream);
static int test_drop (snd_pcm_t *stream);
static int test_hw_free (snd_pcm_t *stream);
static int test_status (snd_pcm_t *stream, snd_pcm_status_t *status);
static snd_pcm_state_t test_status_state (const snd_pcm_status_t *status);

static int test_jack_info (snd_ctl_t *control, snd_ctl_elem_info_t *info)
{
    snd_ctl_elem_id_t *id;
    snd_ctl_elem_id_alloca (&id);
    snd_ctl_elem_info_get_id (info, id);
    g_assert_cmpint (snd_ctl_elem_id_get_interface (id), ==, SND_CTL_ELEM_IFACE_CARD);
    if (!g_strcmp0 (snd_ctl_elem_id_get_name (id), "Headphone Jack"))
        snd_ctl_elem_id_set_numid (id, 81);
    else {
        g_assert_cmpstr (snd_ctl_elem_id_get_name (id), ==, "Headset Mic Jack");
        snd_ctl_elem_id_set_numid (id, 98);
    }
    snd_ctl_elem_info_set_id (info, id);
    return fixture.jack_bits == 17 ? -ENOENT : 0;
}

static int test_jack_read (snd_ctl_t *control, snd_ctl_elem_value_t *value)
{
    guint bit = snd_ctl_elem_value_get_numid (value) == 81 ? 1 : 2;
    fixture.jack_reads++;
    snd_ctl_elem_value_set_boolean (value, 0, !!(fixture.jack_bits & bit) ^
        (fixture.jack_reads == 4 && fixture.jack_bits == 5));
    return fixture.jack_bits == 9 ? -EIO : 0;
}

#define snd_ctl_elem_info test_jack_info
#define snd_ctl_elem_info_get_count(info) 1
#define snd_ctl_elem_info_get_type(info) SND_CTL_ELEM_TYPE_BOOLEAN
#define snd_ctl_elem_info_is_readable(info) 1
#define snd_ctl_elem_info_is_writable(info) (fixture.jack_bits == 33)
#define snd_ctl_elem_info_is_inactive(info) 0
#define snd_ctl_elem_read test_jack_read
#define snd_ctl_open_lconf test_ctl_open
#define snd_ctl_close test_ctl_close
#define snd_ctl_type test_ctl_type
#define snd_ctl_card_info test_card_info
#define snd_ctl_card_info_get_id test_card_id
#define snd_ctl_card_info_get_card test_card_number
#define snd_ctl_pcm_next_device test_next_device
#define snd_ctl_pcm_info test_ctl_pcm_info
#define snd_pcm_info_get_id test_info_id
#define snd_pcm_info_get_card test_info_card
#define snd_pcm_info_get_device test_info_device
#define snd_pcm_info_get_subdevices_count test_info_subdevices
#define snd_pcm_info_get_subdevices_avail test_info_available
#define snd_pcm_open_lconf test_pcm_open
#define snd_pcm_close test_pcm_close
#define snd_pcm_type test_pcm_type
#define snd_pcm_info test_pcm_info
#define snd_pcm_hw_params test_hardware
#define snd_pcm_hw_params_set_period_wakeup test_set_wakeup
#define snd_pcm_hw_params_get_period_wakeup test_get_wakeup
#define snd_pcm_hw_params_get_rate test_get_rate
#define snd_pcm_sw_params_get_stop_threshold test_get_threshold
#define snd_pcm_start test_start
#define snd_pcm_drop test_drop
#define snd_pcm_hw_free test_hw_free
#define snd_pcm_status test_status
#define snd_pcm_status_get_state test_status_state
#include "pecm30-speech-pcm.c"
#undef snd_ctl_open_lconf
#undef snd_ctl_close
#undef snd_ctl_type
#undef snd_ctl_card_info
#undef snd_ctl_card_info_get_id
#undef snd_ctl_card_info_get_card
#undef snd_ctl_pcm_next_device
#undef snd_ctl_pcm_info
#undef snd_pcm_info_get_id
#undef snd_pcm_info_get_card
#undef snd_pcm_info_get_device
#undef snd_pcm_info_get_subdevices_count
#undef snd_pcm_info_get_subdevices_avail
#undef snd_pcm_open_lconf
#undef snd_pcm_close
#undef snd_pcm_type
#undef snd_pcm_info
#undef snd_pcm_hw_params
#undef snd_pcm_hw_params_set_period_wakeup
#undef snd_pcm_hw_params_get_period_wakeup
#undef snd_pcm_hw_params_get_rate
#undef snd_pcm_sw_params_get_stop_threshold
#undef snd_pcm_start
#undef snd_pcm_drop
#undef snd_pcm_hw_free
#undef snd_pcm_status
#undef snd_pcm_status_get_state

static int
stream_direction (snd_pcm_t *stream)
{
    if (fixture.streams[0] == stream)
        return 0;
    g_assert_true (fixture.streams[1] == stream);
    return 1;
}

static gboolean
fails (const char *stage, int direction)
{
    return !g_strcmp0 (fixture.fail_stage, stage) && fixture.fail_direction == direction;
}

static void
config_string (snd_config_t *configuration, const char *key, const char *expected)
{
    snd_config_t *entry;
    const char *value;

    g_assert_cmpint (snd_config_search (configuration, key, &entry), ==, 0);
    g_assert_cmpint (snd_config_get_string (entry, &value), ==, 0);
    g_assert_cmpstr (value, ==, expected);
}

static int
test_ctl_open (snd_ctl_t **control, const char *name, int mode, snd_config_t *configuration)
{
    g_assert_cmpstr (name, ==, "pecm30");
    g_assert_cmpint (mode, ==, SND_CTL_NONBLOCK);
    config_string (configuration, "ctl.pecm30.type", "hw");
    config_string (configuration, "ctl.pecm30.card", "mt6853mt6359");
    fixture.control_opens++;
    *control = (snd_ctl_t *) &fixture;
    return 0;
}

static int test_ctl_close (snd_ctl_t *control) { fixture.control_closes++; return 0; }
static snd_ctl_type_t test_ctl_type (snd_ctl_t *control) { return SND_CTL_TYPE_HW; }
static int test_card_info (snd_ctl_t *control, snd_ctl_card_info_t *info) { return 0; }
static const char *test_card_id (const snd_ctl_card_info_t *info) { return fixture.wrong_card ? "another-card" : "mt6853mt6359"; }
static int test_card_number (const snd_ctl_card_info_t *info) { return 5; }

static int
test_next_device (snd_ctl_t *control, int *device)
{
    if (*device < 0)
        *device = 2;
    else if (*device == 2)
        *device = 37;
    else if (*device == 37 && fixture.duplicate)
        *device = 38;
    else
        *device = -1;
    return 0;
}

static int
test_ctl_pcm_info (snd_ctl_t *control, snd_pcm_info_t *info)
{
    fixture.info_device = snd_pcm_info_get_device (info);
    fixture.info_stream = snd_pcm_info_get_stream (info);
    fixture.info_open = FALSE;
    return 0;
}

static const char *
test_info_id (const snd_pcm_info_t *info)
{
    if (fixture.missing || fixture.info_device == 2 || (fixture.wrong_capture && fixture.info_stream == 1))
        return "Playback_1 (*)";
    return "Hostless_Speech (*)";
}

static int test_info_card (const snd_pcm_info_t *info) { return 5; }
static unsigned int test_info_device (const snd_pcm_info_t *info) { return fixture.info_device + (fixture.info_open && fixture.wrong_open_identity); }
static unsigned int test_info_subdevices (const snd_pcm_info_t *info) { return 1; }

static unsigned int
test_info_available (const snd_pcm_info_t *info)
{
    if (fixture.lose_during_availability)
        fixture.valid = FALSE;
    if (fixture.invalid_availability)
        return 2;
    if (fixture.info_device == fixture.busy_device ||
        (fixture.info_device == 37 && fixture.streams[fixture.info_stream]))
        return 0;
    return 1;
}

static int
test_pcm_open (snd_pcm_t **stream, const char *name, snd_pcm_stream_t direction, int mode, snd_config_t *configuration)
{
    snd_config_t *entry, *local = NULL;
    long device;
    int result;

    g_assert_cmpstr (name, ==, "pecm30");
    config_string (configuration, "pcm.pecm30.type", "hw");
    config_string (configuration, "pcm.pecm30.card", "mt6853mt6359");
    g_assert_cmpint (snd_config_search (configuration, "pcm.pecm30.device", &entry), ==, 0);
    g_assert_cmpint (snd_config_get_integer (entry, &device), ==, 0);
    g_assert_cmpint (device, ==, 37);
    g_assert_cmpint (mode, ==, SND_PCM_NONBLOCK | SND_PCM_NO_AUTO_RESAMPLE | SND_PCM_NO_AUTO_CHANNELS | SND_PCM_NO_AUTO_FORMAT);
    fixture.opens++;
    if (fails ("open", direction))
        return -EBUSY;
    g_assert_cmpint (snd_config_load_string (&local, "pcm.test_null { type null }", 0), ==, 0);
    result = snd_pcm_open_lconf (stream, "test_null", direction, mode, local);
    snd_config_delete (local);
    fixture.streams[direction] = *stream;
    return result;
}

static int
test_pcm_close (snd_pcm_t *stream)
{
    int direction = stream_direction (stream);
    int result;

    g_string_append_printf (fixture.events, "C%d ", direction);
    fixture.closes++;
    result = snd_pcm_close (stream);
    fixture.streams[direction] = NULL;
    if (fixture.lose_on_close)
        fixture.valid = FALSE;
    return fails ("close", direction) ? -EIO : result;
}

static snd_pcm_type_t test_pcm_type (snd_pcm_t *stream) { return fixture.plugin ? SND_PCM_TYPE_NULL : SND_PCM_TYPE_HW; }

static int
test_pcm_info (snd_pcm_t *stream, snd_pcm_info_t *info)
{
    int result = snd_pcm_info (stream, info);

    fixture.info_device = 37;
    fixture.info_stream = stream_direction (stream);
    fixture.info_open = TRUE;
    return result;
}

static int
test_hardware (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters)
{
    fixture.configurations++;
    return fails ("hardware", stream_direction (stream)) ? -EINVAL : snd_pcm_hw_params (stream, parameters);
}

static int
test_set_wakeup (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters, unsigned int value)
{
    g_assert_cmpuint (value, ==, 0);
    fixture.wakeup[stream_direction (stream)] = TRUE;
    return fails ("wakeup", stream_direction (stream)) ? -EINVAL : 0;
}

static int
test_get_wakeup (snd_pcm_t *stream, snd_pcm_hw_params_t *parameters, unsigned int *value)
{
    *value = !fixture.wakeup[stream_direction (stream)];
    return 0;
}

static int
test_get_rate (const snd_pcm_hw_params_t *parameters, unsigned int *rate, int *direction)
{
    int result = snd_pcm_hw_params_get_rate (parameters, rate, direction);

    if (fixture.wrong_rate)
        (*rate)++;
    return result;
}

static int
test_get_threshold (const snd_pcm_sw_params_t *parameters, snd_pcm_uframes_t *threshold)
{
    int result = snd_pcm_sw_params_get_stop_threshold (parameters, threshold);

    if (fixture.wrong_threshold)
        *threshold = 1;
    return result;
}

static int
test_start (snd_pcm_t *stream)
{
    int direction = stream_direction (stream);
    int result;

    fixture.starts++;
    g_string_append_printf (fixture.events, "S%d ", direction);
    result = fails ("start", direction) ? -EIO : snd_pcm_start (stream);
    if (fixture.lose_on_start)
        fixture.valid = FALSE;
    return result;
}

static int
test_drop (snd_pcm_t *stream)
{
    int direction = stream_direction (stream);

    g_string_append_printf (fixture.events, "D%d ", direction);
    return fails ("drop", direction) ? -EIO : snd_pcm_drop (stream);
}

static int
test_hw_free (snd_pcm_t *stream)
{
    int direction = stream_direction (stream);

    g_string_append_printf (fixture.events, "H%d ", direction);
    return fails ("free", direction) ? -EIO : snd_pcm_hw_free (stream);
}

static int
test_status (snd_pcm_t *stream, snd_pcm_status_t *status)
{
    fixture.last_status = stream_direction (stream);
    return fails ("status", fixture.last_status) ? -EIO : snd_pcm_status (stream, status);
}

static snd_pcm_state_t
test_status_state (const snd_pcm_status_t *status)
{
    int overridden = fixture.status_override[fixture.last_status];

    return overridden >= 0 ? (snd_pcm_state_t) overridden : snd_pcm_status_get_state (status);
}

static gboolean
validate (GObject *owner, const Pecm30SpeechScope *scope, GError **error)
{
    g_assert_true (owner == fixture.owner);
    g_assert_cmpstr (scope->binding, ==, "test-physical-provider");
    g_assert_cmpuint (scope->epoch, ==, 9);
    g_assert_cmpuint (scope->generation, ==, 12);
    fixture.validations++;
    return fixture.valid;
}

static void
reset_fixture (void)
{
    g_assert_null (fixture.streams[0]);
    g_assert_null (fixture.streams[1]);
    g_clear_object (&fixture.owner);
    if (fixture.events)
        g_string_free (fixture.events, TRUE);
    memset (&fixture, 0, sizeof (fixture));
    fixture.owner = g_object_new (G_TYPE_OBJECT, NULL);
    fixture.events = g_string_new (NULL);
    fixture.valid = TRUE;
    fixture.busy_device = -1;
    fixture.status_override[0] = fixture.status_override[1] = -1;
}

static Pecm30SpeechPcm *
new_pcm (guint rate)
{
    Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, 100 };
    GError *error = NULL;
    Pecm30SpeechPcm *self = pecm30_speech_pcm_new (fixture.owner, &scope, rate, validate, &error);

    g_assert_no_error (error);
    g_assert_nonnull (self);
    return self;
}

static void
test_constructor_and_scope (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechPcm) self = NULL;
    Pecm30SpeechScope scope = { "test-physical-provider", 9, 12, 100 };

    reset_fixture ();
    g_assert_null (pecm30_speech_pcm_new (fixture.owner, &scope, 44100, validate, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT);
    g_clear_error (&error);
    self = new_pcm (16000);
    g_assert_cmpuint (fixture.control_opens + fixture.opens + fixture.validations, ==, 0);
    fixture.valid = FALSE;
    g_assert_false (pecm30_speech_pcm_prepare (self, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.control_opens + fixture.opens, ==, 0);
    g_clear_error (&error);
    fixture.valid = TRUE;
    g_assert_false (pecm30_speech_pcm_prepare (self, &error));
}

static void
test_jack_profile (void)
{
    const guint readings[] = {0, 1, 3, 2, 5, 9, 17, 33};
    const guint expected[] = {1, 8, 4, 0, 0, 0, 0, 0};

    for (guint index = 0; index < G_N_ELEMENTS (readings); index++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;
        guint32 output = 2;

        reset_fixture ();
        self = new_pcm (48000);
        fixture.jack_bits = readings[index];
        g_assert_false (pecm30_speech_pcm_jack_output (self, &output, &error));
        g_assert_cmpuint (output, ==, 0);
        g_clear_error (&error);
        g_assert_true (pecm30_speech_pcm_probe (self, NULL, NULL, &error));
        g_assert_cmpint (pecm30_speech_pcm_jack_output (self, &output, &error), ==, expected[index] != 0);
        g_assert_cmpuint (output, ==, expected[index]);
        g_assert_cmpint (error != NULL, ==, !expected[index]);
        g_assert_cmpuint (fixture.control_opens, ==, fixture.control_closes);
        g_assert_cmpuint (fixture.opens + fixture.configurations + fixture.starts, ==, 0);
    }
}

static void
test_read_only_probe_before_reservation (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechPcm) self = NULL;
    int card = -1, device = -1;

    reset_fixture ();
    self = new_pcm (16000);
    g_assert_true (pecm30_speech_pcm_probe (self, &card, &device, &error));
    g_assert_no_error (error);
    g_assert_cmpint (card, ==, 5);
    g_assert_cmpint (device, ==, 37);
    g_assert_cmpuint (fixture.opens + fixture.configurations + fixture.starts, ==, 0);
    g_assert_cmpuint (fixture.control_opens, ==, 1);
    g_assert_cmpuint (fixture.control_closes, ==, 1);
    g_assert_true (pecm30_speech_pcm_prepare (self, &error));
    g_assert_true (pecm30_speech_pcm_stop (self, &error));
    g_clear_pointer (&self, pecm30_speech_pcm_free);
    reset_fixture ();
    self = new_pcm (16000);
    g_assert_true (pecm30_speech_pcm_probe (self, &card, &device, &error));
    fixture.wrong_card = TRUE;
    g_assert_false (pecm30_speech_pcm_prepare (self, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
    g_assert_cmpuint (fixture.opens + fixture.configurations + fixture.starts, ==, 0);
}

static void
test_media_availability_and_owned_hostless_streams (void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(Pecm30SpeechPcm) self = NULL;
    Pecm30SpeechPcmMediaInfo info;

    reset_fixture ();
    self = new_pcm (16000);
    g_assert_false (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.control_opens, ==, 0);
    g_clear_error (&error);
    g_assert_true (pecm30_speech_pcm_probe (self, NULL, NULL, &error));
    g_assert_true (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_cmpuint (info.checked_directions, ==, 4);
    g_assert_cmpuint (info.owned_hostless_directions, ==, 0);
    g_assert_cmpuint (fixture.opens + fixture.configurations, ==, 0);
    fixture.busy_device = 2;
    g_assert_false (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (info.checked_directions, ==, 0);
    g_clear_error (&error);
    fixture.busy_device = -1;
    g_assert_true (pecm30_speech_pcm_prepare (self, &error));
    g_assert_true (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_cmpuint (info.owned_hostless_directions, ==, 2);
    g_assert_true (pecm30_speech_pcm_start (self, &error));
    g_assert_true (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_cmpuint (info.owned_hostless_directions, ==, 2);
    fixture.busy_device = 2;
    g_assert_false (pecm30_speech_pcm_media_idle (self, &info, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_BUSY);
    g_assert_cmpuint (fixture.closes, ==, 0);
    g_clear_error (&error);
    g_assert_true (pecm30_speech_pcm_stop (self, &error));
    g_assert_no_error (error);
}

static void
test_media_availability_rejects_bad_identity_and_stale_busy (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;
        Pecm30SpeechPcmMediaInfo info;
        gint expected_error = scenario == 3 ? G_IO_ERROR_CLOSED : G_IO_ERROR_INVALID_DATA;

        reset_fixture ();
        self = new_pcm (16000);
        g_assert_true (pecm30_speech_pcm_probe (self, NULL, NULL, &error));
        fixture.invalid_availability = scenario == 0;
        fixture.wrong_capture = scenario == 1;
        fixture.duplicate = scenario == 2;
        if (scenario == 3) {
            fixture.busy_device = 2;
            fixture.lose_during_availability = TRUE;
        }
        g_assert_false (pecm30_speech_pcm_media_idle (self, &info, &error));
        g_assert_error (error, G_IO_ERROR, expected_error);
        g_assert_cmpuint (info.checked_directions, ==, 0);
        g_assert_cmpuint (fixture.opens + fixture.configurations, ==, 0);
        g_assert_cmpuint (fixture.control_opens, ==, fixture.control_closes);
    }
}

static void
test_discovery (void)
{
    guint scenario;

    for (scenario = 0; scenario < 4; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;

        reset_fixture ();
        fixture.missing = scenario == 0;
        fixture.duplicate = scenario == 1;
        fixture.wrong_capture = scenario == 2;
        fixture.wrong_card = scenario == 3;
        self = new_pcm (16000);
        g_assert_false (pecm30_speech_pcm_prepare (self, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.opens, ==, 0);
        g_assert_cmpuint (fixture.control_closes, ==, 1);
    }
}

static void
test_null_duplex_and_clean_stop (void)
{
    const guint rates[] = { 8000, 16000, 32000, 48000 };
    guint index;

    for (index = 0; index < G_N_ELEMENTS (rates); index++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;
        Pecm30SpeechPcmInfo info;

        reset_fixture ();
        self = new_pcm (rates[index]);
        g_assert_true (pecm30_speech_pcm_prepare (self, &error));
        g_assert_no_error (error);
        g_assert_cmpuint (fixture.starts, ==, 0);
        g_assert_true (pecm30_speech_pcm_inspect (self, &info, &error));
        g_assert_cmpint (info.card, ==, 5);
        g_assert_cmpint (info.device, ==, 37);
        g_assert_cmpuint (info.rate, ==, rates[index]);
        g_assert_cmpint (info.playback_state, ==, SND_PCM_STATE_PREPARED);
        g_assert_cmpint (info.capture_state, ==, SND_PCM_STATE_PREPARED);
        g_assert_true (pecm30_speech_pcm_start (self, &error));
        g_assert_true (pecm30_speech_pcm_inspect (self, &info, &error));
        g_assert_cmpint (info.playback_state, ==, SND_PCM_STATE_RUNNING);
        g_assert_cmpint (info.capture_state, ==, SND_PCM_STATE_RUNNING);
        g_assert_true (info.playback_open && info.capture_open);
        g_assert_false (info.stop_confirmed);
        g_assert_true (pecm30_speech_pcm_stop (self, &error));
        g_assert_true (pecm30_speech_pcm_stop (self, &error));
        g_assert_true (pecm30_speech_pcm_inspect (self, &info, &error));
        g_assert_true (info.stop_confirmed);
        g_assert_false (info.playback_open || info.capture_open);
        g_assert_cmpstr (fixture.events->str, ==, "S1 S0 D0 H0 C0 D1 H1 C1 ");
        g_assert_cmpuint (fixture.closes, ==, 2);
        g_assert_cmpuint (fixture.control_closes, ==, 1);
        g_assert_false (pecm30_speech_pcm_prepare (self, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    }
}

static void
test_reject_before_hw_params (void)
{
    guint scenario;

    for (scenario = 0; scenario < 2; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;

        reset_fixture ();
        self = new_pcm (16000);
        fixture.plugin = scenario == 0;
        fixture.wrong_open_identity = scenario == 1;
        g_assert_false (pecm30_speech_pcm_prepare (self, &error));
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_DATA);
        g_assert_cmpuint (fixture.configurations + fixture.starts, ==, 0);
        g_assert_cmpuint (fixture.closes, ==, 1);
    }
}

static void
test_partial_preparation (void)
{
    const char *stages[] = { "open", "hardware", "wakeup" };
    guint index;

    for (index = 0; index < G_N_ELEMENTS (stages); index++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;

        reset_fixture ();
        self = new_pcm (16000);
        fixture.fail_stage = stages[index];
        fixture.fail_direction = 1;
        g_assert_false (pecm30_speech_pcm_prepare (self, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.starts, ==, 0);
        g_assert_cmpuint (fixture.closes, ==, index == 0 ? 1 : 2);
        g_assert_cmpuint (fixture.control_closes, ==, 1);
        g_assert_null (fixture.streams[0]);
        g_assert_null (fixture.streams[1]);
        g_clear_error (&error);
        g_assert_false (pecm30_speech_pcm_stop (self, &error));
    }
}

static void
test_partial_start_and_provider_loss (void)
{
    guint scenario;

    for (scenario = 0; scenario < 3; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;

        reset_fixture ();
        self = new_pcm (16000);
        g_assert_true (pecm30_speech_pcm_prepare (self, &error));
        if (scenario == 2)
            fixture.lose_on_start = TRUE;
        else {
            fixture.fail_stage = "start";
            fixture.fail_direction = scenario;
        }
        g_assert_false (pecm30_speech_pcm_start (self, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.starts, ==, scenario == 0 ? 2 : 1);
        g_assert_cmpuint (fixture.closes, ==, 2);
        g_assert_nonnull (strstr (fixture.events->str, "D0 H0 C0 D1 H1 C1"));
        g_clear_error (&error);
        g_assert_false (pecm30_speech_pcm_start (self, &error));
    }
}

static void
test_live_observation (void)
{
    guint scenario;

    for (scenario = 0; scenario < 5; scenario++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;
        Pecm30SpeechPcmInfo info;

        reset_fixture ();
        self = new_pcm (16000);
        g_assert_true (pecm30_speech_pcm_prepare (self, &error));
        g_assert_true (pecm30_speech_pcm_start (self, &error));
        fixture.wrong_rate = scenario == 0;
        fixture.wrong_threshold = scenario == 1;
        fixture.wrong_open_identity = scenario == 2;
        fixture.valid = scenario != 3;
        if (scenario == 4)
            fixture.status_override[1] = SND_PCM_STATE_XRUN;
        memset (&info, 0xff, sizeof (info));
        g_assert_false (pecm30_speech_pcm_inspect (self, &info, &error));
        g_assert_nonnull (error);
        g_assert_false (info.playback_open || info.capture_open || info.stop_confirmed);
        g_assert_cmpuint (fixture.closes, ==, 2);
        g_assert_cmpuint (fixture.starts, ==, 2);
    }
}

static void
test_stop_failures_remain_faulted (void)
{
    const char *stages[] = { "drop", "status", "free", "close", "provider", "provider-after-close" };
    guint index;

    for (index = 0; index < G_N_ELEMENTS (stages); index++) {
        g_autoptr(GError) error = NULL;
        g_autoptr(Pecm30SpeechPcm) self = NULL;
        Pecm30SpeechPcmInfo info;

        reset_fixture ();
        self = new_pcm (16000);
        g_assert_true (pecm30_speech_pcm_prepare (self, &error));
        g_assert_true (pecm30_speech_pcm_start (self, &error));
        fixture.fail_stage = stages[index];
        fixture.fail_direction = 0;
        if (index == 4)
            fixture.valid = FALSE;
        if (index == 5)
            fixture.lose_on_close = TRUE;
        g_assert_false (pecm30_speech_pcm_stop (self, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.closes, ==, 2);
        g_assert_null (fixture.streams[0]);
        g_assert_null (fixture.streams[1]);
        g_clear_error (&error);
        g_assert_false (pecm30_speech_pcm_inspect (self, &info, &error));
        g_assert_false (info.playback_open || info.capture_open || info.stop_confirmed);
        g_clear_error (&error);
        g_assert_false (pecm30_speech_pcm_stop (self, &error));
    }
}

static gpointer
foreign_thread (gpointer data)
{
    g_autoptr(GError) error = NULL;

    g_assert_false (pecm30_speech_pcm_start (data, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_FAILED);
    return NULL;
}

static void
test_context_and_dispose (void)
{
    g_autoptr(GError) error = NULL;
    Pecm30SpeechPcm *self;
    GThread *thread;

    reset_fixture ();
    self = new_pcm (16000);
    g_assert_true (pecm30_speech_pcm_prepare (self, &error));
    thread = g_thread_new ("foreign-pcm", foreign_thread, self);
    g_thread_join (thread);
    g_assert_cmpuint (fixture.starts + fixture.closes, ==, 0);
    g_assert_true (pecm30_speech_pcm_start (self, &error));
    g_clear_object (&fixture.owner);
    g_assert_false (pecm30_speech_pcm_stop (self, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    pecm30_speech_pcm_free (self);
    g_assert_cmpuint (fixture.closes, ==, 2);
    reset_fixture ();
    self = new_pcm (16000);
    g_clear_error (&error);
    g_assert_true (pecm30_speech_pcm_prepare (self, &error));
    g_assert_true (pecm30_speech_pcm_stop (self, &error));
    pecm30_speech_pcm_free (self);
    g_assert_cmpuint (fixture.closes, ==, 2);
}

int
main (int argc, char **argv)
{
    int result;

    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/speech-pcm/constructor-scope", test_constructor_and_scope);
    g_test_add_func ("/speech-pcm/read-only-probe", test_read_only_probe_before_reservation);
    g_test_add_func ("/speech-pcm/jack-profile", test_jack_profile);
    g_test_add_func ("/speech-pcm/media-availability", test_media_availability_and_owned_hostless_streams);
    g_test_add_func ("/speech-pcm/media-invalid-availability", test_media_availability_rejects_bad_identity_and_stale_busy);
    g_test_add_func ("/speech-pcm/discovery", test_discovery);
    g_test_add_func ("/speech-pcm/null-duplex-clean-stop", test_null_duplex_and_clean_stop);
    g_test_add_func ("/speech-pcm/identity-before-parameters", test_reject_before_hw_params);
    g_test_add_func ("/speech-pcm/partial-preparation", test_partial_preparation);
    g_test_add_func ("/speech-pcm/partial-start-provider-loss", test_partial_start_and_provider_loss);
    g_test_add_func ("/speech-pcm/live-observation", test_live_observation);
    g_test_add_func ("/speech-pcm/stop-faults", test_stop_failures_remain_faulted);
    g_test_add_func ("/speech-pcm/context-dispose", test_context_and_dispose);
    result = g_test_run ();
    g_clear_object (&fixture.owner);
    g_string_free (fixture.events, TRUE);
    return result;
}
