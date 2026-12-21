#!/usr/bin/env python3
"""Host-only shared APN callbacks and private IPC; never opens target hardware."""

import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('shared_apn_build', 'build-pecm30-ims-core.py')
WORKER = load('shared_apn_worker', 'pecm30-cellular-mm-worker.py')
BINDING = 'f28fd3ef-a2e8-4bce-9f8d-015d362c09a0:PECM30TEST000001:43663:44372:1'


class SharedApnTests(unittest.TestCase):
    def test_actual_bearer_preparation_callbacks_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            candidate = directory / 'candidate'
            BUILD.build(candidate)
            source = (candidate / 'mm-bearer-pecm30.c').read_text()
            start = source.index('typedef struct {')
            end = source.index('static gboolean data_binding_valid', start)
            (directory / 'bearer-types.inc').write_text(source[start:end])
            helpers = []
            for name in ('clear_cancellable', 'worker_failed', 'connect_cancelled', 'dispose'):
                start = source.index(f'static void\n{name} (')
                end = source.index('\n}', start) + 2
                helpers.append(source[start:end])
            (directory / 'bearer-helpers.inc').write_text('\n\n'.join(helpers))
            binary = directory / 'bearer-apn-test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(candidate),
                            str(ROOT / 'scripts/tests/pecm30-bearer-apn-runtime.c'), '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)

    def test_c_relay_and_python_worker_have_identical_exact_command_allowlists(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        commands = ['AT', 'AT+CPIN?', 'AT+CEREG?', 'AT+CGATT?', 'AT+EDALLOW=1', 'AT+EDALLOW=2,1',
                    'AT+ECNCFG=1,0,,0', 'AT+EIFCONFIG=3', WORKER.PLAN.activation_command(),
                    'AT+EAPNACT=0,1,1', 'AT+EPDN=1,"ifst",20', 'AT+EPDN=1,"addr"',
                    'AT+EIF=100,"ifst","up",1', 'AT+EIF=100,"ifst","up",3', 'AT+EIF=100,"ifst","down",0']
        allowed = len(commands)
        commands += ['AT+EAPNSET', 'AT+EAPNLOCK=1', 'AT+EAPNLOCK=0', 'AT+EAPNSET="ims",1,"",""',
                     'at+eapnset', 'AT+eapnset', ' AT', 'AT\n', 'AT+CGATT?;+EAPNSET',
                     'AT+CGATT?+EAPNSET', 'AT+CGATT?\rAT+EAPNSET', 'AT+CFUN=0', 'ATD10086;',
                     'AT+EPDN=1,"addr";+EAPNSET', 'AT+EAPNACT=1,"ims","ims",0',
                     'AT+EIF=100,"ifst","up",1+EAPNLOCK=1']
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            source = directory / 'guard.c'
            source.write_text('''#include "pecm30-data-guard.h"
#include <stdio.h>
int main (int count, char **arguments) {
    for (int index = 1; index < count; index++)
        printf ("%d\\n", pecm30_native_data_command (arguments[index]));
    return 0;
}
''')
            binary = directory / 'guard'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'scripts'),
                            str(source), '-o', str(binary), *flags], check=True)
            result = subprocess.check_output([str(binary), *commands], text=True).splitlines()
        expected = [True] * allowed + [False] * (len(commands) - allowed)
        self.assertEqual([value == '1' for value in result], expected)
        self.assertEqual([WORKER.native_command_allowed(command) for command in commands], expected)

    def test_receipts_cross_real_private_pipe_without_hardware(self):
        fixture = '''import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('pipe_worker', sys.argv[1])
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
sent = []
transport = worker.MMTransport(lambda: None, lambda *event: None,
    binding_loader=lambda: sys.argv[2], emit=lambda record, **options: sent.append(record))
try:
    transport.feed(sys.stdin.readline().rstrip('\\n'))
    transport.begin(1, 'AT+CGATT?', 8)
    result = {'accepted': True, 'sent': sent}
except ValueError:
    result = {'accepted': False, 'sent': sent}
print(json.dumps(result))
'''
        for record, accepted in ((f'APN_READY\tcmnet\t1\t{WORKER.encode(BINDING)}', True),
                                 (f'APN_READY\tims\t1\t{WORKER.encode(BINDING)}', False),
                                 (f'APN_READY\tcmnet\t1\t{WORKER.encode(BINDING[:-1] + "2")}', False),
                                 ('CANCEL', False)):
            process = subprocess.run([sys.executable, '-c', fixture,
                                      str(ROOT / 'scripts/pecm30-cellular-mm-worker.py'), BINDING],
                                     input=record + '\n', capture_output=True, text=True, check=True, timeout=10)
            result = json.loads(process.stdout)
            self.assertEqual(result['accepted'], accepted)
            self.assertEqual(len(result['sent']), int(accepted))
            if accepted:
                self.assertEqual(result['sent'][0], f'AT\t1\t8\t{WORKER.encode("AT+CGATT?")}')


if __name__ == '__main__':
    unittest.main()
