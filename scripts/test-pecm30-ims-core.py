#!/usr/bin/env python3
"""Compile native IMS state, bearer handshakes, durable intent and channel integration fully offline."""

import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ims_core_build', ROOT / 'scripts/build-pecm30-ims-core.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)


class ImsCoreTests(unittest.TestCase):
    def test_original_bearer_channel_and_all_lifetimes_are_integrated(self):
        mapping = json.loads((ROOT / 'artifacts/pecm30-sms-receive-20261209/original-complete-radio-mux-table.json').read_text())
        self.assertEqual(next(row['dlci'] for row in mapping if row.get('path') == '/dev/radio/pttycmd10'), 58)
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            manifest = BUILD.build(candidate)
            for name in ('mm-radio-pecm30.c', 'pecm30-ereg-lease.c', 'pecm30-telephony-protocol.h'):
                self.assertEqual(manifest['baseline_source'][name], manifest['candidate_source'][name])
            self.assertNotEqual(manifest['baseline_source']['mm-sms-pecm30.c'], manifest['candidate_source']['mm-sms-pecm30.c'])
            self.assertTrue(manifest['ims_dlci5_submit_exclusive'])
            self.assertTrue(manifest['ims_dlci5_defer_ack'])
            self.assertTrue(manifest['ims_dlci5_uncertain_submit_fence'])
            self.assertNotEqual(manifest['baseline_source']['mm-bearer-pecm30.c'], manifest['candidate_source']['mm-bearer-pecm30.c'])
            self.assertTrue(manifest['native_apn_data_worker_integrated'])
            self.assertTrue(manifest['native_apn_receipt_port_bound'])
            self.assertTrue(manifest['ims_passive_selection_reports'])
            self.assertTrue(manifest['ims_control_original_ports_bound'])
            self.assertIn('!g_strcmp0 (urcs[index], "EAPNINFO")', (candidate / 'mm-plugin-pecm30.c').read_text())
            self.assertFalse(manifest['native_data_worker_legacy_full_table_clear'])
            self.assertIn('#include "mm-bearer-apn-pecm30.inc"', (candidate / 'mm-bearer-pecm30.c').read_text())
            self.assertFalse(manifest['hardware_access'])
            self.assertFalse(manifest['live_deployment'])
            self.assertFalse(manifest['ims_registration_implemented'])
            self.assertTrue(manifest['ims_registration_controller_implemented'])
            self.assertFalse(manifest['ims_configuration_enabled_by_default'])
            self.assertTrue(manifest['ims_stop_before_registration_shutdown'])
            self.assertFalse(manifest['ims_registration_validated'])
            self.assertTrue(manifest['ims_controller_public_entrypoint_implemented'])
            self.assertFalse(manifest['ims_api_hardware_validated'])
            self.assertTrue(manifest['ims_network_reject_cleanup_native_lock'])
            self.assertTrue(manifest['ims_orphan_notification_shutdown_barrier'])
            second = Path(directory) / 'relocated'
            BUILD.build(second)
            for name in ('pecm30-ims-dbus-generated.c', 'pecm30-ims-dbus-generated.h'):
                self.assertEqual((candidate / name).read_bytes(), (second / name).read_bytes())
                self.assertNotIn(str(ROOT), (candidate / name).read_text())
            plugin = (candidate / 'mm-plugin-pecm30.c').read_text()
            self.assertLess(plugin.index('pecm30_sms_receive_dispose (MM_BASE_MODEM (self))'),
                            plugin.index('pecm30_ims_dispose (MM_BASE_MODEM (self))'))
            self.assertIn('void pecm30_sms_receive_dispose (MMBaseModem *modem);',
                          (candidate / 'mm-sms-receive-pecm30.h').read_text())
            for text in ('pecm30_ims_setup (MM_BASE_MODEM (self))', 'pecm30_ims_dispose (MM_BASE_MODEM (self))',
                         'mm_port_serial_close (MM_PORT_SERIAL (self->ims_data_port))',
                         'g_clear_object (&self->ims_data_port)', '"gsmtty58"'):
                self.assertIn(text, plugin)
            mux = (candidate / 'pecm30-gsm-mux.py').read_text()
            self.assertIn('(1, 2, 3, 5, 59, 45, 44, 58)', mux)
            self.assertIn('"ims_anchor": "cold-before-probe-v1"', mux)
            self.assertFalse(manifest['ims_base_mux_preserved'])
            self.assertTrue(manifest['ims_cold_mux_attach_required'])
            self.assertTrue(manifest['ims_readonly_transport_probe_before_intent'])
            self.assertIn('KERNEL=="gsmtty58"', (candidate / '78-mm-pecm30-native.rules').read_text())
            self.assertIn('"$output/mm-ims-pecm30.c"', (candidate / 'build-pecm30-modemmanager-plugin.sh').read_text())
            observer = (candidate / 'mm-ims-pecm30.c').read_text()
            for forbidden in ('EIMS=', 'EIMSPDN=', 'CGACT=', 'EAPNACT=', 'CMGS=', 'ATD', '/dev/', 'system (',
                              'EPVSSET', 'pecm30_ims_config_command ('):
                self.assertNotIn(forbidden, observer)
            self.assertTrue(manifest['ims_provisioning_readonly'])
            self.assertEqual(manifest['ims_provisioning_keys'], ['sms_over_ip'])
            self.assertTrue(manifest['ims_provisioning_async_result_required'])
            self.assertTrue(manifest['ims_configuration_inspection_readonly'])
            self.assertEqual(manifest['ims_configuration_inspection_keys'], ['report_eimsreginfo_urc'])
            self.assertTrue(manifest['ims_configuration_inspection_one_attempt_per_owner'])
            self.assertFalse(manifest['ims_configuration_inspection_live_validated'])
            self.assertTrue(manifest['ims_sms_policy_inspection_readonly'])
            self.assertEqual(manifest['ims_sms_policy_inspection_key'], 'ipol_ims_no_voice_sup_sms_enable')
            self.assertTrue(manifest['ims_sms_policy_inspection_async_result_required'])
            self.assertFalse(manifest['ims_sms_policy_inspection_live_validated'])
            self.assertNotIn('ECFGSET', observer)
            self.assertTrue(manifest['ims_registration_reports_passive'])
            self.assertTrue(manifest['ims_eireg_report_passive'])
            self.assertTrue(manifest['ims_eregrt_passive_timer_report'])
            self.assertTrue(manifest['ims_shutdown_contradiction_guard'])
            self.assertEqual(manifest['ims_eireg_report_field_counts'], [7, 8])
            self.assertFalse(manifest['ims_eireg_extension_semantics_known'])
            self.assertFalse(manifest['ims_eireg_proves_engine_off'])
            self.assertFalse(manifest['ims_registration_report_strings_retained'])
            self.assertFalse(manifest['ims_registration_reports_prove_registration'])
            self.assertEqual(manifest['ims_mux_capability_profile'], 'net-admin-sys-admin-no-ptrace-v1')
            self.assertTrue(manifest['ims_mux_privileges_limited_before_tty'])
            self.assertTrue(manifest['ims_bearer_handshake_implemented'])
            self.assertFalse(manifest['bearer_handshake_enabled_by_default'])
            self.assertTrue(manifest['ims_notification_durable_lease'])
            self.assertTrue(manifest['orphan_subscription_recovery_implemented'])
            self.assertTrue(manifest['ims_orphan_recovery_requires_quiet_v2_pair'])
            self.assertFalse(manifest['ims_legacy_orphan_recovery'])
            self.assertFalse(manifest['ims_uncertain_orphan_recovery'])
            self.assertFalse(manifest['ims_orphan_recovery_live_validated'])
            controller = (candidate / 'mm-ims-bearer-pecm30.c').read_text()
            for forbidden in ('EIMS=', 'EIMSCFG=', 'CGACT=', 'EAPNACT=', 'CMGS=', 'ATD', '/dev/',
                              'system (', 'g_timeout_add'):
                self.assertNotIn(forbidden, controller)
            controller = (candidate / 'mm-ims-control-pecm30.c').read_text()
            for forbidden in ('EIMS=', 'CGACT=', 'EAPNACT=', 'CMGS=', 'ATD', '/dev/', 'system ('):
                self.assertNotIn(forbidden, controller)
            self.assertIn('"+EIMSCFG=0,0,0,0,0,0"', controller)
            self.assertIn('ims_control_arm_deadline (control, 90)', controller)
            self.assertIn('ims_control_arm_deadline (control, 30)', controller)
            self.assertIn('"mm-ims-shutdown-pecm30.inc"', plugin)
            lease = (candidate / 'pecm30-ims-control-lease.c').read_text()
            self.assertIn('/parameters/md_exceptions', lease)
            self.assertIn('PECM30-IMS-CONTROL1', lease)
            self.assertNotIn('"pecm30-ims-notification"', lease)
            baseline = (ROOT / 'out/pecm30-recovery-budget-20261210/candidate-v1/mm-plugin-pecm30.c').read_text()
            marker = 'typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;'
            original = baseline[baseline.index(marker):baseline.index('static void\niface_3gpp_init (', baseline.index(marker))]
            current = plugin[plugin.index(marker):plugin.index('static void\niface_3gpp_init (', plugin.index(marker))]
            self.assertEqual(current, original)
            self.assertIn('base_modem_class->disable = disable_with_ims;', plugin)
            self.assertIn('base_modem_class->disable_finish = disable_with_ims_finish;', plugin)
            self.assertNotIn('base_modem_class->terse', plugin)
            self.assertNotIn('base_modem_class->sync', plugin)
            self.assertTrue(manifest['ims_quick_suspend_path_preserved'])
            shutdown = (candidate / 'mm-ims-shutdown-pecm30.inc').read_text()
            self.assertNotIn('disable_unsolicited_registration_events', shutdown)
            dropin = (candidate / 'ModemManager-pecm30-ims-stop.conf').read_text()
            self.assertIn('pecm30-ims-shutdown.py --execute --expect-main-pid=${MAINPID}', dropin)
            self.assertIn('TimeoutStopSec=150s', dropin)
            self.assertTrue((candidate / 'pecm30-ims-shutdown.py').is_file())
            self.assertTrue(manifest['ims_pre_sigterm_disable_dropin'])
            main = (ROOT / 'reference/ModemManager-1.24.2/src/main.c').read_text()
            self.assertIn('#define MAX_SHUTDOWN_TIME_SECS 20', main)
            cli = (ROOT / 'reference/ModemManager-1.24.2/cli/mmcli-common.c').read_text()
            self.assertIn('g_str_equal (mm_modem_get_device (modem), modem_uid)', cli)

    def test_actual_notification_lease_in_an_isolated_root_namespace(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            binary = directory / 'ims-notify-lease-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(candidate), str(ROOT / 'scripts/tests/pecm30-ims-notify-lease-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'env', 'TMPDIR=' + str(directory), str(binary)], check=True)

    def test_actual_configuration_lease_and_both_namespace_boundaries(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (ROOT / 'scripts/tests/pecm30-ims-notify-lease-runtime.c').read_text()
            source = source.replace('pecm30-ims-notify-lease.c', 'pecm30-ims-control-lease.c')
            source = source.replace('Pecm30ImsNotifyLease', 'Pecm30ImsControlLease').replace('pecm30_ims_notify_', 'pecm30_ims_control_')
            source = source.replace('"pecm30-ims-notification"', '"pecm30-ims-control"').replace('PECM30-IMS-NOTIFY', 'PECM30-IMS-CONTROL')
            generated = directory / 'configuration-lease-test.c'
            generated.write_text(source)
            binary = directory / 'configuration-lease-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-DPECM30_TEST_IMS_CONTROL_LEASE', '-DPECM30_OTHER_IMS_DIRECTORY="pecm30-ims-notification"', '-I', str(candidate),
                            str(generated), '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'env', 'TMPDIR=' + str(directory), str(binary)], check=True)

    def test_actual_ims_callbacks_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source = (ROOT / 'scripts/mm-ims-pecm30.c').read_text()
            (directory / 'ims-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            source = (ROOT / 'scripts/mm-ims-bearer-pecm30.c').read_text()
            (directory / 'ims-bearer-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            source = (ROOT / 'scripts/mm-ims-control-pecm30.c').read_text()
            (directory / 'ims-control-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            (directory / 'ims-shutdown-actual.inc').write_text((ROOT / 'scripts/mm-ims-shutdown-pecm30.inc').read_text())
            binary = directory / 'ims-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/tests/pecm30-ims-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)

    def test_actual_recovery_controller_and_pair_leases_after_real_process_crashes(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            for name, implementation in (
                ('ims-actual.inc', 'mm-ims-pecm30.c'),
                ('ims-bearer-actual.inc', 'mm-ims-bearer-pecm30.c'),
                ('ims-control-actual.inc', 'mm-ims-control-pecm30.c'),
            ):
                source = (candidate / implementation).read_text()
                (directory / name).write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            (directory / 'ims-shutdown-actual.inc').write_text((candidate / 'mm-ims-shutdown-pecm30.inc').read_text())
            binary = directory / 'ims-recovery-filesystem-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(candidate), '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/tests/pecm30-ims-recovery-filesystem.c'),
                            str(candidate / 'pecm30-ims-control-lease.c'), str(candidate / 'pecm30-ims-notify-lease.c'),
                            '-Wl,--wrap=pecm30_ims_control_binding_load,--wrap=pecm30_ims_notify_binding_load',
                            '-o', str(binary), *flags], check=True)
            environment = dict(os.environ, PECM30_PRIVATE_RUN_NAMESPACE='1',
                               PECM30_TEST_PARENT_MNT_NAMESPACE=os.readlink('/proc/self/ns/mnt'))
            subprocess.run(['unshare', '-Ur', '-m', 'sh', '-eu', '-c',
                            'mount --make-rprivate /; mount -t tmpfs -o mode=0755,nosuid,nodev pecm30-test /run; exec "$1"',
                            'ims-recovery-test', str(binary)], env=environment, timeout=60, check=True)

    def test_actual_integrated_sms_receiver_including_dlci58(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'mm-glib', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (candidate / 'mm-sms-receive-pecm30.c').read_text()
            (directory / 'receive-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            sender = (candidate / 'mm-sms-pecm30.c').read_text()
            context = sender[sender.index('typedef struct {\n    MMSmsPecm30 *sms;'):sender.index('G_DEFINE_TYPE')]
            callbacks = sender[sender.index('static void\nsms_ready ('):sender.index('static void\nsms_storage_locked (')]
            (directory / 'submission-actual.inc').write_text(context + 'static void sms_next (GTask *task);\n' + callbacks)
            binary = directory / 'sms-receiver-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-DPECM30_TEST_IMS_SMS', '-DPECM30_TEST_IMS_DLCI58', '-DPECM30_TEST_SHARED_DLCI5', '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-fno-pie', '-no-pie', '-I', str(directory), '-I', str(candidate),
                            str(ROOT / 'scripts/tests/pecm30-sms-receive-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
