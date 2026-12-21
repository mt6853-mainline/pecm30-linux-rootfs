#!/usr/bin/env python3
"""Exercise actual native ECREG filter ownership, error cleanup and disable-time restoration."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-modemmanager-ecreg-filter-20261210'
BASELINE = ROOT / 'out/pecm30-modemmanager-ecreg-query-20261210'


class FilterTests(unittest.TestCase):
    def test_only_CS_policy_and_its_disable_hook_change(self):
        candidate = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        baseline = (BASELINE / 'mm-plugin-pecm30.c').read_text()
        marker = 'typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;'
        start, previous_start = candidate.index(marker), baseline.index(marker)
        end = candidate.index('static void\niface_3gpp_init (', start)
        previous_end = baseline.index('static void\niface_3gpp_init (', previous_start)
        restored = candidate[:start] + candidate[end:]
        for assignment in ('    iface->disable_unsolicited_registration_events = disable_state_only_cs_registration;\n',
                           '    iface->disable_unsolicited_registration_events_finish = enable_state_only_cs_registration_finish;\n'):
            restored = restored.replace(assignment, '')
        self.assertEqual(restored, baseline[:previous_start] + baseline[previous_end:])
        for path in CANDIDATE.glob('*.[ch]'):
            if path.name != 'mm-plugin-pecm30.c':
                self.assertEqual(path.read_bytes(), (BASELINE / path.name).read_bytes())
        for forbidden in ('"+CREG=', '"+EREG=', '"+CEREG=', '"+CGREG=', 'open (', 'write ('):
            self.assertNotIn(forbidden, candidate[start:end])

    def test_actual_native_apply_readback_and_failure_cleanup(self):
        source = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        start = source.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
        end = source.index('static void\niface_3gpp_init (', start)
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='ecreg-filter-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'ecreg-actual.inc').write_text(source[start:end])
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-ecreg-filter-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
