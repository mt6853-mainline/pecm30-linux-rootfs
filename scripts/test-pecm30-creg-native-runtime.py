#!/usr/bin/env python3
"""Exercise the actual native-only hook and demonstrate why generic query readback is empty."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-modemmanager-creg-native-20261210'
BASELINE = ROOT / 'out/pecm30-modemmanager-creg-vendor-20261210'
SPECIFICATION = importlib.util.spec_from_file_location('creg_native_extract', ROOT / 'scripts/test-pecm30-telephony.py')
EXTRACTION = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACTION)


class NativeTests(unittest.TestCase):
    def test_only_CS_hook_changes(self):
        for path in CANDIDATE.glob('*.[ch]'):
            if path.name != 'mm-plugin-pecm30.c':
                self.assertEqual(path.read_bytes(), (BASELINE / path.name).read_bytes())
        candidate = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        baseline = (BASELINE / 'mm-plugin-pecm30.c').read_text()
        start = candidate.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
        end = candidate.index('static void\niface_3gpp_init (', start)
        previous_start = baseline.index('typedef struct {\n    MMPortSerialAt *ports[3];')
        previous_end = baseline.index('static void\niface_3gpp_init (', previous_start)
        self.assertEqual(candidate[:start] + candidate[end:], baseline[:previous_start] + baseline[previous_end:])
        actual = candidate[start:end]
        for forbidden in ('+CREG=0', '+CEREG=', '+CGREG=', '+CFUN', '+EFUN', 'get_port_primary', 'get_port_secondary'):
            self.assertNotIn(forbidden, actual)

    def compile_run(self, directory, source):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        binary = directory / 'test'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(directory), str(source), '-o', str(binary), *flags], check=True)
        subprocess.run([str(binary)], check=True)

    def test_actual_native_callbacks_and_empty_readback_rejection(self):
        source = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        start = source.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
        end = source.index('static void\niface_3gpp_init (', start)
        with tempfile.TemporaryDirectory(prefix='creg-native-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'creg-actual.inc').write_text(source[start:end])
            self.compile_run(directory, ROOT / 'scripts/tests/pecm30-creg-native-runtime.c')

    def test_actual_MM_URC_regex_preserves_vendor_mode3_but_consumes_mode1_readback(self):
        source = (ROOT / 'reference/ModemManager-1.24.2/src/mm-modem-helpers.c').read_text()
        start = source.index('static const gchar *creg_regex[] = {')
        end = source.index('\n};', start) + 3
        function_start = source.index('GPtrArray *\nmm_3gpp_creg_regex_get (')
        function_end = source.index('\n}\n', function_start) + 3
        actual = source[start:end] + '\n' + source[function_start:function_end]
        with tempfile.TemporaryDirectory(prefix='creg-URC-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'regex.inc').write_text(actual)
            harness = directory / 'regex.c'
            harness.write_text('''#include <gio/gio.h>
#include "regex.inc"
int main(void) {
    GPtrArray *regex = mm_3gpp_creg_regex_get(FALSE);
    gchar *response = g_strdup("\\r\\n+CREG: 3,1,\\\"580032\\\",\\\"221019002\\\",11,0,0\\r\\n");
    for (guint index = 0; index < regex->len; index++) {
        gchar *remaining = g_regex_replace_literal(g_ptr_array_index(regex, index), response, -1, 0, "", 0, NULL);
        g_assert_nonnull(remaining);
        g_free(response);
        response = remaining;
    }
    g_assert_cmpstr(response, ==, "\\r\\n+CREG: 3,1,\\\"580032\\\",\\\"221019002\\\",11,0,0\\r\\n");
    g_free(response);
    response = g_strdup("\\r\\n+CREG: 1,1\\r\\n");
    for (guint index = 0; index < regex->len; index++) {
        gchar *remaining = g_regex_replace_literal(g_ptr_array_index(regex, index), response, -1, 0, "", 0, NULL);
        g_assert_nonnull(remaining);
        g_free(response);
        response = remaining;
    }
    g_assert_cmpstr(response, ==, "");
    g_free(response);
    for (guint index = 0; index < regex->len; index++)
        g_regex_unref(g_ptr_array_index(regex, index));
    g_ptr_array_free(regex, TRUE);
    return 0;
}
''')
            self.compile_run(directory, harness)


if __name__ == '__main__':
    unittest.main()
