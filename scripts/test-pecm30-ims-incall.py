#!/usr/bin/env python3
"""Use the actual MM event and speech paths with two synthetic slots and deferred completions."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'reference/ModemManager-1.24.2/src/mm-iface-modem-voice.c'
SCRIPTS = ROOT / 'scripts'


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--original', action='store_true')
    mode.add_argument('--arm64', action='store_true')
    options = parser.parse_args()
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != '4e1b97e311c69df10afcb821095c7fa479a1e96a1b46bf2bc60180c6d9d7f05e':
        raise ValueError('unexpected ModemManager voice source')
    with tempfile.TemporaryDirectory(dir=ROOT / 'out', prefix='incall-') as directory:
        work = Path(directory)
        target = work / SOURCE.name
        target.write_bytes(SOURCE.read_bytes())
        if not options.original:
            subprocess.run(['patch', '--batch', '--fuzz=0', target, SCRIPTS / 'pecm30-mm-incall.patch'], check=True)
            subprocess.run(['patch', '--batch', '--fuzz=0', target, SCRIPTS / 'pecm30-mm-cutoff.patch'], check=True)
        source = target.read_text()
        start = source.index('typedef enum {\n    IN_CALL_SETUP_STEP_FIRST,')
        end = source.index('static void\nsetup_in_call_event_handling (', start)
        (work / 'incall-actual.inc').write_text(source[start:end])
        bridge = (SCRIPTS / 'mm-speech-pecm30.c').read_text()
        (work / 'mm-speech-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', bridge, flags=re.M))
        fixture = (SCRIPTS / 'tests/pecm30-mm-speech-runtime.c').read_text()
        (work / 'mm-speech-fixture.inc').write_text(fixture[:fixture.index('static void\nnative_setup_completed')])
        if options.arm64:
            sysroot = ROOT / 'out/pecm30-rootfs/staging'
            output = ROOT / 'out/pecm30-ims-cutoff-20261214/incall-arm64'
            output.parent.mkdir(exist_ok=True)
            subprocess.run(['aarch64-linux-gnu-gcc', '--sysroot=' + str(sysroot), '-std=gnu11', '-O2', '-Wall', '-Wextra',
                            '-Werror', '-Wno-unused-function', '-Wno-unused-parameter', '-Wno-cast-function-type',
                            '-I', work, '-I', SCRIPTS, '-I', SCRIPTS / 'tests', '-I', sysroot / 'usr/include/glib-2.0',
                            '-I', sysroot / 'usr/lib/glib-2.0/include', SCRIPTS / 'tests/pecm30-ims-incall-runtime.c',
                            '-L', sysroot / 'usr/lib', '-Wl,-rpath-link,' + str(sysroot / 'usr/lib'), '-lgio-2.0',
                            '-lgobject-2.0', '-lglib-2.0', '-o', output], check=True)
            return
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        binary = work / 'incall'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                        '-Wno-unused-function', '-Wno-cast-function-type', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-fno-pie', '-no-pie', '-I', work, '-I', SCRIPTS, '-I', SCRIPTS / 'tests',
                        SCRIPTS / 'tests/pecm30-ims-incall-runtime.c', '-o', binary, *flags], check=True)
        if not options.original:
            subprocess.run([binary], check=True, timeout=8)
            return
        for case, counter in [('ended-during-setup', 'backend.stops'), ('active-during-cleanup', 'backend.starts')]:
            run = subprocess.run([binary, '-p', '/incall/' + case], capture_output=True, text=True, timeout=8)
            print(run.stdout, run.stderr, flush=True)
            if not run.returncode or 'assertion failed (' + counter not in run.stdout + run.stderr:
                raise ValueError('expected original missed event was not reproduced')


if __name__ == '__main__':
    main()
