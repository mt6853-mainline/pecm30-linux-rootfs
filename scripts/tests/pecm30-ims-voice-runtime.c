#include <gio/gio.h>
#define __MODEM_MANAGER_H_INSIDE__
#include "ModemManager-enums.h"
#include "call-info.inc"
#include "pecm30-ims-voice.h"

typedef struct {
    GObject parent;
    gboolean voice_reporting_enabled;
    GTask *voice_enabling;
    gboolean voice_disposed;
    gboolean clcc_supported;
    guint call_reload_source;
    gboolean call_reload_pending;
    gboolean call_reload_again;
    gboolean call_reload_retry;
    Pecm30VoiceCalls ims_calls;
    guint64 epoch;
} MMBroadbandModemPecm30;
typedef GObjectClass MMBroadbandModemPecm30Class;
typedef MMBroadbandModemPecm30 MMIfaceModemVoice;
typedef MMBroadbandModemPecm30 MMBaseModem;
typedef GObject MMPortSerialAt;
typedef GObject MMCallList;
G_DEFINE_AUTOPTR_CLEANUP_FUNC (MMCallList, g_object_unref)
typedef GObject MMBaseCall;
static MMCallInfo outgoing_calls[2];
static MMBaseCall *call_objects[2];
static guint outgoing_count;
typedef struct {
    void (*load_call_list) (MMIfaceModemVoice *, GAsyncReadyCallback, gpointer);
    gboolean (*load_call_list_finish) (MMIfaceModemVoice *, GAsyncResult *, GList **, GError **);
} MMIfaceModemVoiceInterface;

#define MM_BASE_MODEM(value) (value)
/* Host stand-in for libmm-glib's MM_MOBILE_EQUIPMENT_ERROR domain (mm-errors-types.h). */
#define MM_MOBILE_EQUIPMENT_ERROR (g_quark_from_static_string ("mm-mobile-equipment-error"))
/* Numeric value of libmm-glib's MMMobileEquipmentError::UNKNOWN (100); the host build only
 * includes ModemManager-enums.h, not the error enumeration header. */
#define MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN 100
G_DEFINE_TYPE (MMBroadbandModemPecm30, fixture, G_TYPE_OBJECT)
static void fixture_class_init (MMBroadbandModemPecm30Class *klass) {}
static void fixture_init (MMBroadbandModemPecm30 *self)
{
    self->voice_reporting_enabled = self->clcc_supported = TRUE;
    self->epoch = 1;
}

static guint64
pecm30_ims_control_voice_epoch (MMBroadbandModemPecm30 *self, gpointer port)
{
    return !port || port == self ? self->epoch : 0;
}

static void mm_call_list_foreach (MMCallList *list, void (*visit) (MMBaseCall *, gpointer), gpointer data)
{
    for (guint index = 0; index < outgoing_count; index++) {
        if (!call_objects[index]) {
            call_objects[index] = g_object_new (G_TYPE_OBJECT, NULL);
            g_object_set_data (call_objects[index], "report", &outgoing_calls[index]);
        }
        visit (call_objects[index], data);
    }
}

static void clear_objects (void)
{
    for (guint index = 0; index < G_N_ELEMENTS (call_objects); index++)
        g_clear_object (&call_objects[index]);
    outgoing_count = 0;
}

#define g_object_get(obj, property, out, last) (*(out) = G_OBJECT (g_object_ref (obj)))
#define CALL_REPORT(call) ((MMCallInfo *) g_object_get_data (call, "report"))
#define mm_base_call_get_state(call) (CALL_REPORT (call)->state)
#define mm_base_call_get_index(call) (CALL_REPORT (call)->index)
#define mm_base_call_get_number(call) (CALL_REPORT (call)->number)
#define mm_base_call_get_direction(call) (CALL_REPORT (call)->direction)
#define mm_base_call_set_index(call, value) (CALL_REPORT (call)->index = (value))
#define MM_IFACE_MODEM_VOICE(value) (value)
static void mm_iface_modem_voice_reload_all_calls (MMIfaceModemVoice *, GAsyncReadyCallback, gpointer);
static gboolean mm_iface_modem_voice_reload_all_calls_finish (MMIfaceModemVoice *, GAsyncResult *, GError **);
static void clear_calls (gpointer data);
#define mm_3gpp_call_info_list_free(list) clear_calls (list)
#include "mm-ims-voice-pecm30.inc"
#undef g_object_get

#define mm_obj_dbg(...) ((void) 0)
#define mm_base_call_get_multiparty(call) FALSE
#define mm_base_call_set_number(call, value) g_assert_not_reached ()
#define mm_base_call_change_state(call, value, reason) (CALL_REPORT (call)->state = (value))
#define mm_base_call_incoming_refresh(call) g_assert_not_reached ()
#include "call-match.inc"

static GTask *arm_command;
static guint arm_commands;

static void mm_base_modem_at_command (MMBaseModem *modem, const gchar *command, guint timeout,
                                      gboolean cached, GAsyncReadyCallback callback, gpointer data)
{
    g_assert_cmpstr (command, ==, "+ECPI=4294967295");
    g_assert_cmpuint (timeout, ==, 10);
    g_assert_false (cached);
    arm_commands++;
    g_assert_null (arm_command);
    arm_command = g_task_new (modem, NULL, callback, data);
}

static const gchar *mm_base_modem_at_command_finish (MMBaseModem *modem, GAsyncResult *result, GError **error)
{
    return g_task_propagate_pointer (G_TASK (result), error);
}

#include "voice-events.inc"

static GTask *request;
static GAsyncResult *answer;

static void mock_query (MMIfaceModemVoice *self, GAsyncReadyCallback callback, gpointer data)
{
    g_assert_null (request);
    request = g_task_new (self, NULL, callback, data);
}

static gboolean mock_finish (MMIfaceModemVoice *self, GAsyncResult *result, GList **list, GError **error)
{
    *list = g_task_propagate_pointer (G_TASK (result), error);
    return !*error;
}

static void ready (GObject *self, GAsyncResult *result, gpointer data)
{
    g_assert_null (answer);
    answer = g_object_ref (result);
}

static void clear_calls (gpointer data)
{
    GList *list = data;
    for (GList *item = list; item; item = item->next) {
        MMCallInfo *call = item->data;
        g_free (call->number);
        g_slice_free (MMCallInfo, call);
    }
    g_list_free (list);
}

static guint snapshots;
static MMCallState last_state;

static void report_list (MMIfaceModemVoice *self, GAsyncResult *result, GTask *task)
{
    GList *calls = NULL;
    GError *error = NULL;

    if (!pecm30_voice_poll_finish (self, result, &calls, &error))
        g_task_return_error (task, error);
    else {
        snapshots++;
        last_state = calls ? ((MMCallInfo *) calls->data)->state : MM_CALL_STATE_UNKNOWN;
        clear_calls (calls);
        g_task_return_boolean (task, TRUE);
    }
    g_object_unref (task);
}

static void mm_iface_modem_voice_reload_all_calls (MMIfaceModemVoice *self, GAsyncReadyCallback callback, gpointer data)
{
    pecm30_voice_poll (self, (GAsyncReadyCallback) report_list, g_task_new (self, NULL, callback, data));
}

static gboolean mm_iface_modem_voice_reload_all_calls_finish (MMIfaceModemVoice *self, GAsyncResult *result, GError **error)
{
    return g_task_propagate_boolean (G_TASK (result), error);
}

static void notify (MMIfaceModemVoice *self, const gchar *body)
{
    g_autoptr(GRegex) pattern = g_regex_new (VOICE_PATTERN, G_REGEX_RAW, 0, NULL);
    g_autoptr(GMatchInfo) match = NULL;
    g_autofree gchar *wire = g_strdup_printf ("\r\n%s\r\n", body);
    g_assert_true (g_regex_match (pattern, wire, 0, &match));
    call_progress_received (G_OBJECT (self), match, self);
}

static void dispatch (MMIfaceModemVoice *self, gboolean started)
{
    g_assert_cmpuint (self->call_reload_source, !=, 0);
    GSource *timer = g_main_context_find_source_by_id (NULL, self->call_reload_source);
    g_assert_nonnull (timer);
    g_source_set_ready_time (timer, 0);
    while (self->call_reload_source)
        g_assert_true (g_main_context_iteration (NULL, FALSE));
    g_assert_cmpint (self->call_reload_pending, ==, started);
    g_assert_cmpint (request != NULL, ==, started);
}

static void reply (MMIfaceModemVoice *self, gint failure)
{
    g_assert_nonnull (request);
    if (failure >= 0)
        g_task_return_new_error (request, G_IO_ERROR, failure, "synthetic CLCC failure");
    else
        g_task_return_pointer (request, NULL, clear_calls);
    g_clear_object (&request);
    while (self->call_reload_pending)
        g_main_context_iteration (NULL, TRUE);
}

static MMIfaceModemVoice *start_offer (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    snapshots = 0;
    notify (self, "+EAIC: 1,\"anonymous\",129,20,7,\"\",\"\",0");
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    notify (self, "+ECPI: 1,0,0,1,1,20,\"\",,\"\"");
    dispatch (self, TRUE);
    return self;
}

typedef struct {
    gboolean completed;
    gboolean enabled;
    gint error;
} ArmOutcome;

static void arm_finished (GObject *modem, GAsyncResult *result, gpointer data)
{
    ArmOutcome *outcome = data;
    g_autoptr(GError) error = NULL;
    g_assert_false (outcome->completed);
    outcome->completed = TRUE;
    outcome->enabled = g_task_propagate_boolean (G_TASK (result), &error);
    outcome->error = error ? error->code : -1;
}

static MMIfaceModemVoice *arm_start (ArmOutcome *outcome)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    arm_commands = snapshots = 0;
    self->voice_reporting_enabled = FALSE;
    voice_enable_events (self, arm_finished, outcome);
    g_assert_nonnull (arm_command);
    return self;
}

static void arm_reply (ArmOutcome *outcome, gint failure)
{
    if (failure >= 0)
        g_task_return_new_error (arm_command, G_IO_ERROR, failure, "synthetic failure");
    else
        g_task_return_pointer (arm_command, failure == -1 ? (gpointer) "" : NULL, NULL);
    g_clear_object (&arm_command);
    while (!outcome->completed)
        g_main_context_iteration (NULL, TRUE);
}

static void arm_early (void)
{
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    notify (self, "+EAIC: 1,,129,20,31");
    notify (self, "+ECPI: 1,0,,,,20");
    notify (self, "+ECPI: 1,0,,,,20");
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_assert_cmpuint (self->ims_calls.epoch, ==, 0);
    arm_reply (&outcome, -1);
    g_assert_true (outcome.enabled);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_RINGING_IN);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_object_unref (self);
}

static void arm_seed (void)
{
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    notify (self, "+EAIC: 1,,129,20,31");
    arm_reply (&outcome, -1);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    notify (self, "+ECPI: 1,0,,,,20");
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_RINGING_IN);
    g_object_unref (self);
}

static void arm_cancel (void)
{
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    notify (self, "+EAIC: 1,,129,20,31");
    voice_disable_events (self, NULL, NULL);
    notify (self, "+ECPI: 1,0,,,,20");
    arm_reply (&outcome, -1);
    g_assert_false (self->voice_reporting_enabled);
    g_assert_cmpint (outcome.error, ==, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    outcome = (ArmOutcome) { 0 };
    voice_enable_events (self, arm_finished, &outcome);
    arm_reply (&outcome, -1);
    g_assert_true (outcome.enabled);
    g_assert_cmpuint (self->ims_calls.epoch, ==, 0);
    g_object_unref (self);
}

static void arm_repeat (void)
{
    ArmOutcome outcome = { 0 }, second = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    voice_enable_events (self, arm_finished, &second);
    while (!second.completed)
        g_main_context_iteration (NULL, TRUE);
    g_assert_cmpint (second.error, ==, G_IO_ERROR_PENDING);
    arm_reply (&outcome, -1);
    second = (ArmOutcome) { 0 };
    voice_enable_events (self, arm_finished, &second);
    while (!second.completed)
        g_main_context_iteration (NULL, TRUE);
    g_assert_true (second.enabled);
    g_assert_cmpuint (arm_commands, ==, 1);
    g_object_unref (self);
}

static void arm_missing (void)
{
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    arm_reply (&outcome, -2);
    g_assert_false (outcome.enabled);
    g_assert_cmpint (outcome.error, ==, G_IO_ERROR_FAILED);
    g_object_unref (self);
}

static void arm_scope (void)
{
    for (guint scenario = 0; scenario < 4; scenario++) {
        ArmOutcome outcome = { 0 };
        MMIfaceModemVoice *self = arm_start (&outcome);
        if (scenario == 2)
            self->epoch = 0;
        notify (self, "+EAIC: 1,,129,20,31");
        notify (self, "+ECPI: 1,0,,,,20");
        if (scenario == 1)
            self->epoch++;
        if (scenario == 3)
            notify (self, "+ECPI: 1,133");
        arm_reply (&outcome, scenario == 0 ? G_IO_ERROR_TIMED_OUT : -1);
        g_assert_cmpint (outcome.enabled, ==, scenario != 0);
        g_assert_cmpuint (self->call_reload_source, ==, 0);
        g_assert_cmpint (self->ims_calls.slots[0].state, ==, MM_CALL_STATE_UNKNOWN);
        g_object_unref (self);
    }
}

static void arm_dispose (void)
{
    ArmOutcome outcome = { 0 }, second = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    notify (self, "+EAIC: 1,,129,20,31");
    notify (self, "+ECPI: 1,0,,,,20");
    self->voice_disposed = TRUE;
    pecm30_voice_disarm (self);
    pecm30_voice_disarm (self);
    arm_reply (&outcome, -1);
    g_assert_false (self->voice_reporting_enabled);
    g_assert_cmpint (outcome.error, ==, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    voice_enable_events (self, arm_finished, &second);
    while (!second.completed)
        g_main_context_iteration (NULL, TRUE);
    g_assert_cmpint (second.error, ==, G_IO_ERROR_CANCELLED);
    g_assert_cmpuint (arm_commands, ==, 1);
    g_object_unref (self);
}

static void arm_rebind (void)
{
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    notify (self, "+EAIC: 1,,129,20,31");
    notify (self, "+ECPI: 1,0,,,,20");
    notify (self, "+ECPI: 1,6,,,,20");
    self->epoch++;
    notify (self, "+ECPI: 1,131,,,,20");
    notify (self, "+EAIC: 2,,129,20,42");
    notify (self, "+ECPI: 2,0,,,,20");
    notify (self, "+ECPI: 2,6,,,,20");
    g_assert_false (self->voice_reporting_enabled);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    arm_reply (&outcome, -1);
    g_assert_true (outcome.enabled);
    g_assert_cmpint (self->ims_calls.slots[0].state, ==, MM_CALL_STATE_UNKNOWN);
    g_assert_cmpint (self->ims_calls.slots[1].state, ==, MM_CALL_STATE_ACTIVE);
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_ACTIVE);
    g_object_unref (self);
}

static void reload_incoming (void)
{
    MMIfaceModemVoice *self = start_offer ();
    reply (self, G_IO_ERROR_TIMED_OUT);
    g_assert_cmpuint (snapshots, ==, 0);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_RINGING_IN);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_object_unref (self);
}

static void reload_release (void)
{
    MMIfaceModemVoice *self = start_offer ();
    reply (self, -1);
    notify (self, "+ECPI: 1,6,,,,20");
    dispatch (self, TRUE);
    reply (self, -1);
    notify (self, "+ECPI: 1,133");
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_ACTIVE);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 3);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_UNKNOWN);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_object_unref (self);
}

static void reload_bound (void)
{
    MMIfaceModemVoice *self = start_offer ();
    const guint delays[] = { 250, 750 };
    for (guint retry = 0; retry < G_N_ELEMENTS (delays); retry++) {
        gint64 start = g_get_monotonic_time ();
        reply (self, G_IO_ERROR_FAILED);
        g_assert_cmpuint (self->call_reload_source, !=, 0);
        while (!request)
            g_main_context_iteration (NULL, TRUE);
        gint64 elapsed = g_get_monotonic_time () - start;
        g_assert_cmpint (elapsed, >=, (delays[retry] - 2) * 1000);
        g_assert_cmpint (elapsed, <, (delays[retry] + 500) * 1000);
        g_test_message ("retry %u after %" G_GINT64_FORMAT " us", retry + 1, elapsed);
    }
    reply (self, G_IO_ERROR_TIMED_OUT);
    g_assert_cmpuint (snapshots, ==, 0);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    notify (self, "+ECPI: 1,0,,,,20");
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    notify (self, "+ECPI: 1,133");
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_object_unref (self);
}

static void reload_superseded (void)
{
    MMIfaceModemVoice *self = start_offer ();
    reply (self, G_IO_ERROR_FAILED);
    guint old = self->call_reload_source;
    g_assert_cmpuint (old, !=, 0);
    notify (self, "+ECPI: 1,6,,,,20");
    g_assert_null (g_main_context_find_source_by_id (NULL, old));
    dispatch (self, TRUE);
    notify (self, "+ECPI: 1,133");
    notify (self, "+ECPI: 1,133");
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 0);
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_UNKNOWN);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_object_unref (self);
}

static void reload_scope (void)
{
    for (guint scenario = 0; scenario < 5; scenario++) {
        MMIfaceModemVoice *self = start_offer ();
        reply (self, scenario == 4 ? G_IO_ERROR_CANCELLED : G_IO_ERROR_FAILED);
        if (scenario < 4) {
            if (scenario == 0)
                self->epoch++;
            else if (scenario == 1)
                self->epoch = 0;
            else if (scenario == 2)
                self->clcc_supported = FALSE;
            else
                self->voice_reporting_enabled = FALSE;
            dispatch (self, FALSE);
        }
        g_assert_cmpuint (snapshots, ==, 0);
        g_assert_cmpuint (self->call_reload_source, ==, 0);
        g_object_unref (self);
    }
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    notify (self, "+ECPI: 1,6,,,,20");
    dispatch (self, TRUE);
    reply (self, G_IO_ERROR_FAILED);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    g_object_unref (self);
}

static GList *complete (MMIfaceModemVoice *self, GList *parent, gint expected)
{
    g_autoptr(GError) error = NULL;
    GList *list = NULL;
    if (expected == G_IO_ERROR_FAILED)
        g_task_return_new_error (request, G_IO_ERROR, G_IO_ERROR_FAILED, "mock CLCC failure");
    else
        g_task_return_pointer (request, parent, clear_calls);
    g_clear_object (&request);
    while (!answer)
        g_main_context_iteration (NULL, TRUE);
    gboolean success = pecm30_voice_poll_finish (self, answer, &list, &error);
    g_clear_object (&answer);
    if (expected < 0) {
        g_assert_no_error (error);
        g_assert_true (success);
    } else {
        g_assert_false (success);
        g_assert_null (list);
        g_assert_error (error, G_IO_ERROR, expected);
    }
    return list;
}

static void expect_number (MMIfaceModemVoice *self, MMCallState state, MMCallDirection direction,
                           const gchar *number)
{
    pecm30_voice_poll (self, ready, NULL);
    GList *list = complete (self, NULL, -1);
    if (state == MM_CALL_STATE_UNKNOWN)
        g_assert_null (list);
    else {
        g_assert_cmpuint (g_list_length (list), ==, 1);
        MMCallInfo *report = list->data;
        g_assert_cmpuint (report->index, ==, 1);
        g_assert_cmpuint (report->state, ==, state);
        g_assert_cmpuint (report->direction, ==, direction);
        g_assert_cmpstr (report->number, ==, number);
    }
    clear_calls (list);
}

static void expect (MMIfaceModemVoice *self, MMCallState state, MMCallDirection direction)
{
    expect_number (self, state, direction, NULL);
}

static gboolean receive (MMIfaceModemVoice *self, gboolean known, const gchar *body)
{
    g_autoptr(GRegex) pattern = g_regex_new (VOICE_PATTERN, G_REGEX_RAW, 0, NULL);
    g_autoptr(GMatchInfo) match = NULL;
    g_autofree gchar *wire = g_strdup_printf ("\r\n%s\r\n", body);
    g_autoptr(GObject) foreign = g_object_new (G_TYPE_OBJECT, NULL);
    g_assert_true (g_regex_match (pattern, wire, 0, &match));
    return pecm30_voice_observe (self, known ? G_OBJECT (self) : foreign, match);
}

static void outgoing (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const guint events[] = { 130, 2, 6, 131, 132, 133 };
    const MMCallState states[] = { MM_CALL_STATE_DIALING, MM_CALL_STATE_RINGING_OUT, MM_CALL_STATE_ACTIVE,
                                  MM_CALL_STATE_HELD, MM_CALL_STATE_ACTIVE, MM_CALL_STATE_UNKNOWN };
    for (guint index = 0; index < G_N_ELEMENTS (events); index++) {
        g_autofree gchar *wire = g_strdup_printf ("+ECPI: 1,%u,0,0,0,20,\"anonymous\",129,\"a,b\",0", events[index]);
        g_assert_true (receive (self, TRUE, wire));
        guint64 revision = self->ims_calls.revision;
        receive (self, TRUE, wire);
        g_assert_cmpuint (revision, ==, self->ims_calls.revision);
        expect (self, states[index], MM_CALL_DIRECTION_OUTGOING);
    }
    g_object_unref (self);
}

static void incoming (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const gchar *ring = "+ECPI: 1,0,0,1,1,20,\"13800000000\",129,\"<tel:13800000000>\"";
    g_assert_true (receive (self, TRUE, ring));
    expect_number (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING, "13800000000");
    receive (self, TRUE, ring);
    expect_number (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING, "13800000000");
    receive (self, TRUE, "+ECPI: 1,6,0,1,1,20,\"13800000000\",129,\"<tel:13800000000>\"");
    expect_number (self, MM_CALL_STATE_ACTIVE, MM_CALL_DIRECTION_INCOMING, "13800000000");
    g_assert_false (receive (self, TRUE, "+EAIC: 2,\"\",129,20,8"));
    receive (self, TRUE, "+ECPI: 2,0,0,0,1,20");
    pecm30_voice_poll (self, ready, NULL);
    GList *list = complete (self, NULL, -1);
    g_assert_cmpuint (g_list_length (list), ==, 2);
    g_assert_cmpuint (((MMCallInfo *) list->next->data)->state, ==, MM_CALL_STATE_WAITING);
    clear_calls (list);
    receive (self, TRUE, "+ECPI: 2,133,,,,20");
    receive (self, TRUE, "+ECPI: 1,133,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    g_object_unref (self);
}

static void outgoing_dial (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);

    /* Wire formats captured from the target firmware during a real outgoing call. */
    g_assert_true (receive (self, TRUE, "+ECPI: 1,130,0,0,0,0,\"13800000000\",129,\"\""));
    expect_number (self, MM_CALL_STATE_DIALING, MM_CALL_DIRECTION_OUTGOING, "13800000000");
    g_assert_true (receive (self, TRUE, "+ECPI: 1,2,1,1,0,20,\"13800000000\",129,\"\",0"));
    expect_number (self, MM_CALL_STATE_RINGING_OUT, MM_CALL_DIRECTION_OUTGOING, "13800000000");
    g_assert_true (receive (self, TRUE, "+ECPI: 1,6,0,1,1,20,\"13800000000\",129,\"<tel:13800000000>\""));
    expect_number (self, MM_CALL_STATE_ACTIVE, MM_CALL_DIRECTION_OUTGOING, "13800000000");
    g_assert_true (receive (self, TRUE, "+ECPI: 1,133,0,0,0,20,\"13800000000\",129,\"\",16"));
    g_assert_cmpstr (self->ims_calls.slots[0].number, ==, "");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    g_object_unref (self);
}

static void incoming_seed (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);

    receive (self, TRUE, "+EAIC: 1,\"13800000000\",129,20,3");
    g_assert_cmpuint (self->ims_calls.slots[0].state, ==, MM_CALL_STATE_UNKNOWN);
    g_assert_true (receive (self, TRUE, "+ECPI: 1,0,,,,20"));
    expect_number (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING, "13800000000");
    receive (self, TRUE, "+ECPI: 1,133,,,,20");
    g_assert_cmpstr (self->ims_calls.slots[0].number, ==, "");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    /* A number that is not digits or a leading plus is ignored. */
    receive (self, TRUE, "+EAIC: 1,\"anonymous\",129,20,4");
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void expiry (void)
{
    Pecm30VoiceCalls calls = { 0 };
    const gchar *seed = "\r\n+EAIC: 1,,129,20,0\r\n";
    const gchar *ring = "\r\n+ECPI: 1,0,,,,20\r\n";
    gint64 start = G_USEC_PER_SEC;

    g_assert_false (pecm30_voice_event (&calls, 1, seed, start));
    guint64 revision = calls.revision;
    g_assert_false (pecm30_voice_event (&calls, 1, seed, start + 29 * G_USEC_PER_SEC));
    g_assert_cmpuint (revision, ==, calls.revision);
    g_assert_false (pecm30_voice_event (&calls, 1, ring, start + 30 * G_USEC_PER_SEC));
    g_assert_false (pecm30_voice_event (&calls, 1, seed, start + 31 * G_USEC_PER_SEC));
    g_assert_false (pecm30_voice_event (&calls, 1, ring, start + 32 * G_USEC_PER_SEC));
    g_assert_false (pecm30_voice_event (&calls, 1, seed, start + 90 * G_USEC_PER_SEC));
    g_assert_true (pecm30_voice_event (&calls, 1, ring, start + 91 * G_USEC_PER_SEC));
    g_assert_true (pecm30_voice_event (&calls, 1, "\r\n+ECPI: 1,133,,,,20\r\n", start + 300 * G_USEC_PER_SEC));
    g_assert_false (pecm30_voice_event (&calls, 1, seed, start + 301 * G_USEC_PER_SEC));
    g_assert_false (pecm30_voice_event (&calls, 1, ring, start + 302 * G_USEC_PER_SEC));
}

static void replay (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const gchar *first = "+EAIC: 1,\"anonymous\",129,20,7";
    const gchar *second = "+EAIC: 1,,129,20,1,,,0";

    for (guint scenario = 0; scenario < 3; scenario++) {
        self->epoch++;
        receive (self, TRUE, first);
        if (scenario != 0)
            receive (self, TRUE, "+ECPI: 1,0,,,,20");
        receive (self, TRUE, scenario == 2 ? "+ECPI: 1,6,,,,21" : "+ECPI: 1,133,,,,20");
        receive (self, TRUE, "+EAIC: 1,,145,20,007");
        receive (self, TRUE, "+ECPI: 1,0,,,,20");
        expect (self, MM_CALL_STATE_UNKNOWN, 0);
        receive (self, TRUE, second);
        receive (self, TRUE, "+ECPI: 1,0,,,,20");
        expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
        receive (self, TRUE, "+ECPI: 1,133,,,,20");
        receive (self, TRUE, first);
        receive (self, TRUE, "+ECPI: 1,0,,,,20");
        expect (self, MM_CALL_STATE_UNKNOWN, 0);
    }
    self->epoch++;
    receive (self, TRUE, first);
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void clcc_error (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    GError *error = NULL;
    GList *list = NULL;

    receive (self, TRUE, "+ECPI: 1,0,0,1,1,20");
    pecm30_voice_poll (self, ready, NULL);
    g_assert_nonnull (request);
    g_task_return_new_error (request, MM_MOBILE_EQUIPMENT_ERROR, MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN,
                             "synthetic bare ERROR for +CLCC");
    g_clear_object (&request);
    while (!answer)
        g_main_context_iteration (NULL, TRUE);
    g_assert_true (pecm30_voice_poll_finish (self, answer, &list, &error));
    g_assert_no_error (error);
    g_assert_cmpuint (g_list_length (list), ==, 1);
    g_assert_cmpuint (((MMCallInfo *) list->data)->state, ==, MM_CALL_STATE_RINGING_IN);
    clear_calls (list);
    g_clear_object (&answer);

    /* Without any live IMS slot the same equipment error is still fatal. */
    receive (self, TRUE, "+ECPI: 1,133");
    pecm30_voice_poll (self, ready, NULL);
    g_assert_nonnull (request);
    g_task_return_new_error (request, MM_MOBILE_EQUIPMENT_ERROR, MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN,
                             "synthetic bare ERROR for +CLCC");
    g_clear_object (&request);
    while (!answer)
        g_main_context_iteration (NULL, TRUE);
    g_assert_false (pecm30_voice_poll_finish (self, answer, &list, &error));
    g_assert_error (error, MM_MOBILE_EQUIPMENT_ERROR, MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN);
    g_clear_error (&error);
    g_clear_object (&answer);
    g_object_unref (self);
}

static GList *active_clcc (guint index)
{
    MMCallInfo *report = g_slice_new0 (MMCallInfo);
    report->index = index;
    report->direction = MM_CALL_DIRECTION_OUTGOING;
    report->state = MM_CALL_STATE_ACTIVE;
    return g_list_append (NULL, report);
}

static void takeover (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const gchar *seed = "+EAIC: 1,,129,20,3";

    receive (self, TRUE, seed);
    pecm30_voice_poll (self, ready, NULL);
    GList *list = complete (self, active_clcc (1), -1);
    g_assert_cmpuint (g_list_length (list), ==, 1);
    clear_calls (list);
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    receive (self, TRUE, seed);
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    receive (self, TRUE, "+EAIC: 1,,129,20,4");
    pecm30_voice_poll (self, ready, NULL);
    complete (self, NULL, G_IO_ERROR_FAILED);
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void waiting (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    receive (self, TRUE, "+EAIC: 1,,129,20,9");
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    pecm30_voice_poll (self, ready, NULL);
    GList *list = complete (self, active_clcc (2), -1);
    g_assert_cmpuint (g_list_length (list), ==, 2);
    MMCallInfo *report = list->next->data;
    g_assert_cmpuint (report->index, ==, 1);
    g_assert_cmpuint (report->state, ==, MM_CALL_STATE_WAITING);
    g_assert_null (report->number);
    clear_calls (list);
    g_object_unref (self);
}

static void expect_pair (MMIfaceModemVoice *self, GList *parent, MMCallState expected)
{
    pecm30_voice_poll (self, ready, NULL);
    GList *list = complete (self, parent, -1);
    g_assert_cmpuint (g_list_length (list), ==, 2);
    MMCallInfo *first = list->data;
    MMCallInfo *incoming = first->index == 1 ? first : list->next->data;
    g_assert_cmpuint (incoming->index, ==, 1);
    g_assert_cmpint (incoming->state, ==, expected);
    g_assert_null (incoming->number);
    clear_calls (list);
}

static void waiting_transitions (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    receive (self, TRUE, "+EAIC: 1,,129,20,1");
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    receive (self, TRUE, "+ECPI: 2,130,,,,20");
    expect_pair (self, NULL, MM_CALL_STATE_RINGING_IN);
    receive (self, TRUE, "+ECPI: 2,6,,,,20");
    expect_pair (self, NULL, MM_CALL_STATE_WAITING);
    receive (self, TRUE, "+ECPI: 2,131,,,,20");
    expect_pair (self, NULL, MM_CALL_STATE_RINGING_IN);
    receive (self, TRUE, "+ECPI: 2,132,,,,20");
    expect_pair (self, NULL, MM_CALL_STATE_WAITING);
    receive (self, TRUE, "+ECPI: 2,133");
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void waiting_takeover (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    receive (self, TRUE, "+ECPI: 2,130,,,,20");
    receive (self, TRUE, "+ECPI: 2,6,,,,20");
    receive (self, TRUE, "+EAIC: 1,,129,20,1");
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect_pair (self, NULL, MM_CALL_STATE_WAITING);
    GList *parent = active_clcc (2);
    ((MMCallInfo *) parent->data)->state = MM_CALL_STATE_HELD;
    expect_pair (self, parent, MM_CALL_STATE_RINGING_IN);
    expect_pair (self, active_clcc (2), MM_CALL_STATE_WAITING);
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void seed_race (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const gchar *seed = "+EAIC: 1,,129,20,3";

    self->call_reload_pending = TRUE;
    pecm30_voice_poll (self, ready, NULL);
    g_assert_true (receive (self, TRUE, seed));
    complete (self, active_clcc (1), G_IO_ERROR_CANCELLED);
    pecm30_voice_poll (self, ready, NULL);
    g_assert_false (receive (self, TRUE, seed));
    g_assert_false (receive (self, FALSE, "+EAIC: 1,,129,20,4"));
    g_assert_null (complete (self, NULL, -1));
    self->call_reload_pending = FALSE;
    receive (self, TRUE, "+ECPI: 1,0,,,,20");
    expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
    g_object_unref (self);
}

static void release (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    const gchar *events[] = { "+ECPI: 1,133", "+ECPI: 1,133,,,,", "+ECPI: 1,133,,,,,\"anonymous\",129,,16" };

    for (guint index = 0; index < G_N_ELEMENTS (events); index++) {
        self->epoch++;
        receive (self, TRUE, "+EAIC: 1,,129,20,1");
        receive (self, TRUE, "+ECPI: 1,0,,,,20");
        receive (self, TRUE, "+ECPI: 2,133");
        receive (self, TRUE, "+ECPI: 1,133,,,,invalid");
        receive (self, TRUE, "+ECPI: 1,133,invalid");
        receive (self, TRUE, "+ECPI: 1,6");
        receive (self, FALSE, events[index]);
        expect (self, MM_CALL_STATE_RINGING_IN, MM_CALL_DIRECTION_INCOMING);
        receive (self, TRUE, events[index]);
        expect (self, MM_CALL_STATE_UNKNOWN, 0);
    }
    g_object_unref (self);
}

static void invalid (void)
{
    Pecm30VoiceCalls calls = { 0 };
    const gchar *bad[] = {
        "+ECPI: 1,130,,,,20", "\r\n+ECPI: 1,130,,,,20\r\nOK\r\n", "\r\n+ECPI: 8,130,,,,20\r\n",
        "\r\n+ECPI: 0,130,,,,20\r\n", "\r\n+ECPI: -1,130,,,,20\r\n", "\r\n+ECPI: 1,130,,,,0\r\n",
        "\r\n+ECPI: 1,130,,,,21\r\n", "\r\n+ECPI: 1,130,,,,20,\"a,b\"x\r\n", "\r\n+ECPI: 1,130,,,,20,\"x\r\n",
        "\r\n+ECPI: 1,130,0,0,0,20,1,2,3,4,5\r\n", "\r\n+ECPI: 1,130,,,,4294967316\r\n",
        "\r\n+ECPI: 1,130,bad,0,0,20\r\n",
        "\r\n+ECPI: 1,6,,,,20\r\n", "\r\n+ECPI: 1,135,,,,20\r\n", "\r\n+EAIC: 1,,129,20,x\r\n"
    };
    for (guint index = 0; index < G_N_ELEMENTS (bad); index++)
        g_assert_false (pecm30_voice_event (&calls, 1, bad[index], 100));
    g_assert_false (pecm30_voice_event (&calls, 1, "\r\n+EAIC: 1,,129,20,4\r\n", 100));
    g_assert_false (pecm30_voice_event (&calls, 1, "\r\n+ECPI: 1,0,,,,20\r\n", 100 + 30 * G_USEC_PER_SEC));
    g_assert_cmpuint (calls.slots[0].state, ==, MM_CALL_STATE_UNKNOWN);
}

static void ownership (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    receive (self, FALSE, "+ECPI: 1,130,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    receive (self, TRUE, "+ECPI: 1,6,,,,20");
    receive (self, TRUE, "+ECPI: 1,2,,,,20");
    expect (self, MM_CALL_STATE_ACTIVE, MM_CALL_DIRECTION_OUTGOING);
    self->epoch++;
    receive (self, TRUE, "+ECPI: 1,132,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    receive (self, TRUE, "+ECPI: 1,6,,,,21");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    self->epoch = 0;
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    g_object_unref (self);
}

static void conflicts (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    for (guint index = 0; index < 3; index++) {
        MMCallInfo *clcc = g_slice_new0 (MMCallInfo);
        clcc->index = index == 0 ? 2 : 1;
        clcc->direction = index == 2 ? MM_CALL_DIRECTION_INCOMING : MM_CALL_DIRECTION_OUTGOING;
        clcc->state = MM_CALL_STATE_ACTIVE;
        pecm30_voice_poll (self, ready, NULL);
        GList *list = complete (self, g_list_append (NULL, clcc), -1);
        g_assert_cmpuint (g_list_length (list), ==, index == 0 ? 2 : 1);
        g_assert_true (list->data == clcc);
        g_assert_cmpuint (clcc->state, ==, MM_CALL_STATE_ACTIVE);
        clear_calls (list);
        if (index == 1) {
            expect (self, MM_CALL_STATE_UNKNOWN, 0);
            receive (self, TRUE, "+ECPI: 1,130,,,,20");
        }
    }
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    g_object_unref (self);
}

static void binding (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    for (guint scenario = 0; scenario < 6; scenario++) {
        self->epoch++;
        outgoing_count = 2;
        outgoing_calls[0] = (MMCallInfo) { .state = MM_CALL_STATE_DIALING, .direction = MM_CALL_DIRECTION_OUTGOING,
                                           .number = scenario == 1 ? "0002" : "0001" };
        outgoing_calls[1] = outgoing_calls[0];
        outgoing_calls[1].index = scenario == 2 ? 1 : scenario == 3 ? 0 : 2;
        if (scenario == 4)
            outgoing_calls[0].direction = MM_CALL_DIRECTION_INCOMING;
        receive (self, TRUE, "+ECPI: 1,130,,,,20,\"anonymous\"");
        g_assert_cmpuint (outgoing_calls[0].index, ==, 0);
        receive (self, TRUE, scenario == 5 ? "+ECPI: 1,2,,,,20,\"0001@invalid\"" : "+ECPI: 1,2,,,,20,\"0001\"");
        g_assert_cmpuint (outgoing_calls[0].index, ==, scenario == 0 ? 1 : 0);
        g_assert_cmpuint (outgoing_calls[0].state, ==, MM_CALL_STATE_DIALING);
        if (scenario == 0 || scenario == 2 || scenario == 4)
            expect_number (self, MM_CALL_STATE_RINGING_OUT, MM_CALL_DIRECTION_OUTGOING, "0001");
        else {
            pecm30_voice_poll (self, ready, NULL);
            complete (self, NULL, G_IO_ERROR_BUSY);
        }
    }
    clear_objects ();
    g_object_unref (self);
}

static void ambiguous_fallback (gconstpointer data)
{
    const gchar *scenario = data;
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    gboolean collision = g_str_equal (scenario, "occupied");
    gboolean duplicate = g_str_equal (scenario, "ambiguous");
    MMCallInfo report = { .index = 1, .direction = MM_CALL_DIRECTION_OUTGOING, .state = MM_CALL_STATE_DIALING };

    outgoing_count = duplicate ? 2 : 1;
    outgoing_calls[0] = (MMCallInfo) { .direction = collision ? MM_CALL_DIRECTION_INCOMING : MM_CALL_DIRECTION_OUTGOING,
        .index = collision ? 1 : 0, .state = collision ? MM_CALL_STATE_ACTIVE : MM_CALL_STATE_DIALING, .number = "0002" };
    outgoing_calls[1] = outgoing_calls[0];
    receive (self, TRUE, duplicate ? "+ECPI: 1,130,,,,20,\"0002\"" :
             g_str_equal (scenario, "anonymous") ? "+ECPI: 1,130,,,,20" : "+ECPI: 1,130,,,,20,\"0001\"");
    if (!collision) {
        Pecm30VoiceBinding binding = { .hint.index = 1 };
        pecm30_voice_lookup (self, &binding);
        g_assert_cmpuint (outgoing_calls[0].index, ==, 0);
        g_assert_true (match_single_call_info (self, &report, call_objects[0]));
        g_assert_cmpuint (outgoing_calls[0].index, ==, 1);
        outgoing_calls[0].index = 0;
    }
    pecm30_voice_poll (self, ready, NULL);
    complete (self, NULL, G_IO_ERROR_BUSY);
    g_assert_cmpuint (outgoing_calls[0].index, ==, collision ? 1 : 0);
    g_assert_cmpuint (outgoing_calls[0].state, ==, collision ? MM_CALL_STATE_ACTIVE : MM_CALL_STATE_DIALING);
    pecm30_voice_poll (self, ready, NULL);
    GList *accepted = complete (self, active_clcc (1), -1);
    g_assert_cmpuint (g_list_length (accepted), ==, 1);
    clear_calls (accepted);
    clear_objects ();
    g_object_unref (self);
}

static void fallback_recovery (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    outgoing_count = 1;
    outgoing_calls[0] = (MMCallInfo) { .state = MM_CALL_STATE_DIALING,
                                      .direction = MM_CALL_DIRECTION_OUTGOING, .number = "0001" };
    snapshots = 0;
    notify (self, "+ECPI: 1,130,,,,20");
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 0);
    g_assert_true (self->call_reload_retry);
    g_assert_cmpuint (outgoing_calls[0].index, ==, 0);
    notify (self, "+ECPI: 1,2,,,,20,\"0001\"");
    g_assert_cmpuint (outgoing_calls[0].index, ==, 1);
    dispatch (self, TRUE);
    reply (self, -1);
    g_assert_cmpuint (snapshots, ==, 1);
    g_assert_cmpint (last_state, ==, MM_CALL_STATE_RINGING_OUT);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    clear_objects ();
    g_object_unref (self);
}

static void fallback_parent_priority (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    GList *accepted;

    outgoing_count = 1;
    outgoing_calls[0] = (MMCallInfo) { .state = MM_CALL_STATE_DIALING,
                                      .direction = MM_CALL_DIRECTION_OUTGOING, .number = "0001" };
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    receive (self, TRUE, "+ECPI: 2,130,,,,20");
    pecm30_voice_poll (self, ready, NULL);
    complete (self, active_clcc (2), G_IO_ERROR_BUSY);
    g_assert_cmpint (self->ims_calls.slots[1].state, ==, MM_CALL_STATE_UNKNOWN);
    outgoing_calls[0].state = MM_CALL_STATE_TERMINATED;
    pecm30_voice_poll (self, ready, NULL);
    accepted = complete (self, active_clcc (3), -1);
    g_assert_cmpuint (g_list_length (accepted), ==, 2);
    g_assert_cmpuint (((MMCallInfo *) accepted->data)->index, ==, 3);
    g_assert_cmpuint (((MMCallInfo *) accepted->next->data)->index, ==, 1);
    clear_calls (accepted);
    clear_objects ();
    g_object_unref (self);
}

static void apply_snapshot (MMBaseCall *call, gpointer data)
{
    report_all_calls_foreach (call, data);
}

static void fast_outgoing (gconstpointer data)
{
    const gchar *scenario = data;
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    gboolean owned = g_str_equal (scenario, "owner");
    gboolean other = g_str_equal (scenario, "other");
    gboolean parent = other || g_str_equal (scenario, "parent");
    gboolean expired = g_str_equal (scenario, "expired");
    gboolean released = g_str_equal (scenario, "release");
    gboolean late = g_str_equal (scenario, "late");
    gboolean ringing = g_str_equal (scenario, "ring");
    MMCallInfo *dial = &outgoing_calls[0];
    ReportAllCallsForeachContext report = { .self = self };

    outgoing_count = owned ? 2 : 1;
    *dial = (MMCallInfo) { .state = MM_CALL_STATE_DIALING, .direction = MM_CALL_DIRECTION_OUTGOING, .number = "0001" };
    outgoing_calls[1] = (MMCallInfo) { .index = 1, .state = MM_CALL_STATE_RINGING_OUT,
                                       .direction = MM_CALL_DIRECTION_OUTGOING, .number = "0002" };
    if (g_str_equal (scenario, "retry")) {
        snapshots = 0;
        notify (self, "+ECPI: 1,130,,,,20");
        notify (self, "+ECPI: 1,2,,,,20");
        for (guint attempt = 0; attempt < 3; attempt++) {
            dispatch (self, TRUE);
            reply (self, -1);
            g_assert_cmpuint (snapshots, ==, 0);
        }
        g_assert_cmpuint (self->call_reload_source, ==, 0);
        g_assert_cmpuint (dial->index, ==, 0);
        notify (self, "+ECPI: 1,6,,,,20,\"0001\"");
        dispatch (self, TRUE);
        reply (self, -1);
        g_assert_cmpuint (dial->index, ==, 1);
        g_assert_cmpuint (snapshots, ==, 1);
        g_assert_cmpint (last_state, ==, MM_CALL_STATE_ACTIVE);
        g_assert_cmpuint (self->call_reload_source, ==, 0);
        clear_objects ();
        g_object_unref (self);
        return;
    }
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    receive (self, TRUE, late ? "+ECPI: 1,2,,,,20" : "+ECPI: 1,2,,,,20,\"0002\"");
    if (!ringing && !late)
        receive (self, TRUE, "+ECPI: 1,6,,,,20");
    if (g_str_equal (scenario, "held"))
        receive (self, TRUE, "+ECPI: 1,131,,,,20");
    if (released)
        receive (self, TRUE, "+ECPI: 1,133");
    if (expired)
        self->epoch++;
    g_assert_cmpuint (dial->index, ==, 0);
    if (!owned && !parent && !expired && !released) {
        MMCallInfo anonymous = { .index = 1, .direction = MM_CALL_DIRECTION_OUTGOING,
                                 .state = self->ims_calls.slots[0].state };
        report.call_info_list = g_list_append (NULL, &anonymous);
        mm_call_list_foreach (G_OBJECT (self), apply_snapshot, &report);
        g_assert_cmpint (dial->state, ==, MM_CALL_STATE_TERMINATED);
        g_assert_nonnull (report.call_info_list);
        g_list_free (report.call_info_list);
        dial->state = MM_CALL_STATE_DIALING;
        pecm30_voice_poll (self, ready, NULL);
        complete (self, NULL, G_IO_ERROR_BUSY);
        g_assert_cmpint (dial->state, ==, MM_CALL_STATE_DIALING);
        g_assert_cmpuint (dial->index, ==, 0);
        if (late)
            receive (self, TRUE, "+ECPI: 1,6,,,,20,\"0001\"");
    }
    if (owned || parent || expired || released || late) {
        GList *clcc = parent ? active_clcc (other ? 2 : 1) : NULL;
        if (parent)
            ((MMCallInfo *) clcc->data)->number = g_strdup ("0001");
        pecm30_voice_poll (self, ready, NULL);
        GList *accepted = complete (self, clcc, -1);
        report.call_info_list = g_list_copy (accepted);
        mm_call_list_foreach (G_OBJECT (self), apply_snapshot, &report);
        if (other) {
            g_assert_cmpuint (g_list_length (report.call_info_list), ==, 1);
            g_assert_cmpuint (((MMCallInfo *) report.call_info_list->data)->index, ==, 1);
            g_list_free (report.call_info_list);
        } else
            g_assert_null (report.call_info_list);
        g_assert_cmpint (dial->state, ==, (parent || late) ? MM_CALL_STATE_ACTIVE : MM_CALL_STATE_TERMINATED);
        g_assert_cmpuint (dial->index, ==, other ? 2 : (parent || late) ? 1 : 0);
        if (owned)
            g_assert_cmpint (outgoing_calls[1].state, ==, MM_CALL_STATE_ACTIVE);
        clear_calls (accepted);
    }
    clear_objects ();
    g_object_unref (self);
}

static void arm_outgoing (gconstpointer data)
{
    const gchar *scenario = data;
    ArmOutcome outcome = { 0 };
    MMIfaceModemVoice *self = arm_start (&outcome);
    gboolean ringing = g_str_equal (scenario, "ring");
    gboolean late = g_str_equal (scenario, "late");
    gboolean active = g_str_equal (scenario, "active");

    outgoing_count = 1;
    outgoing_calls[0] = (MMCallInfo) { .state = MM_CALL_STATE_DIALING, .direction = MM_CALL_DIRECTION_OUTGOING,
                                       .number = "0001" };
    notify (self, late ? "+ECPI: 1,130,,,,20" : "+ECPI: 1,130,,,,20,\"0001\"");
    notify (self, late ? "+ECPI: 1,2,,,,20,\"0001\"" : "+ECPI: 1,2,,,,20");
    if (!ringing)
        notify (self, "+ECPI: 1,6,,,,20");
    g_assert_cmpuint (outgoing_calls[0].index, ==, 0);
    g_assert_cmpuint (self->call_reload_source, ==, 0);
    if (g_str_equal (scenario, "replace"))
        g_clear_object (&call_objects[0]);
    else if (g_str_equal (scenario, "collision")) {
        outgoing_calls[1] = outgoing_calls[0];
        outgoing_count = 2;
    } else if (g_str_equal (scenario, "claimed")) {
        outgoing_calls[1] = outgoing_calls[0];
        outgoing_calls[1].index = 1;
        outgoing_count = 2;
    } else if (g_str_equal (scenario, "number")) {
        GParamSpec *property = g_param_spec_string ("number", "number", "number", NULL, G_PARAM_READABLE);
        outgoing_calls[0].number = "0002";
        if (call_objects[0])
            g_signal_emit_by_name (call_objects[0], "notify::number", property);
        g_param_spec_unref (property);
    } else if (g_str_equal (scenario, "release")) {
        notify (self, "+ECPI: 1,133");
        notify (self, "+ECPI: 1,130,,,,20");
    } else if (g_str_equal (scenario, "duplicate"))
        notify (self, "+ECPI: 2,130,,,,20,\"0001\"");
    else if (g_str_equal (scenario, "epoch"))
        self->epoch++;
    else if (g_str_equal (scenario, "cancel"))
        voice_disable_events (self, NULL, NULL);
    arm_reply (&outcome, g_str_equal (scenario, "fail") ? G_IO_ERROR_FAILED : -1);
    g_assert_cmpuint (outgoing_calls[0].index, ==, (ringing || active || late) ? 1 : 0);
    if (ringing || active || late) {
        MMCallInfo report = { .index = 1, .direction = MM_CALL_DIRECTION_OUTGOING,
                              .state = ringing ? MM_CALL_STATE_RINGING_OUT : MM_CALL_STATE_ACTIVE };
        outgoing_calls[0].index = 0;
        g_assert_false (match_single_call_info (self, &report, call_objects[0]));
        outgoing_calls[0].index = 1;
        g_assert_true (match_single_call_info (self, &report, call_objects[0]));
        g_assert_cmpint (outgoing_calls[0].state, ==, report.state);
        dispatch (self, TRUE);
        reply (self, -1);
        g_assert_cmpint (last_state, ==, ringing ? MM_CALL_STATE_RINGING_OUT : MM_CALL_STATE_ACTIVE);
    }
    pecm30_voice_disarm (self);
    clear_objects ();
    g_object_unref (self);
}

static void races (void)
{
    MMIfaceModemVoice *self = g_object_new (fixture_get_type (), NULL);
    pecm30_voice_poll (self, ready, NULL);
    receive (self, TRUE, "+ECPI: 1,130,,,,20");
    complete (self, NULL, G_IO_ERROR_CANCELLED);
    pecm30_voice_poll (self, ready, NULL);
    complete (self, NULL, G_IO_ERROR_FAILED);
    expect (self, MM_CALL_STATE_DIALING, MM_CALL_DIRECTION_OUTGOING);
    pecm30_voice_poll (self, ready, NULL);
    receive (self, TRUE, "+ECPI: 1,133,,,,20");
    complete (self, g_list_append (NULL, g_slice_new0 (MMCallInfo)), G_IO_ERROR_CANCELLED);
    expect (self, MM_CALL_STATE_UNKNOWN, 0);
    pecm30_voice_poll (self, ready, NULL);
    self->voice_reporting_enabled = FALSE;
    complete (self, NULL, G_IO_ERROR_CANCELLED);
    g_object_unref (self);
}

int main (int argc, char **argv)
{
    MMIfaceModemVoiceInterface parent = { mock_query, mock_finish };
    pecm30_voice_parent = &parent;
    g_test_init (&argc, &argv, NULL);
    g_test_add_func ("/ims-voice/outgoing", outgoing);
    g_test_add_func ("/ims-voice/incoming", incoming);
    g_test_add_func ("/ims-voice/outgoing-dial", outgoing_dial);
    g_test_add_func ("/ims-voice/incoming-seed", incoming_seed);
    g_test_add_func ("/ims-voice/clcc-error", clcc_error);
    g_test_add_func ("/ims-voice/expiry", expiry);
    g_test_add_func ("/ims-voice/replay", replay);
    g_test_add_func ("/ims-voice/takeover", takeover);
    g_test_add_func ("/ims-voice/waiting", waiting);
    g_test_add_func ("/ims-voice/waiting-transitions", waiting_transitions);
    g_test_add_func ("/ims-voice/waiting-takeover", waiting_takeover);
    g_test_add_func ("/ims-voice/reload-incoming", reload_incoming);
    g_test_add_func ("/ims-voice/reload-release", reload_release);
    g_test_add_func ("/ims-voice/reload-bound", reload_bound);
    g_test_add_func ("/ims-voice/reload-superseded", reload_superseded);
    g_test_add_func ("/ims-voice/reload-scope", reload_scope);
    g_test_add_func ("/ims-voice/seed-race", seed_race);
    g_test_add_func ("/ims-voice/release", release);
    g_test_add_func ("/ims-voice/invalid", invalid);
    g_test_add_func ("/ims-voice/ownership", ownership);
    g_test_add_func ("/ims-voice/conflicts", conflicts);
    g_test_add_func ("/ims-voice/races", races);
    g_test_add_func ("/ims-voice/binding", binding);
    g_test_add_func ("/ims-voice/arm-early", arm_early);
    g_test_add_func ("/ims-voice/arm-seed", arm_seed);
    g_test_add_func ("/ims-voice/arm-cancel", arm_cancel);
    g_test_add_func ("/ims-voice/arm-repeat", arm_repeat);
    g_test_add_func ("/ims-voice/arm-missing", arm_missing);
    g_test_add_func ("/ims-voice/arm-scope", arm_scope);
    g_test_add_func ("/ims-voice/arm-dispose", arm_dispose);
    g_test_add_func ("/ims-voice/arm-rebind", arm_rebind);
    const gchar *conflicts[] = { "mismatch", "anonymous", "ambiguous", "occupied" };
    g_test_add_func ("/ims-voice/fallback/recovery", fallback_recovery);
    g_test_add_func ("/ims-voice/fallback/priority", fallback_parent_priority);
    const gchar *fast[] = { "ring", "active", "held", "late", "release", "owner", "parent", "expired", "other", "retry" };
    for (guint index = 0; index < G_N_ELEMENTS (fast); index++) {
        g_autofree gchar *path = g_strdup_printf ("/ims-voice/fast/%s", fast[index]);
        g_test_add_data_func (path, fast[index], fast_outgoing);
    }
    for (guint index = 0; index < G_N_ELEMENTS (conflicts); index++) {
        g_autofree gchar *path = g_strdup_printf ("/ims-voice/fallback/%s", conflicts[index]);
        g_test_add_data_func (path, conflicts[index], ambiguous_fallback);
    }
    const gchar *scenarios[] = { "ring", "active", "late", "replace", "collision", "claimed", "number",
                                 "release", "duplicate", "epoch", "cancel", "fail" };
    for (guint index = 0; index < G_N_ELEMENTS (scenarios); index++) {
        g_autofree gchar *path = g_strdup_printf ("/ims-voice/early-%s", scenarios[index]);
        g_test_add_data_func (path, scenarios[index], arm_outgoing);
    }
    return g_test_run ();
}
