#!/usr/bin/env python3
"""Run native APN transactions against host-only AT/NV boundaries, never a device."""

import importlib.util
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('apn_builder', ROOT / 'scripts/build-pecm30-ims-core.py')
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)


class ApnTests(unittest.TestCase):
    def test_actual_durable_apn_lease_after_process_death_and_namespace_attacks(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (ROOT / 'scripts/tests/pecm30-ims-notify-lease-runtime.c').read_text()
            source = source.replace('pecm30-ims-notify-lease.c', 'pecm30-apn-lease.c')
            source = source.replace('Pecm30ImsNotifyLease', 'Pecm30ApnLease').replace('pecm30_ims_notify_', 'pecm30_apn_')
            source = source.replace('"pecm30-ims-notification"', '"pecm30-apn"').replace('PECM30-IMS-NOTIFY', 'PECM30-APN')
            marker = 'int\nmain (int argc, char **argv)'
            self.assertEqual(source.count(marker), 1)
            source = source.replace(marker, '''static void
test_default_profile_metadata (void)
{
    gint parent = fixture_open ();
    g_autoptr(GError) error = NULL;
    g_autofree gchar *transaction = g_uuid_string_random ();
    Pecm30ApnLease *lease = lease_open_at (parent, "fixture-binding", 1, &error);

    g_assert_nonnull (lease);
    g_assert_true (pecm30_apn_lease_prepare (lease, 1, transaction, &error));
    g_assert_true (pecm30_apn_lease_claim (lease, "fixture-binding", &error));
    pecm30_apn_lease_free (lease);
    lease = lease_open_at (parent, "fixture-binding", 1, &error);
    g_assert_nonnull (lease);
    g_assert_cmpint (pecm30_apn_lease_original (lease), ==, 1);
    g_assert_cmpstr (pecm30_apn_lease_transaction (lease), ==, transaction);
    g_assert_true (pecm30_apn_lease_remove (lease, "fixture-binding", &error));
    pecm30_apn_lease_free (lease);
    g_assert_no_error (error);
    close (parent);
}

''' + marker)
            source = source.replace('    g_test_init (&argc, &argv, NULL);',
                                    '    g_test_init (&argc, &argv, NULL);\n'
                                    '    g_test_add_func ("/pecm30/apn-lease/default-profile", test_default_profile_metadata);')
            generated = directory / 'apn-lease-test.c'
            generated.write_text(source)
            binary = directory / 'apn-lease-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(candidate), str(generated), '-o', str(binary), *flags], check=True)
            subprocess.run(['unshare', '-Ur', 'env', 'TMPDIR=' + str(directory), str(binary)],
                           env=dict(os.environ), check=True, timeout=30)

    def test_actual_native_callbacks_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source = (ROOT / 'scripts/mm-apn-pecm30.c').read_text()
            (directory / 'apn-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
            binary = directory / 'apn-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts'),
                            str(ROOT / 'scripts/tests/pecm30-apn-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)

    def test_package_links_the_shared_native_owner_and_separate_durable_lease(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            candidate = Path(directory) / 'candidate'
            manifest = BUILD.build(candidate)
            self.assertEqual(manifest['native_apn_command_dlci'], 1)
            self.assertTrue(manifest['native_apn_data_worker_integrated'])
            self.assertFalse(manifest['native_data_worker_legacy_full_table_clear'])
            build_script = (candidate / 'build-pecm30-modemmanager-plugin.sh').read_text()
            self.assertIn('"$output/mm-apn-pecm30.c" "$output/pecm30-apn-lease.c"', build_script)
            lease = (candidate / 'pecm30-apn-lease.c').read_text()
            self.assertIn('#define APN_DIRECTORY "pecm30-apn"', lease)
            self.assertIn('#define APN_ORIGINAL_MAX 1', lease)
            self.assertIn('PECM30-APN2', lease)
            self.assertNotIn('"pecm30-ims-control"', lease)
            self.assertNotIn('"pecm30-ims-notification"', lease)
            self.assertEqual((candidate / 'mm-apn-pecm30.c').read_bytes(), (ROOT / 'scripts/mm-apn-pecm30.c').read_bytes())
            self.assertEqual((candidate / 'pecm30-apn-protocol.h').read_bytes(), (ROOT / 'scripts/pecm30-apn-protocol.h').read_bytes())


if __name__ == '__main__':
    unittest.main()
