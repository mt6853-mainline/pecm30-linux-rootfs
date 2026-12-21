#!/usr/bin/env python3
"""Replay only the feature responses from the private LHIF registration trace."""

import hashlib
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / 'artifacts/pecm30-ims-lhif-live-20261213/registration.log'
ANDROID = ROOT / 'artifacts/pecm30-modem-bootstrap-20261204/android-ccci-dump-20261205.txt'


def features(channel):
    rows = TRACE.read_text().splitlines()
    start, = [index for index, row in enumerate(rows) if f"gsmtty{channel}/at] --> 'AT+EMDVER?<CR>'" in row]
    pieces = []
    for row in rows[start+1:]:
        if f'gsmtty{channel}/at] --> ' in row:
            break
        match = re.search(rf"gsmtty{channel}/at\] <-- '(.*)'$", row)
        if match:
            pieces.append(match[1])
        if ''.join(pieces).endswith('<LF>OK<CR><LF>'):
            break
    lines = [line.strip() for line in ''.join(pieces).replace('<CR>', '').split('<LF>') if line.strip()]
    if lines[0] == 'AT+EMDVER?':
        lines.pop(0)
    if lines.pop() != 'OK' or not lines or not all(line.startswith('+EMDVER:') for line in lines):
        raise ValueError('unexpected feature framing')
    return '\n'.join(lines)


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=ROOT / 'out')))
        cls.binary = directory / 'features'
        source = directory / 'features.c'
        source.write_text('''#include "pecm30-ims-protocol.h"
int main(int argc, char **argv) {
    guint version = 0;
    return !(argc == 2 && pecm30_ims_features_parse(argv[1], &version, TRUE) && version == 3);
}
''')
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I', ROOT / 'scripts', source,
                        '-o', cls.binary, *flags], check=True)

    def test_factory_order(self):
        lines = [line for line in ANDROID.read_bytes().split(b'\n') if b'C:176,12(' in line and b' W: ' in line]
        positions = [index for index, line in enumerate(lines) if line.rstrip().endswith(rb'AT+EMDRSRA=1\r')]
        self.assertTrue(positions)
        first = positions[0]
        self.assertTrue(lines[first - 1].rstrip().endswith(b'[F9][07][EF][1B]'))
        self.assertTrue(lines[first + 2].rstrip().endswith(b'[F9][B7][EF]!'))
        self.assertTrue(lines[first + 3].rstrip().endswith(rb'AT+EIFCONFIG=3\r\n'))
        self.assertNotRegex(TRACE.read_text(), r'--> .AT\+(?:EMDRSRA|EIFCONFIG)=')

    def test_same_session(self):
        for channel in (5, 58):
            data = features(channel)
            self.assertEqual(subprocess.run([self.binary, data]).returncode, 0)
            print('channel', channel, 'lines', len(data.splitlines()), 'digest', hashlib.sha256(data.encode()).hexdigest())

    def test_unrecognized_features_block_private_activation(self):
        for channel in (5, 58):
            data = features(channel)
            for key in ('MD_RSRA', 'MD_MultiHoming'):
                entry, = [row for row in data.splitlines() if key in row]
                for substitute in ('', entry + '\n' + entry, entry.replace('"1"', '"0"'), entry.replace('"1"', '"2"')):
                    self.assertEqual(subprocess.run([self.binary, data.replace(entry, substitute)]).returncode, 1)


if __name__ == '__main__':
    unittest.main()
