#!/usr/bin/env python3
"""Exercise the real shell trace restoration on owned, already-restored and foreign values."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/pecm30-radio-capture-mux-rx.sh'


class TraceTests(unittest.TestCase):
    def test_default_never_accesses_device(self):
        result = subprocess.run(['bash', str(SOURCE)], text=True, capture_output=True, check=True)
        self.assertIn('"hardware_access":false', result.stdout)

    def test_real_restore_changes_only_owned_trace_and_is_idempotent(self):
        source = SOURCE.read_text()
        body = source[source.index('restore_trace()'):source.index('\ncase "${1:-}"')]
        for value in ('0', '1', '2'):
            with self.subTest(value=value), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                parameter = directory / 'at_rx_dump'
                parameter.write_text(value)
                (directory / 'original-value').write_text('0')
                code = (f'set -eu\nEVIDENCE="{directory}"\nPARAMETER="{parameter}"\n'
                        'identity() { :; }\n' + body + '\nrestore_trace\nrestore_trace\n')
                result = subprocess.run(['bash', '-c', code], text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, value in ('0', '1'))
                self.assertEqual(parameter.read_text().strip(), '2' if value == '2' else '0')
                self.assertEqual((directory / 'restored').exists(), value in ('0', '1'))

    def test_real_restore_does_not_write_on_wrong_identity(self):
        source = SOURCE.read_text()
        body = source[source.index('restore_trace()'):source.index('\ncase "${1:-}"')]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            parameter = directory / 'at_rx_dump'
            parameter.write_text('1')
            (directory / 'original-value').write_text('0')
            code = (f'set -eu\nEVIDENCE="{directory}"\nPARAMETER="{parameter}"\n'
                    'identity() { return 1; }\n' + body + '\nif restore_trace; then exit 88; else exit 9; fi\n')
            result = subprocess.run(['bash', '-c', code], text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(parameter.read_text(), '1')
            self.assertFalse((directory / 'restored').exists())

    def test_unknown_original_value_is_preserved_even_when_restore_is_in_a_conditional(self):
        source = SOURCE.read_text()
        body = source[source.index('restore_trace()'):source.index('\ncase "${1:-}"')]
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            parameter = directory / 'at_rx_dump'
            parameter.write_text('1')
            (directory / 'original-value').write_text('1')
            code = (f'set -eu\nEVIDENCE="{directory}"\nPARAMETER="{parameter}"\n'
                    'identity() { :; }\n' + body + '\nif restore_trace; then exit 88; else exit 9; fi\n')
            result = subprocess.run(['bash', '-c', code], text=True, capture_output=True)
            self.assertEqual(result.returncode, 9)
            self.assertEqual(parameter.read_text(), '1')
            self.assertFalse((directory / 'restored').exists())


if __name__ == '__main__':
    unittest.main()
