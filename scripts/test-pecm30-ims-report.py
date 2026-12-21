#!/usr/bin/env python3
"""Offline checks with the local ModemManager 1.24.2 AT port, TPDU and CLCC decoders."""

from pathlib import Path
import argparse
import json
import os
import re
import shlex
import subprocess


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-route-20261213'
BUILD = WORK / 'mm-test'


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice', type=Path, help='also replay voice indications from this plugin build')
    settings = parser.parse_args()
    if not (BUILD / 'build.ninja').is_file():
        subprocess.run(['meson', 'setup', BUILD, ROOT / 'reference/ModemManager-1.24.2', '--wrap-mode=nodownload',
                        '-Dtests=true', '-Dudev=false', '-Dudevdir=/usr/lib/udev', '-Dpolkit=no',
                        '-Dsystemd_suspend_resume=false', '-Dsystemd_journal=false', '-Dmbim=false', '-Dqmi=false',
                        '-Dqrtr=false', '-Dintrospection=false'], check=True)
    subprocess.run(['ninja', '-C', BUILD, '-j6', 'src/tests/test-at-serial-port', 'src/tests/test-sms-part-3gpp'], check=True)
    source = (ROOT / 'scripts/pecm30-ims-sms-receive.c').read_text()
    start = source.index('static gchar *\nreceive_report_pdu ')
    end = source.index('static void\ndirect_sms_received ', start)
    pattern = source.split('receiver->regex = ', 1)[1].split(';', 1)[0]
    (BUILD / 'report-actual.inc').write_text(source[start:end] + 'static GRegex *\nreport_regex (void)\n{\n    return ' +
                                             pattern + ';\n}\n')
    commands = json.loads((BUILD / 'compile_commands.json').read_text())
    fixtures = [('real', 'test-sms-part-3gpp', []), ('port', 'test-at-serial-port', [])]
    if settings.voice:
        candidate = settings.voice.resolve()
        plugin = (candidate / 'mm-plugin-pecm30.c').read_text()
        voice_pattern, = re.findall(r'GRegex\) progress = g_regex_new \(("[^"\n]+"),', plugin)
        fixtures.append(('voice', 'test-at-serial-port', ['-I', candidate, '-DVOICE_PATTERN=' + voice_pattern]))
        observer = (candidate / 'mm-ims-pecm30.c').read_text()
        if 'ims_set_handlers (' in observer:
            regex = observer[observer.index('static const gchar *ims_ports'):observer.index('static guint64 ims_generation;')]
            setup = observer[observer.index('static void\nims_set_handlers '):observer.index('void\npecm30_ims_setup ')]
            (BUILD / 'detach-actual.inc').write_text(regex + setup)
            fixtures.append(('detach', 'test-at-serial-port', []))
    for role, original, extra in fixtures:
        command, = [item['command'] for item in commands if item['file'].endswith('/' + original + '.c')]
        flags = shlex.split(command)
        target = 'src/tests/report-' + role
        source_path = ROOT / 'scripts/tests' / ('pecm30-ims-report-' + role + '.c')
        subprocess.run(flags[:flags.index('-MD')] + extra + ['-std=gnu11', '-Wno-unused-parameter', source_path, '-o', target,
                       '-Wl,-rpath,$ORIGIN/../../libmm-glib', '-Wl,--start-group', 'src/libport.a', 'src/libkerneldevice.a',
                       'src/libhelpers.a', 'libmm-glib/libmm-glib.so.0.11.0', '-lglib-2.0', '-lgio-2.0', '-lgobject-2.0',
                       '-Wl,--end-group'], cwd=BUILD, check=True)
        subprocess.run([BUILD / target], cwd=BUILD, check=True, timeout=5, env={'G_DEBUG': 'fatal-warnings'})


if __name__ == '__main__':
    main()
