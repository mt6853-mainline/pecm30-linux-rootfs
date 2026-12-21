#!/usr/bin/env python3
"""Compile the local stock-profile candidate's actual feature negotiation and serialization."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-md-loader/module'


def function_source(source, name):
    match = re.search(r'\b' + name + r'\s*\(', source)
    if match is None:
        raise ValueError('missing actual function ' + name)
    start = source.rfind('\nstatic ', 0, match.start()) + 1
    opening = source.index('\n{', match.end()) + 1
    lexical = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*.*?\*/',
                     lambda found: ' ' * len(found[0]), source, flags=re.S)
    depth = 0
    for position in range(opening, len(source)):
        depth += (lexical[position] == '{') - (lexical[position] == '}')
        if depth == 0:
            return source[start:position + 1]
    raise ValueError('unclosed actual function ' + name)


class StockProfileTests(unittest.TestCase):
    def test_actual_negotiation_wire_table_and_ccism_gate(self):
        source = (CANDIDATE / 'pecm30-md-loader.c').read_text()
        constants = ('CCCI_FEATURE_MUST', 'CCCI_FEATURE_OPTIONAL', 'CCCI_FEATURE_NOT_SUPPORT',
                     'AP_MD_NC_BASE', 'MD_RUNTIME_OFFSET', 'MD_RUNTIME_AP_SIZE', 'MD_RUNTIME_MD_SIZE',
                     'CCISM_SHM_INIT', 'CCISM_SHM_INIT_DONE')
        definitions = []
        for name in constants:
            match = re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)
            self.assertIsNotNone(match, name)
            definitions.append(match[0])
        structures = source[source.index('struct ccci_feature_support {'):source.index('static bool inspect;')]
        functions = ('ap_feature_support', 'ap_feature_version', 'runtime_feature_support',
                     'append_runtime_feature', 'prepare_runtime_data', 'ccism_poll')
        actual = '\n'.join(definitions + [structures] + [function_source(source, name) for name in functions])
        with tempfile.TemporaryDirectory(prefix='stock-ccism-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'stock-actual.inc').write_text(actual)
            binary = directory / 'test-stock'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-stock-ccism-profile.c'),
                            '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
            captured = ROOT / 'artifacts/pecm30-radio-auto-recovery-20261210/device-live/var/lib/pecm30-radio-auto-recovery-20261210'
            runtime = captured / 'runtime-features-738f9bcd-5953-44ef-aab1-9b065dcf2a98/AP-runtime.bin'
            journal = ROOT / 'artifacts/pecm30-radio-ccism-boundary-20261210/device-live/var/lib/pecm30-radio-startup/assets/runs/738f9bcd-5953-44ef-aab1-9b065dcf2a98/runtime/dmesg.log'
            matches = re.findall(r'md feature\[([0-9]+)\] mask=([0-9]+) version=([0-9]+)', journal.read_text())
            features = {int(identifier): int(mask) | int(version) << 4 for identifier, mask, version in matches}
            self.assertEqual(set(features), set(range(64)))
            query = directory / 'actual-query.bin'
            query.write_bytes(bytes(features[identifier] for identifier in range(64)))
            subprocess.run([str(binary), str(query), str(runtime)], check=True)

    def test_candidate_wrapper_has_explicit_non_negotiated_record(self):
        source = (ROOT / 'scripts/pecm30-md-runtime-test').read_text()
        self.assertIn('test -r "$parameters/ccism_scp_supported"', source)
        self.assertIn('if [ "$(cat "$parameters/ccism_scp_supported")" = Y ]; then', source)
        self.assertIn('"SHM_INIT_sent":false,"MD_STATE_sent":false,"ring_initialized":false', source)
        self.assertIn('test "$(cat "$parameters/ccism_scp_supported")" = N', source)
        self.assertNotIn('PASS: HS2, SCP handshake', source)
        subprocess.run(['sh', '-n', str(ROOT / 'scripts/pecm30-md-runtime-test')], check=True)


if __name__ == '__main__':
    unittest.main()
