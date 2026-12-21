#!/usr/bin/env python3
"""Build a default-passive native MM speech lifecycle bridge, without installing or exercising a hardware backend."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('native speech integration site changed: ' + before)
    return source.replace(before, after)


def build(output, compile_plugin=False, *, require_ims_prefix=False):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    specification = importlib.util.spec_from_file_location('native_speech_ims_builder', ROOT / 'scripts/build-pecm30-ims-core.py')
    base = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(base)
    manifest = base.build(output)
    output = output.resolve()
    plugin = (output / 'mm-plugin-pecm30.c').read_text()
    for name in ('pecm30-ims-voice.h', 'mm-ims-voice-pecm30.inc'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    plugin = replace(plugin, '#include "mm-modem-helpers.h"',
                     '#include "mm-modem-helpers.h"\n#include "mm-call-list.h"\n#include "pecm30-ims-voice.h"')
    plugin = replace(plugin, '    gboolean voice_reporting_enabled;',
                     '    gboolean voice_reporting_enabled;\n    GTask *voice_enabling;\n    gboolean voice_disposed;\n'
                     '    Pecm30VoiceCalls ims_calls;\n    gboolean call_reload_retry;')
    plugin = replace(plugin, 'static void\niface_voice_init (MMIfaceModemVoiceInterface *iface)\n{',
                     'static void\niface_voice_init (MMIfaceModemVoiceInterface *iface)\n{\n'
                     '    pecm30_voice_parent = g_type_interface_peek_parent (iface);\n'
                     '    iface->load_call_list = pecm30_voice_poll;\n'
                     '    iface->load_call_list_finish = pecm30_voice_poll_finish;')
    plugin = replace(plugin, 'static void\nvoice_events_ready (',
                     '#include "mm-ims-voice-pecm30.inc"\n\nstatic void\nvoice_events_ready (')
    plugin = replace(plugin, '''    self->voice_reporting_enabled = response != NULL;
    if (error)
        g_task_return_error (task, g_steal_pointer (&error));
    else
        g_task_return_boolean (task, self->voice_reporting_enabled);''',
                     '    pecm30_voice_armed (self, task, response, error);')
    plugin = replace(plugin, '    mm_base_modem_at_command (MM_BASE_MODEM (self), "+ECPI=4294967295",',
                     '    if (!pecm30_voice_arm ((MMBroadbandModemPecm30 *) self, task)) {\n'
                     '        g_object_unref (task);\n        return;\n    }\n'
                     '    mm_base_modem_at_command (MM_BASE_MODEM (self), "+ECPI=4294967295",')
    plugin = replace(plugin, '''    self->voice_reporting_enabled = FALSE;
    self->call_reload_again = FALSE;
    if (self->call_reload_source) {
        g_source_remove (self->call_reload_source);
        self->call_reload_source = 0;
    }''', '    pecm30_voice_disarm (self);')
    plugin = replace(plugin, '    pecm30_sms_receive_dispose (MM_BASE_MODEM (self));',
                     '    self->voice_disposed = TRUE;\n    pecm30_voice_disarm (self);\n'
                     '    pecm30_sms_receive_dispose (MM_BASE_MODEM (self));')
    plugin = replace(plugin, r'\\r\\n\\+ECPI:[^\\r\\n]{1,512}\\r\\n', r'\\r\\n\\+(?:ECPI|EAIC):[^\\r\\n]{1,512}\\r\\n')
    legacy = plugin[plugin.index('static gboolean reload_calls ('):plugin.index('static void\nrelay_unsolicited (')]
    if hashlib.sha256(legacy.encode()).hexdigest() != 'e976a09888a8695177efd40e1bab87b445f8961e2e069588b6c134526ca9a517':
        raise ValueError('unexpected base voice reload implementation')
    plugin = replace(plugin, legacy, '')
    plugin = replace(plugin, '#include "mm-ims-pecm30.h"', '#include "mm-ims-pecm30.h"\n#include "mm-speech-pecm30.h"\n#include "mm-speech-platform-pecm30.h"')
    plugin = replace(plugin, '    pecm30_ims_setup (MM_BASE_MODEM (self));',
                     '    pecm30_ims_setup (MM_BASE_MODEM (self));\n    pecm30_mm_speech_setup (MM_BASE_MODEM (self));\n'
                     '    pecm30_mm_speech_platform_setup (MM_BASE_MODEM (self));')
    plugin = replace(plugin, '    pecm30_ims_dispose (MM_BASE_MODEM (self));',
                     '    pecm30_mm_speech_platform_dispose (MM_BASE_MODEM (self));\n'
                     '    pecm30_mm_speech_dispose (MM_BASE_MODEM (self));\n    pecm30_ims_dispose (MM_BASE_MODEM (self));')
    plugin = replace(plugin, '    iface->create_call = create_call;',
                     '    iface->setup_in_call_audio_channel = pecm30_mm_speech_setup_audio;\n'
                     '    iface->setup_in_call_audio_channel_finish = pecm30_mm_speech_setup_audio_finish;\n'
                     '    iface->cleanup_in_call_audio_channel = pecm30_mm_speech_cleanup_audio;\n'
                     '    iface->cleanup_in_call_audio_channel_finish = pecm30_mm_speech_cleanup_audio_finish;\n'
                     '    iface->create_call = create_call;')
    plugin = replace(plugin, '#include "mm-ims-shutdown-pecm30.inc"',
                     '#include "mm-ims-shutdown-pecm30.inc"\n#include "mm-speech-disable-pecm30.inc"')
    plugin = replace(plugin, 'base_modem_class->disable = disable_with_ims;', 'base_modem_class->disable = disable_with_speech;')
    plugin = replace(plugin, 'base_modem_class->disable_finish = disable_with_ims_finish;',
                     'base_modem_class->disable_finish = disable_with_speech_finish;')
    (output / 'mm-plugin-pecm30.c').write_text(plugin)
    observer = (output / 'mm-ims-pecm30.c').read_text()
    observer = replace(observer, '#include "mm-ims-pecm30.h"', '#include "mm-ims-pecm30.h"\n#include "mm-speech-pecm30.h"')
    observer = replace(observer, '    g_autoptr(GVariant) configuration = pecm30_ims_control_snapshot (modem);',
                       '    g_autoptr(GVariant) configuration = pecm30_ims_control_snapshot (modem);\n'
                       '    g_autoptr(GVariant) speech = pecm30_mm_speech_snapshot (modem);')
    observer = replace(observer, '    g_variant_builder_init (&status, G_VARIANT_TYPE_VARDICT);',
                       '    g_variant_builder_init (&status, G_VARIANT_TYPE_VARDICT);\n'
                       '    g_variant_builder_add (&status, "{sv}", "speech-audio", speech);')
    (output / 'mm-ims-pecm30.c').write_text(observer)
    dbus_path = output / 'mm-ims-dbus-pecm30.c'
    dbus = replace(dbus_path.read_text(), '#include "mm-ims-pecm30.h"',
                   '#include "mm-ims-pecm30.h"\n#include "mm-speech-pecm30.h"')
    dbus = replace(dbus, '    GList *stop_waiters;', '    GList *stop_waiters;\n    GError *retire_error;')
    dbus = replace(dbus, '        g_free (group);', '        g_clear_error (&group->retire_error);\n        g_free (group);')
    dbus = replace(dbus, '            pecm30_ims_submit_fence (modem);',
                   '''            pecm30_ims_submit_fence (modem);
            if (!pecm30_speech_lifecycle_begin_shutdown (G_OBJECT (modem), &error)) {
                ims_dbus_request_error (request, g_steal_pointer (&error));
                return;
            }''')
    dbus = replace(dbus, '        pecm30_dbus_ims_complete_prepare_shutdown (request->skeleton, request->invocation, status);',
                   '''        if (!request->group) {
            ims_dbus_request_error (request, g_error_new_literal (G_IO_ERROR, G_IO_ERROR_FAILED, "Missing shutdown group"));
            return;
        }
        if (request->group->retire_error || !pecm30_mm_speech_retire (request->modem, &request->group->retire_error)) {
            if (!request->group->retire_error)
                request->group->retire_error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_FAILED, "No terminal speech proof");
            ims_dbus_request_error (request, g_error_copy (request->group->retire_error));
            return;
        }
        g_clear_pointer (&status, g_variant_unref);
        if (!ims_dbus_request_owner (request) || !(status = ims_dbus_status (request->modem))) {
            ims_dbus_request_error (request, g_error_new_literal (G_IO_ERROR, G_IO_ERROR_CANCELLED, "Lost shutdown owner"));
            return;
        }
        pecm30_dbus_ims_complete_prepare_shutdown (request->skeleton, request->invocation, status);''')
    dbus_path.write_text(dbus)
    helper = output / 'pecm30-ims-shutdown.py'
    helper.write_text(replace(helper.read_text(), "        configuration = typed(status.get('configuration-control'), 'a{sv}')",
                              (ROOT / 'scripts/pecm30-speech-shutdown.py.inc').read_text().rstrip() +
                              "\n        configuration = typed(status.get('configuration-control'), 'a{sv}')"))
    controller = (output / 'mm-ims-control-pecm30.c').read_text()
    if require_ims_prefix:
        controller = replace(controller, '#include <config.h>', '#include <config.h>\n#define PECM30_IMS_REQUIRE_PREFIX 1')
        manifest['ims_private_prefix_required'] = True
    controller = replace(controller, '#include "mm-ims-control-pecm30.h"',
                         '#include "mm-ims-control-pecm30.h"\n#include "mm-speech-pecm30.h"')
    controller = replace(controller, '    ImsPrivate *net;\n} ImsControl;',
                         '    ImsPrivate *net;\n    Pecm30SpeechStartGuard *speech_guard;\n'
                         '    gboolean speech_pending;\n    gboolean speech_clean;\n'
                         '    gboolean speech_recovery_sync_pending;\n} ImsControl;')
    controller = replace(controller, 'static guint64 ims_control_generation;',
                         'static void ims_control_speech_release (ImsControl *control);\n'
                         'static gboolean ims_control_speech_prepare (ImsControl *control, gboolean recovery);\n\n'
                         'static guint64 ims_control_generation;')
    controller = replace(controller, '    g_free (control->binding);\n    g_free (control);',
                         '    g_free (control->binding);\n    ims_control_speech_release (control);\n    g_free (control);')
    controller = replace(controller, '    if (control->lease && (!ims_control_validate (control, &error) ||',
                         '    if (!ims_control_speech_prepare (control, FALSE))\n        return;\n'
                         '    if (control->lease && (!ims_control_validate (control, &error) ||')
    controller = replace(controller, '    control->mode = IMS_CONTROL_STOPPED;',
                         '    control->mode = IMS_CONTROL_STOPPED;\n    ims_control_speech_release (control);')
    controller = replace(controller, 'ims_private_busy (control) || control->mode == IMS_CONTROL_STOPPING)\n',
                         'ims_private_busy (control) || control->speech_pending || control->mode == IMS_CONTROL_STOPPING)\n')
    controller = replace(controller, 'static void ims_control_unsubscribe (ImsControl *control);',
                         'static void ims_control_unsubscribe (ImsControl *control);\n\n#include "mm-speech-ims-pecm30.inc"')
    controller = replace(controller, '    if (control->stop_requested && control->mode != IMS_CONTROL_STOPPING) {',
                         '    if (control->stop_requested && control->mode != IMS_CONTROL_STOPPING &&\n'
                         '        context->command != IMS_COMMAND_RECOVERY_BASELINE) {')
    controller = replace(controller, '        control->engine_known = FALSE;\n        ims_control_begin_stop (control);',
                         '        control->engine_known = FALSE;\n        control->speech_recovery_sync_pending = FALSE;\n'
                         '        ims_control_begin_stop (control);')
    controller = replace(controller, '    switch (operation) {\n    case IMS_COMMAND_BEARER_PROBE:',
                         '    if (operation == IMS_COMMAND_RECOVERY_BASELINE) {\n'
                         '        control->command = operation;\n'
                         '        if (!ims_control_speech_prepare (control, TRUE))\n            return;\n    }\n'
                         '    switch (operation) {\n    case IMS_COMMAND_BEARER_PROBE:')
    controller = replace(controller,
                         '    control->stop_requested = TRUE;\n'
                         '    if (control->pending || control->bearer_pending || control->apn_pending || ims_private_busy (control) || control->mode == IMS_CONTROL_FAULTED || control->mode == IMS_CONTROL_STOPPING)\n'
                         '        return;\n    control->mode = IMS_CONTROL_STOPPING;',
                         '    control->stop_requested = TRUE;\n'
                         '    if (control->mode == IMS_CONTROL_FAULTED || control->mode == IMS_CONTROL_STOPPING ||\n'
                         '        control->speech_recovery_sync_pending || !ims_control_speech_prepare (control, FALSE))\n'
                         '        return;\n    if (control->pending || control->bearer_pending || control->apn_pending || ims_private_busy (control))\n        return;\n'
                         '    control->mode = IMS_CONTROL_STOPPING;')
    controller = replace(controller, '    if (!control || !pecm30_ims_data_idle (modem) || (control->mode != IMS_CONTROL_PASSIVE && control->mode != IMS_CONTROL_STOPPED)) {',
                         '    if (!control || !pecm30_ims_data_idle (modem) || control->speech_guard ||\n'
                         '        (control->mode != IMS_CONTROL_PASSIVE && control->mode != IMS_CONTROL_STOPPED)) {')
    controller = replace(controller, '    control->stop_requested = FALSE;\n    ims_control_arm_deadline (control, 30);',
                         '    control->stop_requested = FALSE;\n    control->speech_recovery_sync_pending = TRUE;\n'
                         '    ims_control_arm_deadline (control, 30);')
    controller = replace(controller, '        control->lease || control->pending || control->bearer_pending || !port || !bearer ||',
                         '        control->speech_guard || control->stop_task || control->lease || control->pending ||\n'
                         '        control->bearer_pending || !port || !bearer ||')
    controller = replace(controller, 'control->pending || control->bearer_pending || control->apn_pending)) ||',
                         'control->pending || control->bearer_pending || control->apn_pending || control->stop_task || control->speech_guard)) ||')
    controller = replace(controller, 'g_variant_new_boolean (control->pending || control->bearer_pending || control->apn_pending || ims_private_busy (control)));',
                         'g_variant_new_boolean (control->pending || control->bearer_pending || control->apn_pending || ims_private_busy (control) || control->speech_pending));\n'
                         '    g_variant_builder_add (&status, "{sv}", "speech-stop-pending", g_variant_new_boolean (control->speech_pending));\n'
                         '    g_variant_builder_add (&status, "{sv}", "speech-start-inhibited", g_variant_new_boolean (control->speech_guard != NULL));')
    controller = replace(controller, '    if (!pecm30_ims_control_needs_stop (modem)) {',
                         '    g_autoptr(GVariant) speech = pecm30_mm_speech_snapshot (modem);\n'
                         '    gboolean speech_attached = FALSE;\n\n'
                         '    if (!speech || !g_variant_lookup (speech, "backend-attached", "b", &speech_attached)) {\n'
                         '        g_task_return_new_error (task, G_IO_ERROR, G_IO_ERROR_INVALID_DATA, "Speech ownership observation is unavailable");\n'
                         '        g_object_unref (task);\n        return;\n    }\n'
                         '    if (!pecm30_ims_control_needs_stop (modem) && !speech_attached) {')
    (output / 'mm-ims-control-pecm30.c').write_text(controller)
    files = ('mm-speech-pecm30.c', 'mm-speech-pecm30.h', 'mm-speech-disable-pecm30.inc',
             'mm-speech-platform-pecm30.c', 'mm-speech-platform-pecm30.h',
             'pecm30-speech-platform.c', 'pecm30-speech-platform.h',
             'mm-speech-ims-pecm30.inc',
             'pecm30-speech-lifecycle.c', 'pecm30-speech-lifecycle.h', 'pecm30-speech-call-uapi.h',
             'pecm30-speech-shm-uapi.h', 'pecm30-speech-control-core.h', 'pecm30-speech-transport.c',
             'pecm30-speech-transport.h', 'pecm30-speech-protocol.c', 'pecm30-speech-protocol.h',
             'pecm30-speech-usip-core.h', 'pecm30-speech-shm-core.h', 'pecm30-speech-parameter-pool.c',
             'pecm30-speech-parameter-pool.h', 'pecm30-speech-prepare.c', 'pecm30-speech-prepare.h',
             'pecm30-speech-info.c', 'pecm30-speech-info.h', 'pecm30-speech-pcm.c', 'pecm30-speech-pcm.h',
             'pecm30-speech-route.c', 'pecm30-speech-route.h',
             'pecm30-speech-backend.c', 'pecm30-speech-backend.h',
             'pecm30-speech-media-latch.c', 'pecm30-speech-media-latch.h',
             'pecm30-speech-media-protocol.h',
             'pecm30-speech-reservation.c', 'pecm30-speech-reservation.h',
             'pecm30-speech-media-guard.c', 'pecm30-speech-media-guard.h', 'pecm30-speech-session.c', 'pecm30-speech-session.h',
             'pecm30-speech-bus.c', 'pecm30-speech-bus.h', 'pecm30-speech-bus-protocol.h', 'pecm30-speech-bus-helper.c')
    for name in files:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    rootfs_files = {'pecm30-audio-jack': 'usr/local/bin/pecm30-audio-jack',
                    'pecm30-audio.conf': 'usr/lib/tmpfiles.d/pecm30-audio.conf'}
    for name, path in rootfs_files.items():
        shutil.copyfile(ROOT / 'rootfs/archlinuxarm' / path, output / name)
    compiler = output / 'build-pecm30-modemmanager-plugin.sh'
    compiler.write_text(replace(compiler.read_text(), 'compiler=${CC:-aarch64-linux-gnu-gcc}',
                               'compiler=${CC:-aarch64-linux-gnu-gcc}\n'
                               'alsa_sysroot=${ALSA_SYSROOT:-$root/out/pecm30-rootfs/staging}\n'
                               'test -r "$alsa_sysroot/usr/include/alsa/asoundlib.h"'))
    compiler.write_text(replace(compiler.read_text(), '-I"$output" -I"$source/src"',
                               '--sysroot="$alsa_sysroot" -I"$alsa_sysroot/usr/include" -L"$alsa_sysroot/usr/lib" '
                               '-Wl,-rpath-link,"$alsa_sysroot/usr/lib" -I"$output" -I"$source/src"'))
    compiler.write_text(replace(compiler.read_text(), '-o "$output/libmm-plugin-pecm30.so"',
                               '-o "$output/libmm-plugin-pecm30.so" -lasound'))
    compiler.write_text(replace(compiler.read_text(), '"$output/mm-ims-pecm30.c"',
                               '"$output/mm-speech-pecm30.c" "$output/pecm30-speech-lifecycle.c" '
                               '"$output/pecm30-speech-transport.c" "$output/pecm30-speech-protocol.c" '
                               '"$output/pecm30-speech-parameter-pool.c" "$output/pecm30-speech-prepare.c" '
                               '"$output/pecm30-speech-info.c" "$output/pecm30-speech-pcm.c" '
                               '"$output/pecm30-speech-route.c" '
                               '"$output/pecm30-speech-backend.c" '
                               '"$output/pecm30-speech-platform.c" "$output/mm-speech-platform-pecm30.c" '
                               '"$output/pecm30-speech-media-latch.c" '
                               '"$output/pecm30-speech-reservation.c" "$output/pecm30-speech-media-guard.c" "$output/pecm30-speech-session.c" '
                               '"$output/pecm30-speech-bus.c" '
                               '"$output/mm-ims-pecm30.c"'))
    manifest.update(candidate_source={path.name: digest(path) for path in output.iterdir() if path.name != 'source-manifest.json'},
                    native_speech_lifecycle_bridge_implemented=True, voice_audio_implemented=False,
                    ims_voice_mode20_list_merge=True, ims_voice_progress_validated_on_hardware=False,
                    native_speech_backend_installed=False, native_speech_enabled_by_default=False,
                    native_speech_setup_cleanup_hooks=True, native_speech_before_ims_disable=True,
                    native_speech_disable_start_guard=True,
                    native_speech_shutdown_coverage_complete=False, native_speech_prepare_shutdown_terminal=True,
                    native_speech_idle_claim_policy='handset-nonbt-cold-idle',
                    native_speech_nonbt_cold_rate_hz=48000,
                    native_speech_control_stop_barrier=True, native_speech_recovery_barrier=True,
                    native_speech_transport_implemented=True, native_speech_transport_automatic_open=False,
                    native_speech_terminal_release_primitive_implemented=True,
                    native_speech_parameter_pool_implemented=True, native_speech_prepare_implemented=True,
                    native_speech_prepare_automatic_run=False,
                    native_speech_explicit_idle_claim=True, native_speech_idle_claim_copies_parameters=False,
                    native_speech_hostless_pcm_implemented=True, native_speech_pcm_automatic_open=False,
                    native_speech_alsa_route_implemented=True, native_speech_route_automatic_open=False,
                    native_speech_concrete_backend_ops_implemented=True,
                    native_speech_backend_automatic_bind=True,
                    native_speech_backend_requires_cold_opt_in=True,
                    native_speech_platform_factory_implemented=True,
                    native_speech_platform_nv_readonly_gate_implemented=True,
                    native_speech_platform_permissions_gate_implemented=True,
                    native_speech_negotiated_profile_implemented=False,
                    native_speech_durable_route_checkpoint_implemented=True,
                    native_speech_durable_media_latch_implemented=True,
                    native_speech_wireplumber_gate_attestation_implemented=True,
                    native_speech_media_gate_bundle_required=True,
                    native_speech_media_gate_bundle_integrated=False,
                    native_speech_backend_async_fault_bridge_implemented=True,
                    native_speech_explicit_backend_retire_implemented=True,
                    native_speech_maintenance_retire_wired=False,
                    native_speech_reservation_implemented=True, native_speech_reservation_automatic_acquire=False,
                    native_speech_media_guard_implemented=True, native_speech_media_guard_automatic_acquire=False,
                    native_speech_media_pcm_availability_implemented=True, native_speech_jack_helper_cooperation_implemented=True,
                    native_speech_media_rootfs_files_installed=False,
                    native_speech_session_identity_implemented=True, native_speech_session_automatic_resolve=False,
                    native_speech_session_connector_implemented=True, native_speech_session_capabilities_changed=False,
                    native_speech_media_rootfs_sources={name: {'target': '/' + path, 'sha256': digest(output / name)}
                                                       for name, path in rootfs_files.items()},
                    native_speech_ucm_route_backend_implemented=False, native_speech_media_ownership_barrier_implemented=True,
                    native_speech_hardware_validated=False, native_speech_normal_channel_release_supported=True)
    if compile_plugin:
        environment = dict(os.environ, OUTPUT=str(output), MM_SOURCE=str(ROOT / 'reference/ModemManager-1.24.2'),
                           MM_HEADERS=str(ROOT / 'out/pecm30-modemmanager/sysroot'),
                           ALSA_SYSROOT=str(ROOT / 'out/pecm30-rootfs/staging'))
        subprocess.run(['sh', str(compiler)], env=environment, check=True)
        manifest['candidate_plugin_sha256'] = digest(output / 'libmm-plugin-pecm30.so')
    (output / 'source-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    parser.add_argument('--require-ims-prefix', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile, require_ims_prefix=options.require_ims_prefix), indent=2, sort_keys=True))
