#include <alsa/asoundlib.h>
#include <gio/gio.h>
#include <errno.h>
#include "pecm30-speech-route.h"

typedef struct {
    gchar *name;
    snd_ctl_elem_type_t type;
    guint count;
    long maximum;
    long values[2];
    long original[2];
    const gchar *choices[16];
    guint items;
    gboolean locked;
} TestElement;

static struct {
    TestElement elements[300];
    guint count, current, current_item, opens, closes, locks, unlocks, reads, writes, validations, lists;
    gint fail_lock, fail_unlock, fail_write, lose_write, dropped_write, corrupt_schema;
    gboolean valid, owned, md_active, pcm_running, wrong_card, wrong_number, plugin;
    gboolean open_error, missing_enum, duplicate_enum, inventory_changes, list_oversized, nonmixer;
    gboolean duplicate_number, indexed, close_error, lose_lock, close_loses_provider;
    gboolean enum_count_changes, bad_readback, unreadable, unwritable, volatile_value;
    gboolean gain_range_changes, ownership_lost;
    gint64 now;
    gint expire_write;
    GString *events;
    Pecm30SpeechRouteAction action;
} fixture;

static int test_open (snd_ctl_t **control, const char *name, int mode, snd_config_t *configuration);
static int test_close (snd_ctl_t *control);
static snd_ctl_type_t test_type (snd_ctl_t *control);
static int test_card_info (snd_ctl_t *control, snd_ctl_card_info_t *info);
static const char *test_card_id (const snd_ctl_card_info_t *info);
static int test_card_number (const snd_ctl_card_info_t *info);
static int test_list (snd_ctl_t *control, snd_ctl_elem_list_t *list);
static unsigned int test_list_count (const snd_ctl_elem_list_t *list);
static unsigned int test_list_used (const snd_ctl_elem_list_t *list);
static void test_list_id (const snd_ctl_elem_list_t *list, unsigned int index, snd_ctl_elem_id_t *id);
static int test_lock (snd_ctl_t *control, snd_ctl_elem_id_t *id);
static int test_unlock (snd_ctl_t *control, snd_ctl_elem_id_t *id);
static int test_info (snd_ctl_t *control, snd_ctl_elem_info_t *info);
static snd_ctl_elem_type_t test_info_type (const snd_ctl_elem_info_t *info);
static unsigned int test_info_count (const snd_ctl_elem_info_t *info);
static long test_maximum (const snd_ctl_elem_info_t *info);
static long test_minimum (const snd_ctl_elem_info_t *info);
static long test_step (const snd_ctl_elem_info_t *info);
static int test_readable (const snd_ctl_elem_info_t *info);
static int test_writable (const snd_ctl_elem_info_t *info);
static int test_volatile (const snd_ctl_elem_info_t *info);
static int test_locked (const snd_ctl_elem_info_t *info);
static int test_owner (const snd_ctl_elem_info_t *info);
static unsigned int test_items (const snd_ctl_elem_info_t *info);
static const char *test_item_name (const snd_ctl_elem_info_t *info);
static void test_set_item (snd_ctl_elem_info_t *info, unsigned int item);
static int test_read (snd_ctl_t *control, snd_ctl_elem_value_t *value);
static int test_write (snd_ctl_t *control, snd_ctl_elem_value_t *value);
static gint64 test_time (void);

#define snd_ctl_open_lconf test_open
#define snd_ctl_close test_close
#define snd_ctl_type test_type
#define snd_ctl_card_info test_card_info
#define snd_ctl_card_info_get_id test_card_id
#define snd_ctl_card_info_get_card test_card_number
#define snd_ctl_elem_list test_list
#define snd_ctl_elem_list_get_count test_list_count
#define snd_ctl_elem_list_get_used test_list_used
#define snd_ctl_elem_list_get_id test_list_id
#define snd_ctl_elem_lock test_lock
#define snd_ctl_elem_unlock test_unlock
#define snd_ctl_elem_info test_info
#define snd_ctl_elem_info_get_type test_info_type
#define snd_ctl_elem_info_get_count test_info_count
#define snd_ctl_elem_info_get_max test_maximum
#define snd_ctl_elem_info_get_min test_minimum
#define snd_ctl_elem_info_get_step test_step
#define snd_ctl_elem_info_is_readable test_readable
#define snd_ctl_elem_info_is_writable test_writable
#define snd_ctl_elem_info_is_volatile test_volatile
#define snd_ctl_elem_info_is_locked test_locked
#define snd_ctl_elem_info_is_owner test_owner
#define snd_ctl_elem_info_get_items test_items
#define snd_ctl_elem_info_get_item_name test_item_name
#define snd_ctl_elem_info_set_item test_set_item
#define snd_ctl_elem_read test_read
#define snd_ctl_elem_write test_write
#define g_get_monotonic_time test_time
#include "pecm30-speech-route.c"
#undef snd_ctl_open_lconf
#undef snd_ctl_close
#undef snd_ctl_type
#undef snd_ctl_card_info
#undef snd_ctl_card_info_get_id
#undef snd_ctl_card_info_get_card
#undef snd_ctl_elem_list
#undef snd_ctl_elem_list_get_count
#undef snd_ctl_elem_list_get_used
#undef snd_ctl_elem_list_get_id
#undef snd_ctl_elem_lock
#undef snd_ctl_elem_unlock
#undef snd_ctl_elem_info
#undef snd_ctl_elem_info_get_type
#undef snd_ctl_elem_info_get_count
#undef snd_ctl_elem_info_get_max
#undef snd_ctl_elem_info_get_min
#undef snd_ctl_elem_info_get_step
#undef snd_ctl_elem_info_is_readable
#undef snd_ctl_elem_info_is_writable
#undef snd_ctl_elem_info_is_volatile
#undef snd_ctl_elem_info_is_locked
#undef snd_ctl_elem_info_is_owner
#undef snd_ctl_elem_info_get_items
#undef snd_ctl_elem_info_get_item_name
#undef snd_ctl_elem_info_set_item
#undef snd_ctl_elem_read
#undef snd_ctl_elem_write
#undef g_get_monotonic_time

static const gchar *kernel_matrix[] = {
#include "actual-route-matrix.inc"
};

static guint
element_index (const gchar *name)
{
    for (guint index = 0; index < fixture.count; index++)
        if (!g_strcmp0 (fixture.elements[index].name, name))
            return index;
    g_assert_not_reached ();
}

static TestElement *
element_named (const gchar *name)
{
    return &fixture.elements[element_index (name)];
}

static gboolean
test_authorize (GObject *owner, const Pecm30SpeechScope *scope, Pecm30SpeechRouteAction action, GError **error)
{
    g_assert_cmpstr (scope->binding, ==, "route-physical-test");
    g_assert_cmpuint (scope->epoch, ==, 3);
    g_assert_cmpuint (scope->generation, ==, 9);
    fixture.validations++;
    fixture.action = action;
    if (!fixture.valid || !fixture.owned ||
        (action == PECM30_SPEECH_ROUTE_UNMUTE && (!fixture.md_active || !fixture.pcm_running)) ||
        (action == PECM30_SPEECH_ROUTE_RESTORE && (fixture.md_active || fixture.pcm_running))) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_CLOSED, "Fixture has no current physical/media/operation authorization");
        return FALSE;
    }
    return TRUE;
}

static int
test_open (snd_ctl_t **control, const char *name, int mode, snd_config_t *configuration)
{
    snd_config_t *entry;
    const char *value;

    fixture.opens++;
    g_assert_cmpstr (name, ==, "pecm30_voice");
    g_assert_cmpint (mode, ==, SND_CTL_NONBLOCK);
    g_assert_cmpint (snd_config_search (configuration, "ctl.pecm30_voice.type", &entry), ==, 0);
    g_assert_cmpint (snd_config_get_string (entry, &value), ==, 0);
    g_assert_cmpstr (value, ==, "hw");
    g_assert_cmpint (snd_config_search (configuration, "ctl.pecm30_voice.card", &entry), ==, 0);
    g_assert_cmpint (snd_config_get_string (entry, &value), ==, 0);
    g_assert_cmpstr (value, ==, "mt6853mt6359");
    if (fixture.open_error)
        return -EACCES;
    *control = (snd_ctl_t *) &fixture;
    return 0;
}

static void test_handle (snd_ctl_t *control) { g_assert_true (control == (snd_ctl_t *) &fixture); }
static gint64 test_time (void) { return fixture.now; }
static snd_ctl_type_t test_type (snd_ctl_t *control) { test_handle (control); return fixture.plugin ? SND_CTL_TYPE_EXT : SND_CTL_TYPE_HW; }
static int test_card_info (snd_ctl_t *control, snd_ctl_card_info_t *info) { test_handle (control); return 0; }
static const char *test_card_id (const snd_ctl_card_info_t *info) { return fixture.wrong_card ? "another-card" : "mt6853mt6359"; }
static int test_card_number (const snd_ctl_card_info_t *info) { return fixture.wrong_number ? 6 : 5; }
static int test_list (snd_ctl_t *control, snd_ctl_elem_list_t *list) { test_handle (control); fixture.lists++; return 0; }
static unsigned int test_list_count (const snd_ctl_elem_list_t *list) { return fixture.list_oversized ? 4097 : fixture.count + (fixture.inventory_changes && fixture.lists == 2); }
static unsigned int test_list_used (const snd_ctl_elem_list_t *list) { return fixture.count; }

static void
test_list_id (const snd_ctl_elem_list_t *list, unsigned int index, snd_ctl_elem_id_t *id)
{
    g_assert_cmpuint (index, <, fixture.count);
    snd_ctl_elem_id_clear (id);
    snd_ctl_elem_id_set_numid (id, fixture.duplicate_number && index == 1 ? 100 : 100 + index);
    snd_ctl_elem_id_set_name (id, fixture.elements[index].name);
    snd_ctl_elem_id_set_interface (id, fixture.nonmixer && !index ? SND_CTL_ELEM_IFACE_CARD : SND_CTL_ELEM_IFACE_MIXER);
    snd_ctl_elem_id_set_index (id, fixture.indexed && !index ? 1 : 0);
}

static int
test_lock (snd_ctl_t *control, snd_ctl_elem_id_t *id)
{
    guint index = element_index (snd_ctl_elem_id_get_name (id));

    test_handle (control);
    fixture.locks++;
    g_assert_false (fixture.elements[index].locked);
    if ((gint) index == fixture.fail_lock)
        return -EBUSY;
    fixture.elements[index].locked = TRUE;
    return 0;
}

static int
test_unlock (snd_ctl_t *control, snd_ctl_elem_id_t *id)
{
    guint index = element_index (snd_ctl_elem_id_get_name (id));

    test_handle (control);
    fixture.unlocks++;
    g_assert_true (fixture.elements[index].locked);
    if ((gint) index == fixture.fail_unlock)
        return -EIO;
    fixture.elements[index].locked = FALSE;
    return 0;
}

static int
test_close (snd_ctl_t *control)
{
    test_handle (control);
    fixture.closes++;
    for (guint index = 0; index < fixture.count; index++)
        fixture.elements[index].locked = FALSE;
    if (fixture.close_loses_provider)
        fixture.valid = FALSE;
    return fixture.close_error ? -EIO : 0;
}

static int
test_info (snd_ctl_t *control, snd_ctl_elem_info_t *info)
{
    snd_ctl_elem_id_t *id;

    test_handle (control);
    snd_ctl_elem_id_alloca (&id);
    snd_ctl_elem_info_get_id (info, id);
    fixture.current = element_index (snd_ctl_elem_id_get_name (id));
    return 0;
}

static snd_ctl_elem_type_t test_info_type (const snd_ctl_elem_info_t *info) { return (gint) fixture.current == fixture.corrupt_schema ? SND_CTL_ELEM_TYPE_BYTES : fixture.elements[fixture.current].type; }
static unsigned int test_info_count (const snd_ctl_elem_info_t *info) { return fixture.elements[fixture.current].count; }
static long test_maximum (const snd_ctl_elem_info_t *info) { return fixture.elements[fixture.current].maximum + fixture.gain_range_changes; }
static long test_minimum (const snd_ctl_elem_info_t *info) { return 0; }
static long test_step (const snd_ctl_elem_info_t *info) { return 1; }
static int test_readable (const snd_ctl_elem_info_t *info) { return !fixture.unreadable; }
static int test_writable (const snd_ctl_elem_info_t *info) { return !fixture.unwritable; }
static int test_volatile (const snd_ctl_elem_info_t *info) { return fixture.volatile_value; }
static int test_locked (const snd_ctl_elem_info_t *info) { return fixture.elements[fixture.current].locked && !fixture.lose_lock; }
static int test_owner (const snd_ctl_elem_info_t *info) { return fixture.elements[fixture.current].locked && !fixture.ownership_lost; }
static unsigned int test_items (const snd_ctl_elem_info_t *info) { return fixture.elements[fixture.current].items + fixture.enum_count_changes; }
static void test_set_item (snd_ctl_elem_info_t *info, unsigned int item) { fixture.current_item = item; snd_ctl_elem_info_set_item (info, item); }

static const char *
test_item_name (const snd_ctl_elem_info_t *info)
{
    TestElement *element = &fixture.elements[fixture.current];
    guint item = fixture.current_item;

    if (fixture.missing_enum)
        return "not-the-requested-label";
    if (fixture.duplicate_enum && !g_strcmp0 (element->name, "HP Mux") && item == 0)
        return "Open";
    return item < element->items ? element->choices[item] : "extra-item";
}

static int
test_read (snd_ctl_t *control, snd_ctl_elem_value_t *value)
{
    TestElement *element = element_named (snd_ctl_elem_value_get_name (value));

    test_handle (control);
    fixture.reads++;
    g_assert_true (element->locked);
    for (guint channel = 0; channel < element->count; channel++) {
        if (element->type == SND_CTL_ELEM_TYPE_ENUMERATED)
            snd_ctl_elem_value_set_enumerated (value, channel, element->values[channel]);
        else
            snd_ctl_elem_value_set_integer (value, channel, element->values[channel]);
    }
    return 0;
}

static int
test_write (snd_ctl_t *control, snd_ctl_elem_value_t *value)
{
    TestElement *element = element_named (snd_ctl_elem_value_get_name (value));
    gboolean output = !g_strcmp0 (element->name, "Speaker Switch") || !g_strcmp0 (element->name, "Earpiece Switch") ||
        !g_strcmp0 (element->name, "Headphone Jack Switch");

    test_handle (control);
    g_assert_true (element->locked);
    if (fixture.action != PECM30_SPEECH_ROUTE_MUTE)
        for (guint index = 0; index < fixture.count; index++)
            g_assert_true (fixture.elements[index].locked);
    fixture.writes++;
    if (fixture.writes <= 3) {
        g_assert_true (output);
        g_assert_cmpint (snd_ctl_elem_value_get_integer (value, 0), ==, 0);
    }
    if (!output) {
        g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 0);
        g_assert_cmpint (element_named ("Earpiece Switch")->values[0], ==, 0);
        g_assert_cmpint (element_named ("Headphone Jack Switch")->values[0], ==, 0);
    }
    if ((gint) fixture.writes == fixture.fail_write)
        return -EIO;
    for (guint channel = 0; channel < element->count; channel++) {
        long requested = element->type == SND_CTL_ELEM_TYPE_ENUMERATED ?
            (long) snd_ctl_elem_value_get_enumerated (value, channel) : snd_ctl_elem_value_get_integer (value, channel);

        if ((gint) fixture.writes != fixture.dropped_write)
            element->values[channel] = requested;
        if (fixture.bad_readback)
            element->values[channel] = requested ? 0 : 1;
        if (fixture.action == PECM30_SPEECH_ROUTE_PREPARE && element->type == SND_CTL_ELEM_TYPE_INTEGER)
            g_assert_cmpint (requested, ==, 0);
    }
    g_string_append_printf (fixture.events, "%s=%ld;", element->name, element->values[0]);
    if ((gint) fixture.writes == fixture.lose_write)
        fixture.valid = FALSE;
    if ((gint) fixture.writes == fixture.expire_write)
        fixture.now += 2000000;
    return 1;
}

static void
fixture_begin (void)
{
    const gchar *choices[] = {"not-selected", "Open", "Audio Playback", "Playback", "Voice Playback", "AIN0", "AIN1",
        "Idle", "Left Preamplifier", "Right Preamplifier", "AMIC", "UL1_CH1", "UL1_CH2", "Normal Path", "MTKAIF"};

    memset (&fixture, 0, sizeof (fixture));
    fixture.valid = fixture.owned = TRUE;
    fixture.now = 1000000;
    fixture.expire_write = -1;
    fixture.fail_lock = fixture.fail_unlock = fixture.fail_write = fixture.lose_write = fixture.dropped_write = fixture.corrupt_schema = -1;
    fixture.events = g_string_new (NULL);
    for (guint index = 0; index < G_N_ELEMENTS (route_specs); index++) {
        TestElement *element = &fixture.elements[fixture.count++];
        const RouteSpec *spec = &route_specs[index];

        element->name = g_strdup (spec->name);
        element->type = spec->type;
        element->count = spec->count;
        element->maximum = spec->maximum;
        if (spec->type == SND_CTL_ELEM_TYPE_ENUMERATED) {
            element->items = G_N_ELEMENTS (choices);
            memcpy (element->choices, choices, sizeof (choices));
            element->values[0] = 0;
        } else
            for (guint channel = 0; channel < element->count; channel++)
                element->values[channel] = spec->maximum;
    }
    for (guint index = 0; index < G_N_ELEMENTS (kernel_matrix); index++) {
        TestElement *element = &fixture.elements[fixture.count++];

        element->name = g_strdup (kernel_matrix[index]);
        element->type = SND_CTL_ELEM_TYPE_BOOLEAN;
        element->count = 1;
        element->maximum = 1;
        element->values[0] = strstr (element->name, "PCM_2_CAP") || strstr (element->name, " ADDA_UL_") ? 0 : 1;
    }
    g_assert_cmpuint (fixture.count, <, G_N_ELEMENTS (fixture.elements));
    for (guint index = 0; index < fixture.count; index++)
        memcpy (fixture.elements[index].original, fixture.elements[index].values, sizeof (fixture.elements[index].values));
}

static void
fixture_end (Pecm30SpeechRoute *route)
{
    pecm30_speech_route_free (route);
    for (guint index = 0; index < fixture.count; index++) {
        g_assert_false (fixture.elements[index].locked);
        g_free (fixture.elements[index].name);
    }
    g_string_free (fixture.events, TRUE);
}

static Pecm30SpeechRoute *
new_route (GObject *owner, guint32 profile)
{
    Pecm30SpeechScope scope = {.binding = "route-physical-test", .epoch = 3, .generation = 9, .timeout_ms = 1000};
    g_autoptr(GError) error = NULL;
    Pecm30SpeechRoute *route = pecm30_speech_route_new (owner, &scope, 5, profile, test_authorize, &error);

    g_assert_no_error (error);
    g_assert_nonnull (route);
    return route;
}

static void
assert_label (const gchar *name, const gchar *label)
{
    TestElement *element = element_named (name);

    g_assert_cmpstr (element->choices[element->values[0]], ==, label);
}

static void
test_passive_constructor_and_missing_authority_do_no_control_io (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GError) error = NULL;
    Pecm30SpeechRoute *route;

    fixture_begin ();
    route = new_route (owner, 1);
    g_assert_cmpuint (fixture.opens + fixture.writes + fixture.locks + fixture.reads, ==, 0);
    fixture.owned = FALSE;
    g_assert_false (pecm30_speech_route_prepare (route, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    g_assert_cmpuint (fixture.opens + fixture.writes + fixture.locks + fixture.reads, ==, 0);
    fixture_end (route);
}

static void
test_all_four_profiles_prepare_muted_resolve_enums_and_restore_exact_snapshot (void)
{
    const guint32 profiles[] = {1, 2, 4, 8};

    for (guint profile = 0; profile < G_N_ELEMENTS (profiles); profile++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;
        Pecm30SpeechRouteInfo info;
        const gchar *selected = profiles[profile] == 1 ? "Earpiece Switch" :
            (profiles[profile] == 2 ? "Speaker Switch" : "Headphone Jack Switch");
        gboolean headset = profiles[profile] == 4;

        fixture_begin ();
        route = new_route (owner, profiles[profile]);
        g_assert_true (pecm30_speech_route_prepare (route, &error));
        g_assert_no_error (error);
        g_assert_true (pecm30_speech_route_inspect (route, &info, &error));
        g_assert_true (info.prepared && info.muted);
        g_assert_cmpint (info.card, ==, 5);
        g_assert_cmpuint (info.locked_controls, ==, fixture.count);
        g_assert_cmpuint (fixture.writes, ==, fixture.count);
        assert_label ("ADC_L_Mux", headset ? "Left Preamplifier" : "Idle");
        assert_label ("ADC_R_Mux", headset ? "Idle" : "Right Preamplifier");
        assert_label ("PGA_L_Mux", headset ? "AIN1" : "AIN0");
        assert_label ("PGA_R_Mux", "AIN0");
        assert_label ("RCV Mux", profiles[profile] == 1 ? "Voice Playback" : "Open");
        assert_label ("LOL Mux", profiles[profile] == 2 ? "Playback" : "Open");
        assert_label ("HP Mux", profiles[profile] == 4 || profiles[profile] == 8 ? "Audio Playback" : "Open");
        g_assert_cmpint (element_named ("Main Mic Switch")->values[0], ==, !headset);
        g_assert_cmpint (element_named ("Headset Mic Switch")->values[0], ==, headset);
        g_assert_cmpint (element_named ("Sub Mic Switch")->values[0], ==, 0);
        g_assert_cmpint (element_named ("PCM_2_PB_CH1 ADDA_UL_CH1")->values[0], ==, headset);
        g_assert_cmpint (element_named ("PCM_2_PB_CH1 ADDA_UL_CH2")->values[0], ==, !headset);
        for (guint index = 0; index < fixture.count; index++)
            if (strstr (fixture.elements[index].name, " DL"))
                g_assert_cmpint (fixture.elements[index].values[0], ==, 0);
        fixture.md_active = fixture.pcm_running = TRUE;
        g_assert_true (pecm30_speech_route_set_muted (route, FALSE, &error));
        g_assert_cmpint (element_named (selected)->values[0], ==, 1);
        g_assert_true (pecm30_speech_route_inspect (route, &info, &error));
        g_assert_false (info.muted);
        g_assert_true (pecm30_speech_route_set_muted (route, TRUE, &error));
        fixture.md_active = fixture.pcm_running = FALSE;
        g_assert_true (pecm30_speech_route_restore (route, &error));
        g_assert_no_error (error);
        g_assert_true (route->restored);
        g_assert_cmpuint (fixture.closes, ==, 1);
        g_assert_cmpuint (fixture.unlocks, ==, fixture.count);
        for (guint index = 0; index < fixture.count; index++)
            g_assert_cmpmem (fixture.elements[index].values, sizeof (fixture.elements[index].values),
                             fixture.elements[index].original, sizeof (fixture.elements[index].original));
        fixture_end (route);
    }
}

static void
test_all_identity_inventory_schema_and_lock_errors_precede_first_mutation (void)
{
    for (guint scenario = 0; scenario < 24; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;

        fixture_begin ();
        route = new_route (owner, 1);
        switch (scenario) {
        case 0: fixture.wrong_card = TRUE; break;
        case 1: fixture.wrong_number = TRUE; break;
        case 2: fixture.plugin = TRUE; break;
        case 3: fixture.open_error = TRUE; break;
        case 4: fixture.inventory_changes = TRUE; break;
        case 5: fixture.list_oversized = TRUE; break;
        case 6: fixture.nonmixer = TRUE; break;
        case 7: fixture.indexed = TRUE; break;
        case 8: fixture.duplicate_number = TRUE; break;
        case 9: fixture.fail_lock = fixture.count - 1; break;
        case 10: fixture.corrupt_schema = fixture.count - 1; break;
        case 11: fixture.missing_enum = TRUE; break;
        case 12: fixture.duplicate_enum = TRUE; break;
        case 13: fixture.unreadable = TRUE; break;
        case 14: fixture.unwritable = TRUE; break;
        case 15: fixture.volatile_value = TRUE; break;
        case 16: fixture.lose_lock = TRUE; break;
        case 17: fixture.ownership_lost = TRUE; break;
        case 18: fixture.gain_range_changes = TRUE; break;
        case 19: element_named ("Headset Volume")->values[0] = 19; break;
        case 20: element_named ("PCM_2_PB_CH1 ADDA_UL_CH1")->values[0] = 1; break;
        case 21: g_free (fixture.elements[0].name); fixture.elements[0].name = g_strdup ("Missing Switch"); break;
        case 22: g_free (fixture.elements[fixture.count - 1].name); fixture.elements[fixture.count - 1].name = g_strdup (fixture.elements[fixture.count - 2].name); break;
        case 23: element_named ("PGA2 Volume")->count = 2; break;
        }
        g_assert_false (pecm30_speech_route_prepare (route, &error));
        g_assert_nonnull (error);
        g_assert_cmpuint (fixture.writes, ==, 0);
        g_assert_false (route->restored || route->attempted);
        fixture_end (route);
    }
}

static void
test_write_errors_partial_changes_and_provider_loss_cannot_restore_or_unmute (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;
        guint writes;

        fixture_begin ();
        route = new_route (owner, 2);
        if (scenario == 0)
            fixture.fail_write = 7;
        else if (scenario == 1)
            fixture.lose_write = 7;
        else if (scenario == 2)
            fixture.dropped_write = 1;
        else
            fixture.bad_readback = TRUE;
        g_assert_false (pecm30_speech_route_prepare (route, &error));
        g_assert_nonnull (error);
        g_clear_error (&error);
        g_assert_true (route->attempted);
        g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
        writes = fixture.writes;
        g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
        g_clear_error (&error);
        g_assert_false (pecm30_speech_route_restore (route, &error));
        g_assert_cmpuint (fixture.writes, ==, writes);
        fixture_end (route);
    }
}

static void
test_unmute_and_restore_require_distinct_operation_authorization (void)
{
    for (guint scenario = 0; scenario < 3; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;
        guint writes;

        fixture_begin ();
        route = new_route (owner, 1);
        g_assert_true (pecm30_speech_route_prepare (route, &error));
        writes = fixture.writes;
        if (!scenario)
            g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
        else {
            fixture.md_active = scenario == 1;
            fixture.pcm_running = scenario == 2;
            g_assert_false (pecm30_speech_route_restore (route, &error));
        }
        g_assert_nonnull (error);
        g_assert_false (route->restored);
        g_assert_cmpuint (fixture.writes, ==, writes);
        fixture_end (route);
    }
}

static void
test_live_changes_fault_without_overwriting_foreign_controls (void)
{
    for (guint scenario = 0; scenario < 6; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;
        Pecm30SpeechRouteInfo info, original;
        guint writes;

        fixture_begin ();
        route = new_route (owner, 1);
        g_assert_true (pecm30_speech_route_prepare (route, &error));
        writes = fixture.writes;
        switch (scenario) {
        case 0: element_named ("Headset Volume")->values[1] = 7; break;
        case 1: fixture.wrong_card = TRUE; break;
        case 2: fixture.lose_lock = TRUE; break;
        case 3: fixture.ownership_lost = TRUE; break;
        case 4: fixture.enum_count_changes = TRUE; break;
        case 5: fixture.valid = FALSE; break;
        }
        memset (&info, 0xa5, sizeof (info));
        original = info;
        g_assert_false (pecm30_speech_route_inspect (route, &info, &error));
        g_assert_cmpmem (&info, sizeof (info), &original, sizeof (original));
        g_assert_cmpuint (fixture.writes, ==, writes);
        g_assert_false (route->restored);
        fixture_end (route);
    }
}

static void
test_restore_failure_never_reports_released_media_and_free_never_replays_restore (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;

        fixture_begin ();
        route = new_route (owner, 1);
        g_assert_true (pecm30_speech_route_prepare (route, &error));
        if (!scenario)
            fixture.fail_write = fixture.writes + 2;
        else if (scenario == 1)
            fixture.fail_unlock = fixture.count - 2;
        else if (scenario == 2)
            fixture.close_error = TRUE;
        else
            fixture.close_loses_provider = TRUE;
        g_assert_false (pecm30_speech_route_restore (route, &error));
        g_assert_nonnull (error);
        g_assert_false (route->restored);
        g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
        fixture_end (route);
    }
}

static void
test_emergency_quiet_and_destructor_only_mute_outputs_never_restore_gains (void)
{
    for (guint disposed = 0; disposed < 2; disposed++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;
        guint before;

        fixture_begin ();
        route = new_route (owner, 2);
        g_assert_true (pecm30_speech_route_prepare (route, &error));
        fixture.md_active = fixture.pcm_running = TRUE;
        g_assert_true (pecm30_speech_route_set_muted (route, FALSE, &error));
        g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 1);
        before = fixture.writes;
        if (!disposed) {
            element_named ("Headset Volume")->values[0] = 7;
            g_assert_true (pecm30_speech_route_force_quiet (route, &error));
            g_assert_no_error (error);
            g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
            g_assert_false (route->restored);
            g_assert_cmpuint (fixture.writes, ==, before + 3);
            g_assert_cmpint (element_named ("Headset Volume")->values[0], ==, 7);
        }
        pecm30_speech_route_free (route);
        route = NULL;
        g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 0);
        g_assert_cmpint (element_named ("Lineout Volume")->values[0], ==, 0);
        fixture_end (route);
    }
}

static gboolean
route_checkpoint_test (GVariant *snapshot, gpointer data, GError **error)
{
    g_autoptr(GVariant) controls = g_variant_lookup_value (snapshot, "controls", G_VARIANT_TYPE ("a(suuax)"));
    guint32 epoch, generation;

    g_assert_cmpuint (fixture.writes, ==, 0);
    g_assert_true (g_variant_lookup (snapshot, "epoch", "u", &epoch));
    g_assert_true (g_variant_lookup (snapshot, "generation", "u", &generation));
    g_assert_cmpuint (epoch, ==, 3);
    g_assert_cmpuint (generation, ==, 9);
    g_assert_nonnull (controls);
    g_assert_cmpuint (g_variant_n_children (controls), ==, fixture.count);
    if (GPOINTER_TO_INT (data)) {
        g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_FAILED, "Fixture durable checkpoint failed before route mutation");
        return FALSE;
    }
    return TRUE;
}

static void
test_checkpoint_is_scoped_complete_and_must_succeed_before_first_write (void)
{
    for (guint fail = 0; fail < 2; fail++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;

        fixture_begin ();
        route = new_route (owner, 1);
        g_assert_true (pecm30_speech_route_set_checkpoint (route, route_checkpoint_test, GUINT_TO_POINTER (fail), &error));
        g_assert_cmpint (pecm30_speech_route_prepare (route, &error), ==, !fail);
        if (fail) {
            g_assert_nonnull (error);
            g_assert_cmpuint (fixture.writes, ==, 0);
        }
        fixture_end (route);
    }
}

static gpointer
wrong_thread (gpointer data)
{
    g_autoptr(GError) error = NULL;

    g_assert_false (pecm30_speech_route_prepare (data, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_FAILED);
    return NULL;
}

static void
test_partial_unmute_uses_emergency_gate_mute_without_clearing_the_fault (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GError) error = NULL;
    Pecm30SpeechRoute *route;
    guint writes;

    fixture_begin ();
    route = new_route (owner, 2);
    g_assert_true (pecm30_speech_route_prepare (route, &error));
    fixture.md_active = fixture.pcm_running = TRUE;
    fixture.fail_write = fixture.writes + 2;
    g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
    g_assert_nonnull (error);
    g_clear_error (&error);
    g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 1);
    g_assert_true (pecm30_speech_route_force_quiet (route, &error));
    g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 0);
    g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
    g_assert_false (route->restored);
    writes = fixture.writes;
    g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
    g_assert_cmpuint (fixture.writes, ==, writes);
    fixture_end (route);
}

static void
test_emergency_quiet_tries_other_owned_gates_and_never_claims_a_failed_mute (void)
{
    g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GError) error = NULL;
    Pecm30SpeechRoute *route;
    guint before;

    fixture_begin ();
    route = new_route (owner, 2);
    g_assert_true (pecm30_speech_route_prepare (route, &error));
    fixture.md_active = fixture.pcm_running = TRUE;
    g_assert_true (pecm30_speech_route_set_muted (route, FALSE, &error));
    before = fixture.writes;
    fixture.fail_write = before + 1;
    g_assert_false (pecm30_speech_route_force_quiet (route, &error));
    g_assert_nonnull (error);
    g_assert_cmpuint (fixture.writes, ==, before + 3);
    g_assert_cmpint (element_named ("Speaker Switch")->values[0], ==, 1);
    g_assert_cmpint (element_named ("Earpiece Switch")->values[0], ==, 0);
    g_assert_cmpint (element_named ("Headphone Jack Switch")->values[0], ==, 0);
    g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
    fixture_end (route);
}

static void
test_phase_deadline_is_not_extended_by_individual_writes_or_validation (void)
{
    for (guint phase = 0; phase < 3; phase++) {
        g_autoptr(GObject) owner = g_object_new (G_TYPE_OBJECT, NULL);
        g_autoptr(GError) error = NULL;
        Pecm30SpeechRoute *route;

        fixture_begin ();
        route = new_route (owner, 2);
        if (!phase) {
            fixture.expire_write = 7;
            g_assert_false (pecm30_speech_route_prepare (route, &error));
            g_assert_cmpuint (fixture.writes, ==, 7);
        } else {
            g_assert_true (pecm30_speech_route_prepare (route, &error));
            fixture.expire_write = fixture.writes + 1;
            if (phase == 1) {
                fixture.md_active = fixture.pcm_running = TRUE;
                g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
            } else
                g_assert_false (pecm30_speech_route_restore (route, &error));
            g_assert_cmpuint (fixture.writes, ==, (guint) fixture.expire_write);
        }
        g_assert_error (error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT);
        g_assert_cmpint (route->mode, ==, ROUTE_FAULTED);
        g_assert_false (route->restored);
        fixture_end (route);
    }
}

static void
test_thread_once_lifetime_and_cached_status_do_not_grant_backend_ownership (void)
{
    GObject *owner = g_object_new (G_TYPE_OBJECT, NULL);
    g_autoptr(GError) error = NULL;
    Pecm30SpeechRoute *route;
    g_autoptr(GVariant) snapshot = NULL;
    gboolean proof = TRUE;
    GThread *thread;

    fixture_begin ();
    route = new_route (owner, 8);
    thread = g_thread_new ("route-wrong-thread", wrong_thread, route);
    g_thread_join (thread);
    g_assert_cmpuint (fixture.opens + fixture.writes, ==, 0);
    snapshot = pecm30_speech_route_snapshot (route);
    g_assert_true (g_variant_lookup (snapshot, "ownership-barrier-proved", "b", &proof));
    g_assert_false (proof);
    g_assert_true (pecm30_speech_route_prepare (route, &error));
    g_assert_false (pecm30_speech_route_prepare (route, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_PENDING);
    g_clear_error (&error);
    g_object_unref (owner);
    g_assert_false (pecm30_speech_route_set_muted (route, FALSE, &error));
    g_assert_error (error, G_IO_ERROR, G_IO_ERROR_CLOSED);
    fixture_end (route);
}

int main (int count, char **arguments)
{
    g_test_init (&count, &arguments, NULL);
    g_test_add_func ("/speech-route/passive-authority", test_passive_constructor_and_missing_authority_do_no_control_io);
    g_test_add_func ("/speech-route/four-profiles-snapshot-restore", test_all_four_profiles_prepare_muted_resolve_enums_and_restore_exact_snapshot);
    g_test_add_func ("/speech-route/preflight-failure-matrix", test_all_identity_inventory_schema_and_lock_errors_precede_first_mutation);
    g_test_add_func ("/speech-route/write-failure-boundaries", test_write_errors_partial_changes_and_provider_loss_cannot_restore_or_unmute);
    g_test_add_func ("/speech-route/action-authority", test_unmute_and_restore_require_distinct_operation_authorization);
    g_test_add_func ("/speech-route/foreign-live-change", test_live_changes_fault_without_overwriting_foreign_controls);
    g_test_add_func ("/speech-route/restore-fault", test_restore_failure_never_reports_released_media_and_free_never_replays_restore);
    g_test_add_func ("/speech-route/emergency-mute", test_emergency_quiet_and_destructor_only_mute_outputs_never_restore_gains);
    g_test_add_func ("/speech-route/thread-lifetime-status", test_thread_once_lifetime_and_cached_status_do_not_grant_backend_ownership);
    g_test_add_func ("/speech-route/partial-unmute-quiet", test_partial_unmute_uses_emergency_gate_mute_without_clearing_the_fault);
    g_test_add_func ("/speech-route/emergency-partial-failure", test_emergency_quiet_tries_other_owned_gates_and_never_claims_a_failed_mute);
    g_test_add_func ("/speech-route/phase-deadline", test_phase_deadline_is_not_extended_by_individual_writes_or_validation);
    g_test_add_func ("/speech-route/durable-checkpoint", test_checkpoint_is_scoped_complete_and_must_succeed_before_first_write);
    return g_test_run ();
}
