#include <wp/wp.h>
#include "pecm30-speech-media-latch.h"
#include "pecm30-speech-media-protocol.h"

struct _Pecm30MediaGate {
    WpPlugin parent;
    GFileMonitor *parent_watch, *directory_watch;
    GObject *dbus;
    GDBusConnection *bus;
    guint registration, bus_owner;
    guint64 generation;
    gboolean monitor_bound, name_held, cards[256];
};

G_DECLARE_FINAL_TYPE (Pecm30MediaGate, pecm30_media_gate, PECM30, MEDIA_GATE, WpPlugin)
G_DEFINE_TYPE (Pecm30MediaGate, pecm30_media_gate, WP_TYPE_PLUGIN)

static guint changed_signal;
static GDBusNodeInfo *gate_interface;

static gboolean
gate_watch_ready (Pecm30MediaGate *self)
{
    return (wp_object_get_active_features (WP_OBJECT (self)) & WP_PLUGIN_FEATURE_ENABLED) &&
        self->parent_watch && !g_file_monitor_is_cancelled (self->parent_watch) &&
        self->directory_watch && !g_file_monitor_is_cancelled (self->directory_watch);
}

static void
gate_binding_changed (Pecm30MediaGate *self)
{
    if (self->bus && !g_dbus_connection_is_closed (self->bus) && self->name_held)
        g_dbus_connection_emit_signal (self->bus, NULL, PECM30_MEDIA_GATE_PATH,
            PECM30_MEDIA_GATE_INTERFACE, "BindingChanged", NULL, NULL);
    g_signal_emit (self, changed_signal, 0);
}

static guint64
gate_bind_monitor (Pecm30MediaGate *self, const gchar *policy)
{
    if (g_strcmp0 (policy, PECM30_MEDIA_GATE_POLICY))
        return 0;
    if (!gate_watch_ready (self) || self->generation == G_MAXUINT64) {
        self->monitor_bound = FALSE;
        memset (self->cards, 0, sizeof (self->cards));
        gate_binding_changed (self);
        return 0;
    }
    self->generation++;
    self->monitor_bound = TRUE;
    memset (self->cards, 0, sizeof (self->cards));
    gate_binding_changed (self);
    return self->generation;
}

static gboolean
gate_unbind_monitor (Pecm30MediaGate *self, guint64 generation)
{
    if (!self->monitor_bound || self->generation != generation)
        return FALSE;
    self->monitor_bound = FALSE;
    memset (self->cards, 0, sizeof (self->cards));
    gate_binding_changed (self);
    return TRUE;
}

static gboolean
gate_bind_card (Pecm30MediaGate *self, guint64 generation, guint card, const gchar *identity)
{
    if (!self->monitor_bound || self->generation != generation || card >= G_N_ELEMENTS (self->cards) ||
        g_strcmp0 (identity, PECM30_MEDIA_GATE_CARD_ID) || !gate_watch_ready (self))
        return FALSE;
    if (!self->cards[card]) {
        self->cards[card] = TRUE;
        gate_binding_changed (self);
    }
    return TRUE;
}

static gboolean
gate_unbind_card (Pecm30MediaGate *self, guint64 generation, guint card)
{
    if (!self->monitor_bound || self->generation != generation || card >= G_N_ELEMENTS (self->cards) || !self->cards[card])
        return FALSE;
    self->cards[card] = FALSE;
    gate_binding_changed (self);
    return TRUE;
}

static void
gate_method (GDBusConnection *bus, const gchar *sender, const gchar *path, const gchar *interface,
             const gchar *method, GVariant *arguments, GDBusMethodInvocation *invocation, gpointer data)
{
    Pecm30MediaGate *self = data;
    GVariantBuilder status, cards;

    if (g_strcmp0 (method, "GetStatus")) {
        g_dbus_method_invocation_return_error (invocation, G_DBUS_ERROR, G_DBUS_ERROR_UNKNOWN_METHOD, "Read-only media gate method is unavailable");
        return;
    }
    g_variant_builder_init (&cards, G_VARIANT_TYPE ("au"));
    for (guint card = 0; card < G_N_ELEMENTS (self->cards); card++)
        if (self->cards[card])
            g_variant_builder_add (&cards, "u", card);
    g_variant_builder_init (&status, G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add (&status, "{sv}", "protocol", g_variant_new_uint32 (PECM30_MEDIA_GATE_PROTOCOL));
    g_variant_builder_add (&status, "{sv}", "policy", g_variant_new_string (PECM30_MEDIA_GATE_POLICY));
    g_variant_builder_add (&status, "{sv}", "directory", g_variant_new_string (PECM30_MEDIA_GATE_DIRECTORY));
    g_variant_builder_add (&status, "{sv}", "card-id", g_variant_new_string (PECM30_MEDIA_GATE_CARD_ID));
    g_variant_builder_add (&status, "{sv}", "generation", g_variant_new_uint64 (self->generation));
    g_variant_builder_add (&status, "{sv}", "monitor-bound", g_variant_new_boolean (self->monitor_bound));
    g_variant_builder_add (&status, "{sv}", "watch-ready", g_variant_new_boolean (gate_watch_ready (self) && self->name_held));
    g_variant_builder_add (&status, "{sv}", "allowed", g_variant_new_boolean (gate_watch_ready (self) &&
        self->monitor_bound && self->name_held && pecm30_speech_media_latch_system_allowed (NULL)));
    g_variant_builder_add (&status, "{sv}", "cards", g_variant_builder_end (&cards));
    g_dbus_method_invocation_return_value (invocation, g_variant_new ("(a{sv})", &status));
}

static const GDBusInterfaceVTable gate_vtable = {.method_call = gate_method};

static void
gate_name_acquired (GDBusConnection *bus, const gchar *name, gpointer data)
{
    PECM30_MEDIA_GATE (data)->name_held = TRUE;
}

static void
gate_name_lost (GDBusConnection *bus, const gchar *name, gpointer data)
{
    Pecm30MediaGate *self = data;

    self->name_held = FALSE;
    gate_binding_changed (self);
}

static void
gate_attach_bus (Pecm30MediaGate *self, GDBusConnection *bus)
{
    if (self->bus == bus)
        return;
    self->name_held = FALSE;
    if (self->bus_owner)
        g_bus_unown_name (self->bus_owner);
    self->bus_owner = 0;
    if (self->bus && self->registration)
        g_dbus_connection_unregister_object (self->bus, self->registration);
    self->registration = 0;
    g_clear_object (&self->bus);
    if (!bus || g_dbus_connection_is_closed (bus))
        return;
    self->bus = g_object_ref (bus);
    self->registration = g_dbus_connection_register_object (bus, PECM30_MEDIA_GATE_PATH,
        gate_interface->interfaces[0], &gate_vtable, self, NULL, NULL);
    if (self->registration)
        self->bus_owner = g_bus_own_name_on_connection (bus, PECM30_MEDIA_GATE_NAME, G_BUS_NAME_OWNER_FLAGS_DO_NOT_QUEUE,
            gate_name_acquired, gate_name_lost, self, NULL);
}

static void
gate_bus_changed (GObject *dbus, GParamSpec *property, gpointer data)
{
    g_autoptr(GDBusConnection) bus = NULL;

    g_object_get (dbus, "connection", &bus, NULL);
    gate_attach_bus (data, bus);
}

static void
gate_directory_changed (GFileMonitor *monitor, GFile *file, GFile *other, GFileMonitorEvent event, gpointer data)
{
    g_signal_emit (data, changed_signal, 0);
}

static void
gate_watch_directory (Pecm30MediaGate *self)
{
    g_autoptr(GFile) directory = g_file_new_for_path (PECM30_SPEECH_MEDIA_DIRECTORY);

    if (self->directory_watch) {
        g_file_monitor_cancel (self->directory_watch);
        g_clear_object (&self->directory_watch);
    }
    self->directory_watch = g_file_monitor_directory (directory, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
    if (self->directory_watch)
        g_signal_connect_object (self->directory_watch, "changed", G_CALLBACK (gate_directory_changed), self, 0);
}

static void
gate_parent_changed (GFileMonitor *monitor, GFile *file, GFile *other, GFileMonitorEvent event, gpointer data)
{
    Pecm30MediaGate *self = data;

    gate_watch_directory (self);
    g_signal_emit (self, changed_signal, 0);
}

static gboolean
gate_media_allowed (Pecm30MediaGate *self)
{
    return gate_watch_ready (self) && self->monitor_bound &&
        pecm30_speech_media_latch_system_allowed (NULL);
}

static void
gate_enable (WpPlugin *plugin, WpTransition *transition)
{
    Pecm30MediaGate *self = PECM30_MEDIA_GATE (plugin);
    g_autoptr(GFile) parent = g_file_new_for_path ("/var/lib");
    g_autoptr(WpCore) core = wp_object_get_core (WP_OBJECT (self));
    g_autoptr(WpPlugin) reservation = wp_plugin_find (core, "reserve-device");

    self->parent_watch = g_file_monitor_directory (parent, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
    if (self->parent_watch)
        g_signal_connect_object (self->parent_watch, "changed", G_CALLBACK (gate_parent_changed), self, 0);
    gate_watch_directory (self);
    wp_object_update_features (WP_OBJECT (self), WP_PLUGIN_FEATURE_ENABLED, 0);
    if (reservation) {
        g_signal_emit_by_name (reservation, "get-dbus", &self->dbus);
        if (self->dbus) {
            g_signal_connect_object (self->dbus, "notify::state", G_CALLBACK (gate_bus_changed), self, 0);
            gate_bus_changed (self->dbus, NULL, self);
        }
    }
}

static void
gate_disable (WpPlugin *plugin)
{
    Pecm30MediaGate *self = PECM30_MEDIA_GATE (plugin);

    gate_unbind_monitor (self, self->generation);
    gate_attach_bus (self, NULL);
    if (self->dbus)
        g_signal_handlers_disconnect_by_data (self->dbus, self);
    g_clear_object (&self->dbus);
    if (self->directory_watch)
        g_file_monitor_cancel (self->directory_watch);
    if (self->parent_watch)
        g_file_monitor_cancel (self->parent_watch);
    g_clear_object (&self->directory_watch);
    g_clear_object (&self->parent_watch);
    g_signal_emit (self, changed_signal, 0);
}

static void
gate_dispose (GObject *object)
{
    gate_disable (WP_PLUGIN (object));
    G_OBJECT_CLASS (pecm30_media_gate_parent_class)->dispose (object);
}

static void
pecm30_media_gate_class_init (Pecm30MediaGateClass *klass)
{
    GObjectClass *object = G_OBJECT_CLASS (klass);
    WpPluginClass *plugin = WP_PLUGIN_CLASS (klass);

    object->dispose = gate_dispose;
    plugin->enable = gate_enable;
    plugin->disable = gate_disable;
    g_signal_new_class_handler ("media-allowed", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
        (GCallback) gate_media_allowed, NULL, NULL, NULL, G_TYPE_BOOLEAN, 0);
    g_signal_new_class_handler ("bind-monitor", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
        (GCallback) gate_bind_monitor, NULL, NULL, NULL, G_TYPE_UINT64, 1, G_TYPE_STRING);
    g_signal_new_class_handler ("unbind-monitor", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
        (GCallback) gate_unbind_monitor, NULL, NULL, NULL, G_TYPE_BOOLEAN, 1, G_TYPE_UINT64);
    g_signal_new_class_handler ("bind-card", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
        (GCallback) gate_bind_card, NULL, NULL, NULL, G_TYPE_BOOLEAN, 3, G_TYPE_UINT64, G_TYPE_UINT, G_TYPE_STRING);
    g_signal_new_class_handler ("unbind-card", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
        (GCallback) gate_unbind_card, NULL, NULL, NULL, G_TYPE_BOOLEAN, 2, G_TYPE_UINT64, G_TYPE_UINT);
    changed_signal = g_signal_new ("changed", G_TYPE_FROM_CLASS (klass), G_SIGNAL_RUN_LAST,
        0, NULL, NULL, NULL, G_TYPE_NONE, 0);
    gate_interface = g_dbus_node_info_new_for_xml (PECM30_MEDIA_GATE_XML, NULL);
}

static void
pecm30_media_gate_init (Pecm30MediaGate *self)
{
}

WP_PLUGIN_EXPORT GObject *
wireplumber__module_init (WpCore *core, WpSpaJson *arguments, GError **error)
{
    return G_OBJECT (g_object_new (pecm30_media_gate_get_type (), "name", "pecm30-speech-media-gate", "core", core, NULL));
}
