#!/usr/bin/env python3
"""Run the actual native registration and recovery code with asynchronous GLib tasks."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'out/pecm30-modemmanager'
SPECIFICATION = importlib.util.spec_from_file_location('extraction', ROOT / 'scripts/test-pecm30-telephony.py')
EXTRACTION = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACTION)


class RadioRuntimeTests(unittest.TestCase):
    def test_actual_registration_and_recovery(self):
        source = (OUTPUT / 'mm-radio-pecm30.c').read_text()
        declaration = source[source.index('typedef struct {'):source.index('} Pecm30Radio;') + len('} Pecm30Radio;')]
        actual = '\n'.join((declaration, EXTRACTION.function_source(source, 'radio_for_task'),
                            EXTRACTION.function_source(source, 'mode_change_finish'),
                            source[source.index('static void\nhome_registration_ready'):source.index('static void\nsignal_ready')]))
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'mm-glib', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='radio-runtime-', dir=OUTPUT) as directory:
            (Path(directory) / 'radio-actual.inc').write_text(actual)
            binary = OUTPUT / 'test-radio-runtime'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', str(OUTPUT), '-I', directory, str(ROOT / 'scripts/tests/pecm30-radio-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
