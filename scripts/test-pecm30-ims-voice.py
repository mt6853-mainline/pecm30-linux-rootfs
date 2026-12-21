#!/usr/bin/env python3
"""Replay synthesized voice indications and MM list callbacks, without any modem or audio device."""

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-voice-20261213'
MM = ROOT / 'reference/ModemManager-1.24.2'


def build(directory, candidate, arm=False):
    text = (MM / 'src/mm-modem-helpers.h').read_text()
    end = text.index('} MMCallInfo;') + len('} MMCallInfo;')
    info = text[text.rindex('typedef struct {', 0, end):end]
    plugin = (candidate / 'mm-plugin-pecm30.c').read_text()
    pattern, = re.findall(r'GRegex\) progress = g_regex_new \(("[^"\n]+"),', plugin)
    (directory / 'call-info.inc').write_text(info + '\n#define VOICE_PATTERN ' + pattern + '\n')
    matcher = (MM / 'src/mm-iface-modem-voice.c').read_text()
    start = matcher.index('static gboolean\nmatch_single_call_info (')
    report = matcher.index('static void\nreport_all_calls_foreach (')
    context = matcher.rindex('typedef struct {', 0, report)
    (directory / 'call-match.inc').write_text(matcher[start:matcher.index('\n}', start) + 2] + '\n' +
                                              matcher[context:matcher.index('\n}', report) + 2] + '\n')
    events = plugin[plugin.index('static void\nvoice_events_ready ('):plugin.index('static void\niface_voice_init (')]
    (directory / 'voice-events.inc').write_text(events.replace('#include "mm-ims-voice-pecm30.inc"', ''))
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-O1', '-I', directory,
             '-I', candidate, '-I', MM / 'include', ROOT / 'scripts/tests/pecm30-ims-voice-runtime.c']
    if arm:
        sysroot = ROOT / 'out/pecm30-rootfs/staging'
        compiler = ['aarch64-linux-gnu-gcc', '--sysroot=' + str(sysroot)]
        flags += ['-I', sysroot / 'usr/include', '-I', sysroot / 'usr/include/glib-2.0',
                  '-I', sysroot / 'usr/lib/glib-2.0/include', '-L', sysroot / 'usr/lib',
                  '-Wl,-rpath-link,' + str(sysroot / 'usr/lib'), '-lgio-2.0', '-lgobject-2.0', '-lglib-2.0']
    else:
        compiler = ['cc', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-no-pie']
        flags += shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
    binary = directory / 'voice'
    subprocess.run([*compiler, *flags, '-o', binary], check=True)
    return binary


class VoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory(dir=WORK)))
        cls.candidate = cls.directory / 'candidate'
        subprocess.run([sys.executable, '-IB', ROOT / 'scripts/build-pecm30-mm-speech.py', '--output', cls.candidate],
                       check=True, stdout=subprocess.DEVNULL)
        cls.binary = build(cls.directory, cls.candidate)

    def test_production_hooks(self):
        plugin = (self.candidate / 'mm-plugin-pecm30.c').read_text()
        for marker in ['iface->load_call_list = pecm30_voice_poll;', 'iface->load_call_list_finish = pecm30_voice_poll_finish;',
                       'gboolean call_reload_retry;', '#include "mm-ims-voice-pecm30.inc"']:
            self.assertEqual(plugin.count(marker), 1)
        self.assertNotIn('static gboolean reload_calls (', plugin)
        adapter = (self.candidate / 'mm-ims-voice-pecm30.inc').read_text()
        self.assertEqual(adapter.count('if (!pecm30_voice_observe (self, port, match))'), 1)
        self.assertEqual(plugin.count('pecm30_voice_disarm (self);'), 2)
        self.assertEqual(adapter.count('pecm30_voice_reset (&self->ims_calls, 0);'), 1)
        self.assertIn('self->voice_disposed = TRUE;', plugin)
        for name in ('mm-ims-voice-pecm30.inc', 'pecm30-ims-voice.h'):
            content = (self.candidate / name).read_text()
            self.assertEqual(content, (ROOT / 'scripts' / name).read_text())
            for forbidden in ('mm_base_modem_at_command', 'mm_iface_modem_voice_report_call', 'AT+EAIC=', 'g_print'):
                self.assertNotIn(forbidden, content)

    def run_case(self, name):
        subprocess.run([self.binary, '-p', '/ims-voice/' + name], check=True, timeout=10,
                       env=dict(os.environ, G_DEBUG='fatal-warnings', ASAN_OPTIONS='detect_leaks=1'))

    def test_outgoing(self):
        self.run_case('outgoing')

    def test_fallback_identity(self):
        for scenario in ('mismatch', 'anonymous', 'ambiguous', 'occupied', 'recovery', 'priority'):
            with self.subTest(scenario=scenario):
                self.run_case('fallback/' + scenario)

    def test_fast_outgoing(self):
        for scenario in ('ring', 'active', 'held', 'late', 'release', 'owner', 'parent', 'expired', 'other', 'retry'):
            with self.subTest(scenario=scenario):
                self.run_case('fast/' + scenario)

    def test_incoming(self):
        self.run_case('incoming')

    def test_clcc_error(self):
        self.run_case('clcc-error')

    def test_expiry(self):
        self.run_case('expiry')

    def test_replay(self):
        self.run_case('replay')

    def test_takeover(self):
        self.run_case('takeover')

    def test_waiting(self):
        self.run_case('waiting')

    def test_waiting_transitions(self):
        self.run_case('waiting-transitions')

    def test_waiting_takeover(self):
        self.run_case('waiting-takeover')

    def test_reload_incoming(self):
        self.run_case('reload-incoming')

    def test_reload_release(self):
        self.run_case('reload-release')

    def test_reload_bound(self):
        self.run_case('reload-bound')

    def test_reload_superseded(self):
        self.run_case('reload-superseded')

    def test_reload_scope(self):
        self.run_case('reload-scope')

    def test_seed_race(self):
        self.run_case('seed-race')

    def test_release(self):
        self.run_case('release')

    def test_conflicts(self):
        self.run_case('conflicts')

    def test_invalid(self):
        self.run_case('invalid')

    def test_ownership(self):
        self.run_case('ownership')

    def test_races(self):
        self.run_case('races')

    def test_binding(self):
        self.run_case('binding')

    def test_arm_early(self):
        self.run_case('arm-early')

    def test_arm_seed(self):
        self.run_case('arm-seed')

    def test_arm_cancel(self):
        self.run_case('arm-cancel')

    def test_arm_repeat(self):
        self.run_case('arm-repeat')

    def test_arm_missing(self):
        self.run_case('arm-missing')

    def test_arm_scope(self):
        self.run_case('arm-scope')

    def test_arm_dispose(self):
        self.run_case('arm-dispose')

    def test_arm_rebind(self):
        self.run_case('arm-rebind')

    def test_early_outgoing(self):
        for name in ('ring', 'active', 'late', 'replace', 'collision', 'claimed', 'number', 'release',
                     'duplicate', 'epoch', 'cancel', 'fail'):
            with self.subTest(scenario=name):
                self.run_case('early-' + name)


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['--arm']:
        directory = WORK / 'native'
        directory.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as scratch:
            candidate = Path(scratch) / 'candidate'
            subprocess.run([sys.executable, '-IB', ROOT / 'scripts/build-pecm30-mm-speech.py', '--output', candidate],
                           check=True, stdout=subprocess.DEVNULL)
            print(build(directory, candidate, True))
    else:
        unittest.main()
