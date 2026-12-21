#!/usr/bin/env python3
"""Build default-passive native IMS configuration, registration and bearer control without hardware access."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
ASSETS = {'pecm30-gsm-mux.py': '87dd90d621b2d42573a395c5a1f669cfaccf290fba8fbc9863fe19db89bb50ef',
          '78-mm-pecm30-native.rules': 'f1f183155fe44d18ac88800b6cbc6fac71c1bac400f0836f49929664acb6e734'}
CONTROL_PENDING = '''
static gboolean
intent_pending_at (int parent, GError **error)
{
    struct stat metadata;
    int directory = openat (parent, IMS_CONTROL_DIRECTORY, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    gboolean pending;

    if (directory < 0) {
        if (errno == ENOENT)
            return FALSE;
        lease_errno (error, "inspect IMS configuration intent directory");
        return TRUE;
    }
    if (!secure_stat (directory, TRUE, error)) {
        close (directory);
        return TRUE;
    }
    pending = fstatat (directory, IMS_CONTROL_RECORD, &metadata, AT_SYMLINK_NOFOLLOW) == 0;
    if (!pending && errno != ENOENT) {
        lease_errno (error, "inspect IMS configuration intent record");
        pending = TRUE;
    }
    close (directory);
    return pending;
}

gboolean
pecm30_ims_control_intent_pending (GError **error)
{
    int parent = open ("/run", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    gboolean pending;

    if (parent < 0) {
        lease_errno (error, "inspect IMS runtime parent");
        return TRUE;
    }
    pending = intent_pending_at (parent, error);
    close (parent);
    return pending;
}
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('native IMS integration site changed: ' + before)
    return source.replace(before, after)


def integrate_submission(destination):
    sender = destination / 'mm-sms-pecm30.c'
    source = replace(sender.read_text(), '#include "mm-sms-pecm30.h"',
                     '#include "mm-sms-pecm30.h"\n#include "mm-sms-receive-pecm30.h"\n#include "mm-ims-pecm30.h"')
    source = replace(source, '    guint reference;', '''    guint reference;
    gboolean valid = response && !error && pecm30_sms_reference (response, context->store, &reference);

    if (!context->store) {
        gboolean rejected = !response && error && (error->domain == MM_MESSAGE_ERROR || error->domain == MM_MOBILE_EQUIPMENT_ERROR);

        if (!pecm30_sms_submit_end (modem, context, valid || rejected)) {
            context->sms->uncertain = TRUE;
            g_task_return_new_error (task, MM_CORE_ERROR, MM_CORE_ERROR_FAILED,
                                     "Original SMS transport or terminal lost; no automatic replay");
            g_object_unref (task);
            return;
        }
    }''')
    source = replace(source, '    if (!pecm30_sms_reference (response, context->store, &reference)) {',
                     '    if (!valid) {')
    source = replace(source, '    context->position++;\n    sms_next (task);', '''    context->position++;
    if (!context->store && context->position < context->commands->len && pecm30_ims_submit_allowed (modem) &&
        pecm30_sms_submit_after_ack (modem, task, sms_next))
        return;
    sms_next (task);''')
    source = replace(source, '    mm_base_modem_at_command_full (context->modem, context->port,', '''    if ((!context->store && (!pecm30_ims_submit_allowed (context->modem) ||
            !pecm30_sms_submit_begin (context->modem, (MMPort *) context->port, context))) ||
        (context->store && (MMPort *) context->port == mm_base_modem_peek_port (context->modem, "gsmtty5"))) {
        g_task_return_new_error (task, MM_CORE_ERROR, MM_CORE_ERROR_IN_PROGRESS,
                                 "DLCI5 busy, changed or uncertain; no new SMS part queued");
        g_object_unref (task);
        return;
    }
    mm_base_modem_at_command_full (context->modem, context->port,''')
    sender.write_text(source)


def integrate_data_apn(destination):
    path = destination / 'mm-bearer-pecm30.c'
    source = path.read_text()
    source = replace(source, '#include "mm-bearer-pecm30.h"',
                     '#include "mm-bearer-pecm30.h"\n#include "mm-ims-pecm30.h"')
    source = replace(source, '    GRegex *eif;\n', '')
    source = replace(source, r'''    self->eif = g_regex_new ("\\r\\n\\+EIF:[^\\r\\n]*\\r\\n", G_REGEX_RAW | G_REGEX_OPTIMIZE, 0, NULL);''',
                     '''    if (!pecm30_ims_data_attach (self->modem, G_OBJECT (self), self->ports,
                                (MMPortSerialAtUnsolicitedMsgFn) urc_received)) {
        worker_failed (self, "Native interface notification ports changed or already owned");
        return;
    }''')
    source = replace(source, '''        mm_port_serial_at_add_unsolicited_msg_handler (self->ports[index], self->eif,
            (MMPortSerialAtUnsolicitedMsgFn) urc_received, self, NULL);
''', '')
    source = replace(source, '''            if (self->eif)
                mm_port_serial_at_add_unsolicited_msg_handler (self->ports[index], self->eif, NULL, NULL, NULL);
''', '')
    source = replace(source, '    g_clear_pointer (&self->eif, g_regex_unref);\n', '')
    source = replace(source, '    self->finished = TRUE;\n    clear_cancellable (self);',
                     '    self->finished = TRUE;\n    if (self->modem)\n'
                     '        pecm30_ims_data_detach (self->modem, G_OBJECT (self));\n    clear_cancellable (self);')
    source = replace(source, '        self->finished = TRUE;\n        self->connected = FALSE;',
                     '        self->finished = TRUE;\n        pecm30_ims_data_detach (self->modem, G_OBJECT (self));\n'
                     '        self->connected = FALSE;')
    source = replace(source, '#include "pecm30-bearer-protocol.h"',
                     '#include "pecm30-bearer-protocol.h"\n#include "pecm30-data-guard.h"\n'
                     '#include "mm-apn-pecm30.h"\n#include "pecm30-apn-lease.h"')
    source = replace(source, '    gboolean used;', '    gboolean used;\n    gboolean apn_preparing;\n'
                     '    gboolean apn_cancelled;\n    gboolean disposed;\n    gchar *apn_binding;')
    source = replace(source, 'static void read_next (MMBearerPecm30 *self);',
                     'static gboolean data_binding_valid (MMBearerPecm30 *self);\n'
                     'static void read_next (MMBearerPecm30 *self);')
    source = replace(source, '        index = channel == 1 ? 0 : 1;',
                     '        if (!pecm30_native_data_command (command) || !data_binding_valid (self))\n'
                     '            return FALSE;\n        index = channel == 1 ? 0 : 1;')
    source = replace(source, '    g_auto(GStrv) fields = g_strsplit (line, "\\t", -1);',
                     '    g_auto(GStrv) fields = g_strsplit (line, "\\t", -1);\n\n'
                     '    if (!data_binding_valid (self))\n        return FALSE;')
    start = source.index('static void\nconnect_bearer (')
    end = source.index('static MMBearerConnectResult *\nconnect_bearer_finish', start)
    worker = source[start:end]
    worker = replace(worker, 'connect_bearer (MMBaseBearer *bearer, GCancellable *cancellable, GAsyncReadyCallback callback, gpointer user_data)',
                     'start_data_worker (MMBearerPecm30 *self)')
    worker = replace(worker, '    MMBearerPecm30 *self = (MMBearerPecm30 *) bearer;\n', '')
    task_start = worker.index('    self->connect_task = g_task_new')
    task_end = worker.index('    self->used = TRUE;', task_start)
    worker = worker[:task_start] + worker[task_end:]
    cancel_start = worker.index('    if (cancellable) {')
    worker = worker[:cancel_start] + '''    {
        g_autofree gchar *encoded = g_base64_encode ((const guchar *) self->apn_binding, strlen (self->apn_binding));
        g_autofree gchar *receipt = g_strdup_printf ("APN_READY\\tcmnet\\t1\\t%s", encoded);

        send_line (self, receipt);
    }
    read_next (self);
}

'''
    source = source[:start] + '#include "mm-bearer-apn-pecm30.inc"\n\nstatic void\n' + worker.split('static void\n', 1)[1] + source[end:]
    start = source.index('static void\ndisconnect_bearer (')
    end = source.index('static gboolean\ndisconnect_bearer_finish', start)
    source = source[:start] + source[end:]
    source = replace(source, '    clear_cancellable (self);\n    for (guint index',
                     '    self->disposed = TRUE;\n'
                     '    if (self->modem)\n        pecm30_ims_data_detach (self->modem, G_OBJECT (self));\n'
                     '    if (self->connect_task || self->disconnect_task)\n'
                     '        worker_failed (self, "Bearer disposed; late APN completion cannot start a worker");\n'
                     '    g_clear_pointer (&self->apn_binding, g_free);\n'
                     '    clear_cancellable (self);\n    for (guint index')
    path.write_text(source)
    for name in ('mm-bearer-apn-pecm30.inc', 'pecm30-data-guard.h'):
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)


def build(destination):
    specification = importlib.util.spec_from_file_location('native_ims_receiver_build', ROOT / 'scripts/build-pecm30-ims-sms-receive.py')
    receiver = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(receiver)
    for name, expected in ASSETS.items():
        if digest(ROOT / 'scripts' / name) != expected:
            raise ValueError('native MUX/udev baseline changed: ' + name)
    manifest = receiver.build(destination)
    destination = destination.resolve()
    integrate_data_apn(destination)
    integrate_submission(destination)
    source = (destination / 'mm-plugin-pecm30.c').read_text()
    changes = [
        ('    for (index = 0; index < G_N_ELEMENTS (urcs); index++) {',
         '    for (index = 0; index < G_N_ELEMENTS (urcs); index++) {\n'
         '        if ((!g_strcmp0 (urcs[index], "EAPNINFO") || !g_strcmp0 (urcs[index], "EDRETRY") || !g_strcmp0 (urcs[index], "CIREPI")) &&\n'
         '            (MMPort *) port == mm_base_modem_peek_port (MM_BASE_MODEM (self), "gsmtty1"))\n'
         '            continue;'),
        ('#include "mm-radio-pecm30.h"', '#include "mm-radio-pecm30.h"\n#include "mm-ims-pecm30.h"\n'
         '#include "mm-ims-control-pecm30.h"\n#include "mm-ims-dbus-pecm30.h"'),
        ('static void\nmm_broadband_modem_pecm30_class_init (',
         '#include "mm-ims-shutdown-pecm30.inc"\n\nstatic void\nmm_broadband_modem_pecm30_class_init ('),
        ('    G_OBJECT_CLASS (klass)->dispose = dispose;',
         '    MMBaseModemClass *base_modem_class = MM_BASE_MODEM_CLASS (klass);\n\n'
         '    pecm30_ims_dbus_class_init (G_OBJECT_CLASS (klass));\n'
         '    ims_parent_modem_class = MM_BASE_MODEM_CLASS (mm_broadband_modem_pecm30_parent_class);\n'
         '    base_modem_class->disable = disable_with_ims;\n'
         '    base_modem_class->disable_finish = disable_with_ims_finish;\n'
         '    G_OBJECT_CLASS (klass)->dispose = dispose;'),
        ('    MMPortSerialAt *sms_port;', '    MMPortSerialAt *sms_port;\n    MMPortSerialAt *ims_data_port;'),
        ('        *leases[index] = MM_PORT_SERIAL_AT (port);',
         '        *leases[index] = MM_PORT_SERIAL_AT (port);\n'
         '        if (!g_strcmp0 (names[index], "gsmtty58"))\n'
         '            g_object_set (port, MM_PORT_SERIAL_SEND_DELAY, (guint64) 0, NULL);'),
        ('{ "gsmtty2", "gsmtty5", "gsmtty44" }', '{ "gsmtty2", "gsmtty5", "gsmtty44", "gsmtty58" }'),
        ('{ &self->notification_port, &self->sms_port, &self->urc_port }',
         '{ &self->notification_port, &self->sms_port, &self->urc_port, &self->ims_data_port }'),
        ('    pecm30_sms_receive_setup (MM_BASE_MODEM (self));',
         '    pecm30_sms_receive_setup (MM_BASE_MODEM (self));\n    pecm30_ims_setup (MM_BASE_MODEM (self));'),
        ('    pecm30_radio_dispose (MM_BASE_MODEM (self));',
         '    pecm30_sms_receive_dispose (MM_BASE_MODEM (self));\n'
         '    pecm30_ims_dispose (MM_BASE_MODEM (self));\n    pecm30_radio_dispose (MM_BASE_MODEM (self));'),
        ('    G_OBJECT_CLASS (mm_broadband_modem_pecm30_parent_class)->dispose (object);',
         '    if (self->ims_data_port) {\n        mm_port_serial_close (MM_PORT_SERIAL (self->ims_data_port));\n'
         '        g_clear_object (&self->ims_data_port);\n    }\n'
         '    G_OBJECT_CLASS (mm_broadband_modem_pecm30_parent_class)->dispose (object);'),
        ('!g_strcmp0 (mm_port_probe_get_port_name (probe), "gsmtty5")) &&',
         '!g_strcmp0 (mm_port_probe_get_port_name (probe), "gsmtty5") ||\n'
         '         !g_strcmp0 (mm_port_probe_get_port_name (probe), "gsmtty58")) &&'),
        ('g_strcmp0 (name, "gsmtty5")) {', 'g_strcmp0 (name, "gsmtty5") && g_strcmp0 (name, "gsmtty58")) {'),
    ]
    for before, after in changes:
        source = replace(source, before, after)
    (destination / 'mm-plugin-pecm30.c').write_text(source)
    build_script = destination / 'build-pecm30-modemmanager-plugin.sh'
    build_script.write_text(replace(build_script.read_text(), '"$output/mm-radio-pecm30.c"',
                                    '"$output/mm-ims-pecm30.c" "$output/mm-ims-bearer-pecm30.c" '
                                    '"$output/mm-ims-dbus-pecm30.c" "$output/pecm30-ims-dbus-generated.c" '
                                    '"$output/mm-ims-transport-pecm30.c" '
                                    '"$output/mm-apn-pecm30.c" "$output/pecm30-apn-lease.c" '
                                    '"$output/mm-ims-control-pecm30.c" "$output/pecm30-ims-control-lease.c" '
                                    '"$output/pecm30-ims-notify-lease.c" "$output/mm-radio-pecm30.c"'))
    for name in ('pecm30-ims-protocol.h', 'mm-ims-pecm30.h', 'mm-ims-pecm30.c',
                 'mm-ims-bearer-pecm30.h', 'mm-ims-bearer-pecm30.c',
                 'mm-ims-control-pecm30.h', 'mm-ims-control-pecm30.c', 'mm-ims-shutdown-pecm30.inc',
                 'mm-ims-transport-pecm30.c', 'mm-ims-transport-pecm30.h',
                 'mm-apn-pecm30.c', 'mm-apn-pecm30.h', 'pecm30-apn-protocol.h',
                 'ModemManager-pecm30-ims-stop.conf', 'pecm30-ims-shutdown.py', 'mm-ims-dbus-pecm30.c', 'mm-ims-dbus-pecm30.h',
                 'org.freedesktop.ModemManager1.Modem.Pecm30.Ims.xml'):
        shutil.copyfile(ROOT / 'scripts' / name, destination / name)
    shutil.copyfile(ROOT / 'scripts/pecm30-ims-lease-metadata.inc', destination / 'pecm30-ims-lease-metadata.inc')
    subprocess.run(['gdbus-codegen', '--generate-c-code', 'pecm30-ims-dbus-generated',
                    '--c-namespace', 'Pecm30Dbus', '--glib-min-required', '2.72',
                    'org.freedesktop.ModemManager1.Modem.Pecm30.Ims.xml'], cwd=destination, check=True)
    for suffix in ('h', 'c'):
        lease = (destination / ('pecm30-ereg-lease.' + suffix)).read_text()
        lease = lease.replace('pecm30-ereg-lease.h', 'pecm30-ims-notify-lease.h')
        lease = lease.replace('Pecm30EregLease', 'Pecm30ImsNotifyLease').replace('pecm30_ereg_', 'pecm30_ims_notify_')
        lease = lease.replace('PECM30_EREG_LEASE_H', 'PECM30_IMS_NOTIFY_LEASE_H').replace('EREG_', 'IMS_NOTIFY_')
        lease = lease.replace('"pecm30-ereg"', '"pecm30-ims-notification"').replace('PECM30-EREG1', 'PECM30-IMS-NOTIFY1')
        lease = lease.replace('EREG ', 'IMS notification ').replace('original/target', 'reserved/target')
        if suffix == 'c':
            lease = replace(lease, '(target != 5 && target != 9)', '(target != 1)')
            lease = replace(lease, '#define IMS_NOTIFY_LIMIT 1024', '#define IMS_NOTIFY_LIMIT 1024\n#define IMS_NOTIFY_ORIGINAL_MAX 0')
            lease = replace(lease, '    gboolean removing;', '    gboolean removing;\n    guint original;\n    gchar *transaction;\n    gboolean busy;')
            start = lease.index('static gchar *\nmake_record (')
            end = lease.index('\nvoid\npecm30_ims_notify_lease_free (', start)
            lease = lease[:start] + (destination / 'pecm30-ims-lease-metadata.inc').read_text() + '\n' + lease[end:]
            lease = replace(lease, '    g_free (lease->binding);', '    g_free (lease->binding);\n    g_free (lease->transaction);')
            lease = replace(lease, '    if (!lease->record && !lease->removing)',
                            '    if (lease->transaction && lease->busy)\n'
                            '        return lease_error (error, "IMS notification command boundary is uncertain; intent must remain");\n'
                            '    if (!lease->record && !lease->removing)')
            lease += CONTROL_PENDING.replace('IMS_CONTROL_', 'IMS_NOTIFY_').replace('pecm30_ims_control_', 'pecm30_ims_notify_').replace('IMS configuration ', 'IMS notification ')
        else:
            lease = replace(lease, '\n#endif', '\ngboolean pecm30_ims_notify_intent_pending (GError **error);\n\n#endif')
            lease = replace(lease, '\n#endif', '\ngboolean pecm30_ims_notify_lease_prepare (Pecm30ImsNotifyLease *lease, guint original, const gchar *transaction, GError **error);\n'
                            'gint pecm30_ims_notify_lease_original (Pecm30ImsNotifyLease *lease);\n'
                            'const gchar *pecm30_ims_notify_lease_transaction (Pecm30ImsNotifyLease *lease);\n'
                            'gboolean pecm30_ims_notify_lease_busy (Pecm30ImsNotifyLease *lease);\n'
                            'gboolean pecm30_ims_notify_lease_mark_busy (Pecm30ImsNotifyLease *lease, const gchar *binding, gboolean busy, GError **error);\n\n#endif')
        (destination / ('pecm30-ims-notify-lease.' + suffix)).write_text(lease)
        lease = lease.replace('pecm30-ims-notify-lease.h', 'pecm30-ims-control-lease.h')
        lease = lease.replace('Pecm30ImsNotifyLease', 'Pecm30ImsControlLease').replace('pecm30_ims_notify_', 'pecm30_ims_control_')
        lease = lease.replace('PECM30_IMS_NOTIFY_LEASE_H', 'PECM30_IMS_CONTROL_LEASE_H').replace('IMS_NOTIFY_', 'IMS_CONTROL_')
        lease = lease.replace('"pecm30-ims-notification"', '"pecm30-ims-control"').replace('PECM30-IMS-NOTIFY', 'PECM30-IMS-CONTROL')
        lease = lease.replace('IMS notification ', 'IMS configuration ')
        if suffix == 'c':
            lease = replace(lease, '#define IMS_CONTROL_ORIGINAL_MAX 0', '#define IMS_CONTROL_ORIGINAL_MAX 2')
            lease = replace(lease, '    return g_strdup_printf ("%s:%s:%" G_GUINT64_FORMAT',
                            '    {\n'
                            '        g_autofree gchar *exceptions = read_path ("/sys/module/pecm30_md_loader/parameters/md_exceptions", 32, error);\n'
                            '        if (!exceptions)\n'
                            '            return NULL;\n'
                            '        if (g_strcmp0 (g_strchomp (exceptions), "0")) {\n'
                            '            lease_error (error, "IMS configuration cannot operate on an exceptioned modem");\n'
                            '            return NULL;\n'
                            '        }\n'
                            '    }\n'
                            '    return g_strdup_printf ("%s:%s:%" G_GUINT64_FORMAT')
        (destination / ('pecm30-ims-control-lease.' + suffix)).write_text(lease)
    for suffix in ('h', 'c'):
        lease = (destination / ('pecm30-ims-control-lease.' + suffix)).read_text()
        lease = lease.replace('pecm30-ims-control-lease.h', 'pecm30-apn-lease.h')
        lease = lease.replace('Pecm30ImsControlLease', 'Pecm30ApnLease').replace('pecm30_ims_control_', 'pecm30_apn_')
        lease = lease.replace('IMS_CONTROL_', 'APN_').replace('PECM30-IMS-CONTROL', 'PECM30-APN')
        lease = lease.replace('"pecm30-ims-control"', '"pecm30-apn"').replace('IMS configuration ', 'APN transaction ')
        if suffix == 'c':
            lease = replace(lease, '#define APN_ORIGINAL_MAX 2', '#define APN_ORIGINAL_MAX 1')
        (destination / ('pecm30-apn-lease.' + suffix)).write_text(lease)
    receiver_source = destination / 'mm-sms-receive-pecm30.c'
    receiver_source.write_text(replace(receiver_source.read_text(), '"gsmtty45", "gsmtty44" }',
                                       '"gsmtty45", "gsmtty44", "gsmtty58" }'))
    receiver_header = receiver_source.with_suffix('.h')
    receiver_header.write_text(replace(receiver_header.read_text(), 'void pecm30_sms_receive_disable',
                                       'gboolean pecm30_sms_submit_quiet (MMBaseModem *modem);\n'
                                       'gboolean pecm30_sms_submit_after_ack (MMBaseModem *modem, GTask *task, void (*next) (GTask *));\n'
                                       'gboolean pecm30_sms_submit_begin (MMBaseModem *modem, MMPort *port, gpointer owner);\n'
                                       'gboolean pecm30_sms_submit_end (MMBaseModem *modem, gpointer owner, gboolean terminal);\n'
                                       'void pecm30_sms_receive_dispose (MMBaseModem *modem);\n'
                                       'void pecm30_sms_receive_disable'))
    mux = (ROOT / 'scripts/pecm30-gsm-mux.py').read_text()
    mux = replace(mux, '(1, 2, 3, 5, 59, 45, 44)', '(1, 2, 3, 5, 59, 45, 44, 58)')
    mux = replace(mux, '"gsmtty59", "gsmtty45", "gsmtty44"', '"gsmtty59", "gsmtty45", "gsmtty44", "gsmtty58"')
    mux = replace(mux, '"physical": "/dev/ttyCCCI0", "pdp_activated": False}',
                  '"physical": "/dev/ttyCCCI0", "pdp_activated": False, "ims_anchor": "cold-before-probe-v1"}')
    mux = replace(mux, 'def attach():',
                  (ROOT / 'scripts/pecm30-gsm-mux-capabilities.inc').read_text() + '\n\ndef attach():')
    mux = replace(mux, '    active = subprocess.run(["systemctl", "is-active", "ModemManager"]',
                  '    limit_mux_capabilities()\n    active = subprocess.run(["systemctl", "is-active", "ModemManager"]')
    (destination / 'pecm30-gsm-mux.py').write_text(mux)
    worker = (ROOT / 'scripts/pecm30-cellular-mm-worker.py').read_text()
    old_ports = '["gsmtty1", "gsmtty2", "gsmtty3", "gsmtty5", "gsmtty59", "gsmtty45", "gsmtty44"]'
    new_ports = old_ports[:-1] + ', "gsmtty58"]'
    worker = replace(worker, old_ports + ') or', old_ports + ',\n                                              ' + new_ports + ') or\n'
                     '                (snapshot.get("ports") == ' + new_ports + ' and\n'
                     '                 snapshot.get("ims_anchor") != "cold-before-probe-v1") or')
    (destination / 'pecm30-cellular-mm-worker.py').write_text(worker)
    rules = (ROOT / 'scripts/78-mm-pecm30-native.rules').read_text()
    sms_rule = next(line for line in rules.splitlines() if 'KERNEL=="gsmtty5"' in line)
    rules = replace(rules, sms_rule, sms_rule + '\n' + sms_rule.replace('"gsmtty5"', '"gsmtty58"'))
    (destination / '78-mm-pecm30-native.rules').write_text(rules)
    manifest.update(candidate_source={path.name: digest(path) for path in destination.iterdir() if path.name != 'source-manifest.json'},
                    assets_baseline=ASSETS, policy='native-explicit-IMS-configuration-controller-default-passive',
                    ims_bearer_handshake_implemented=True, bearer_handshake_enabled_by_default=False,
                    ims_notification_durable_lease=True, orphan_subscription_recovery_implemented=True,
                    ims_orphan_recovery_api=True, ims_orphan_recovery_requires_quiet_v2_pair=True,
                    ims_legacy_orphan_recovery=False, ims_uncertain_orphan_recovery=False,
                    ims_orphan_recovery_live_validated=False, ims_at_command_boundaries_durable=True,
                    ims_registration_implemented=False, live_deployment=False, hardware_access=False,
                    ims_prerequisites_implemented=True, ims_feature_version_source='explicit-original-EMDVER-query',
                    ims_provisioning_readonly=True, ims_provisioning_keys=['sms_over_ip'],
                    ims_provisioning_async_result_required=True, ims_provisioning_live_validated=False,
                    ims_configuration_inspection_readonly=True,
                    ims_configuration_inspection_keys=['report_eimsreginfo_urc'],
                    ims_configuration_inspection_one_attempt_per_owner=True,
                    ims_configuration_inspection_live_validated=False,
                    ims_sms_policy_inspection_readonly=True,
                    ims_sms_policy_inspection_key='ipol_ims_no_voice_sup_sms_enable',
                    ims_sms_policy_inspection_async_result_required=True,
                    ims_sms_policy_inspection_live_validated=False,
                    ims_sms_original_port_lifetime=True, ims_sms_ack_after_cnmi_terminal=True,
                    ims_sms_exclusive_enable=True, ims_sms_uncertain_ack_blocks_reenable=True,
                    ims_shutdown_inspection_fence=True,
                    ims_pdn_md_counted_address_lists=True, ims_pdn_address_identity_guard=True,
                    ims_registration_requires_bearer_terminals=True,
                    ims_registration_reports_passive=True, ims_registration_report_strings_retained=False,
                    ims_eireg_report_passive=True, ims_eireg_report_field_counts=[7, 8],
                    ims_eireg_extension_semantics_known=False, ims_eireg_proves_engine_off=False,
                    ims_registration_reports_prove_registration=False,
                    ims_registration_controller_implemented=True, ims_registration_validated=False,
                    ims_registration_readback_delays_seconds=[12, 38],
                    ims_registration_requires_command_terminal=True,
                    ims_cirepi_cached=True, ims_voice_pre_activation_vops_withdrawal_guard=True,
                    ims_eirs_eidrs_passive_integer_reports=True,
                    ims_eregrt_passive_timer_report=True, ims_shutdown_contradiction_guard=True,
                    ims_registration_end_to_end_implemented=False,
                    ims_configuration_enabled_by_default=False, ims_configuration_durable_lease=True,
                    ims_stop_before_registration_shutdown=True, ims_controller_public_entrypoint_implemented=True,
                    ims_dbus_interface='org.freedesktop.ModemManager1.Modem.Pecm30.Ims',
                    ims_authorization='org.freedesktop.ModemManager1.Device.Control',
                    ims_api_hardware_validated=False,
                    ims_pre_shutdown_authorized_fence=True,
                    ims_pre_shutdown_mainpid_unique_owner_binding=True,
                    ims_pre_shutdown_hardware_validated=False,
                    ims_network_reject_cleanup_native_lock=True,
                    ims_orphan_notification_shutdown_barrier=True,
                    ims_dlci58_owner='cold-MUX-anchor-and-native-MM-reader-no-generic-init',
                    ims_base_mux_preserved=False, ims_cold_mux_attach_required=True,
                    ims_cold_anchor_live_validated=False, ims_readonly_transport_probe_before_intent=True,
                    ims_mux_capability_profile='net-admin-sys-admin-no-ptrace-v1',
                    ims_mux_privileges_limited_before_tty=True,
                    ims_worker_accepts_eight_anchors=True,
                    ims_readonly_transport_inspection_api=True,
                    ims_quick_suspend_path_preserved=True,
                    native_apn_prepare_implemented=True, ims_apn_prepare_integrated=True,
                    native_apn_durable_intent=True, native_apn_owner_full_table_clear=False,
                    native_apn_carrier='46000', native_apn_profiles=['ims', 'cmnet'],
                    native_apn_readonly_original_NV_required=True,
                    native_apn_command_dlci=1, native_apn_receipt_port_bound=True,
                    ims_passive_selection_reports=True, ims_control_original_ports_bound=True,
                    ims_netagent_request_tracking=True, ims_netagent_ack_enabled=False,
                    native_apn_data_worker_integrated=True, native_data_worker_legacy_full_table_clear=False,
                    native_apn_worker_receipt_revision=1, native_apn_worker_binding_revalidated=True,
                    native_apn_live_validated=False,
                    ims_pre_sigterm_disable_dropin=True, ims_pre_sigterm_disable_uid='pecm30-modem',
                    ims_sms_submission_validated=False, native_sms_submission_preserved=True,
                    ims_dlci5_submit_exclusive=True, ims_dlci5_defer_ack=True,
                    ims_dlci5_uncertain_submit_fence=True,
                    voice_audio_implemented=False)
    (destination / 'source-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
