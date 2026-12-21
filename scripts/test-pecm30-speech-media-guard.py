#!/usr/bin/env python3
"""Test real route-file locks and the existing jack helper in private namespaces, never with real audio or buses."""

import os
import importlib.util
import json
import re
from pathlib import Path
import shlex
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack'
STUB = r'''#!/bin/bash
set -eu
invoked=${0##*/}
case "$invoked" in
busctl)
    [ ! -f "$TEST_STATE/bus_error" ] || exit 1
    case "$*" in
    *GetNameOwner*)
        [ "${!#}" = org.freedesktop.ReserveDevice1.Audio5 ] || exit 3
        count=$(cat "$TEST_STATE/owner_count" 2>/dev/null || echo 0)
        count=$((count + 1))
        printf '%s\n' "$count" >"$TEST_STATE/owner_count"
        owner=$(cat "$TEST_STATE/owner")
        if [ -f "$TEST_STATE/flip_owner" ] && [ "$count" -gt 1 ]; then owner=:1.6; fi
        printf 's "%s"\n' "$owner"
        ;;
    *GetConnectionUnixProcessID*)
        [ "${!#}" = "$(cat "$TEST_STATE/owner")" ] || exit 3
        printf 'u %s\n' "$(cat "$TEST_STATE/owner_pid")"
        count=$(cat "$TEST_STATE/pid_queries" 2>/dev/null || echo 0)
        printf '%s\n' "$((count + 1))" >"$TEST_STATE/pid_queries"
        ;;
    *) exit 2 ;;
    esac
    ;;
systemctl)
    [ "$*" = '--user show wireplumber.service -p MainPID --value' ] || exit 3
    [ ! -f "$TEST_STATE/service_error" ] || exit 1
    cat "$TEST_STATE/service_pid"
    ;;
amixer)
    case "$*" in
    *cset*)
        printf '%s\n' "$*" >>"$TEST_STATE/writes"
        if [ -f "$TEST_STATE/hold_amixer" ]; then
            printf '%s\n' "$$" >"$TEST_STATE/amixer_pid"
            touch "$TEST_STATE/write_started"
            while [ ! -f "$TEST_STATE/release_amixer" ]; do sleep 0.02; done
        fi
        [ ! -f "$TEST_STATE/mixer_error" ] || exit 1
        ;;
    *cget*) printf '  : values=off\n' ;;
    *) exit 2 ;;
    esac
    ;;
pactl)
    case "$*" in
    subscribe)
        printf '%s\n' "$$" >"$TEST_STATE/subscriber_pid"
        while :; do sleep 1; done
        ;;
    'list cards') printf 'Active Profile: HiFi\n' ;;
    'get-default-sink') printf 'alsa_output.platform-sound.HiFi__Speaker__sink\n' ;;
    'list short sinks') printf '1\talsa_output.platform-sound.HiFi__Speaker__sink\tdriver\tfloat32\tSUSPENDED\n' ;;
    'list short sources')
        if [ -f "$TEST_STATE/source_ready" ]; then
            printf '2\talsa_input.platform-sound.HiFi__Headset__source\tdriver\tfloat32\tSUSPENDED\n'
        fi
        ;;
    set-default-*) printf '%s\n' "$*" >>"$TEST_STATE/defaults" ;;
    *) exit 2 ;;
    esac
    ;;
pw-cli) printf 'node.name = "alsa_input.hw_0_10"\n' ;;
pw-loopback)
    printf '%s\n' "$$" >"$TEST_STATE/loopback_pid"
    touch "$TEST_STATE/source_ready"
    while :; do sleep 1; done
    ;;
*) exit 2 ;;
esac
'''


class SpeechMediaGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='speech-media-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.binary = cls.directory / 'guard-runtime'
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        subprocess.run([
            'cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
            '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-media-guard-runtime.c'),
            '-o', str(cls.binary), *flags,
        ], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def setUp(self):
        self.fixture = Path(tempfile.mkdtemp(prefix='case-', dir=self.directory))
        self.route = self.fixture / 'route'
        self.route.mkdir(mode=0o750)
        self.route.chmod(0o750)
        self.lock = self.route / 'route.lock'
        self.lock.touch(mode=0o640)
        self.lock.chmod(0o640)
        self.group = self.fixture / 'group'
        self.group.write_text('root:x:0:\naudio:x:0:\n')
        self.state = self.fixture / 'state'
        self.state.mkdir()
        for field, value in (('owner', ':1.5'), ('owner_pid', '525'), ('service_pid', '525')):
            (self.state / field).write_text(value + '\n')
        self.sound = self.fixture / 'sound'
        (self.sound / 'card5').mkdir(parents=True)
        (self.sound / 'card5/id').write_text('mt6853mt6359\n')
        self.bin = self.fixture / 'bin'
        self.bin.mkdir()
        for name in ('busctl', 'systemctl', 'amixer', 'pactl', 'pw-cli', 'pw-loopback'):
            script = self.bin / name
            script.write_text(STUB)
            script.chmod(0o700)
        self.fragment = self.fixture / 'jack-functions.bash'
        helper_source = HELPER.read_text()
        subscription = re.search(r'^start_subscription\(\) \{\n.*?^\}', helper_source, re.M | re.S).group()
        self.fragment.write_text(helper_source.split('\nfifo=$runtime_dir/')[0] + '\n' + subscription + '\n')
        self.processes = []

    def tearDown(self):
        (self.state / 'release_amixer').touch()
        for field in ('loopback_pid', 'subscriber_pid', 'amixer_pid', 'helper_pid'):
            path = self.state / field
            if not path.exists():
                continue
            pid = int(path.read_text())
            try:
                command = Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ')
                if str(self.fixture).encode() in command:
                    os.kill(pid, signal.SIGTERM)
            except (FileNotFoundError, ProcessLookupError):
                pass
        for process in self.processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=3)

    def command(self, *arguments):
        return [
            'bwrap', '--die-with-parent', '--unshare-user', '--uid', '0', '--gid', '0',
            '--ro-bind', '/', '/', '--bind', str(self.directory), str(self.directory),
            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/run', '--tmpfs', '/tmp',
            '--dir', '/run/pecm30-audio', '--bind', str(self.route), '/run/pecm30-audio',
            '--ro-bind', str(self.group), '/etc/group', '--ro-bind', str(self.sound), '/sys/class/sound',
            '--unshare-net', '--setenv', 'TEST_STATE', str(self.state),
            '--setenv', 'XDG_RUNTIME_DIR', str(self.state), '--setenv', 'PATH', str(self.bin) + ':' + os.environ['PATH'],
            '--', *map(str, arguments),
        ]

    def bash(self, body, check=True):
        command = self.command('bash', '-c', f'source {shlex.quote(str(self.fragment))}\nset -e\n{body}')
        result = subprocess.run(command, text=True, capture_output=True, timeout=10)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def native(self, *arguments, check=True):
        result = subprocess.run(self.command(self.binary, *arguments), text=True, capture_output=True, timeout=10)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def start(self, *arguments):
        process = subprocess.Popen(self.command(*arguments), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.processes.append(process)
        return process

    def wait_file(self, name):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if (self.state / name).exists():
                return
            time.sleep(0.02)
        self.fail(f'Expected local fixture event {name}')

    def test_actual_c_guard_real_metadata_and_locks(self):
        result = self.native()
        self.assertIn('1..6', result.stdout)
        self.assertIn('ok 6 /speech-media-guard/thread-dispose', result.stdout)

    def test_candidate_contains_paired_rootfs_files_but_stays_uninstalled(self):
        specification = importlib.util.spec_from_file_location('media_guard_build_test', ROOT / 'scripts/build-pecm30-speech-media-guard.py')
        builder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(builder)
        output = self.fixture / 'candidate'
        manifest = builder.build(output)
        self.assertTrue(manifest['cooperating_route_mutex_implemented'])
        self.assertTrue(manifest['jack_helper_cooperation_implemented'])
        self.assertTrue(manifest['media_pcm_availability_implemented'])
        for field in ('automatic_guard_acquisition', 'automatic_reservation_acquisition', 'automatic_pcm_open',
                      'media_ownership_barrier_implemented', 'raw_alsa_clients_excluded', 'rootfs_files_deployed',
                      'native_mm_backend_registered', 'hardware_validated', 'deployed'):
            self.assertFalse(manifest[field], field)
        for name, checksum in manifest['source'].items():
            self.assertEqual(builder.digest(output / name), checksum)
        self.assertEqual(manifest, json.loads((output / 'media-guard-manifest.json').read_text()))
        self.assertEqual((output / 'pecm30-audio-jack').read_bytes(), HELPER.read_bytes())
        self.assertEqual(manifest['rootfs_files']['pecm30-audio-jack']['mode'], '0755')

    def test_correct_card_and_owner_allow_existing_route(self):
        result = self.bash('''
test "$(target_reservation_name)" = org.freedesktop.ReserveDevice1.Audio5
hp=off
refresh_route
test "$applied_route" = speaker:1
ctl 'Speaker Switch' 0
''')
        self.assertEqual(result.returncode, 0)
        writes = (self.state / 'writes').read_text()
        self.assertIn('-c mt6853mt6359 cset', writes)
        self.assertNotIn('-c 0', writes)

    def test_foreign_owner_missing_bus_or_owner_race_never_write(self):
        scenarios = ('foreign', 'bus_error', 'service_error', 'zero_pid', 'flip_owner')
        for scenario in scenarios:
            with self.subTest(scenario=scenario):
                for marker in ('bus_error', 'service_error', 'flip_owner', 'owner_count'):
                    (self.state / marker).unlink(missing_ok=True)
                (self.state / 'owner_pid').write_text('525\n')
                (self.state / 'service_pid').write_text('525\n')
                if scenario == 'foreign':
                    (self.state / 'owner_pid').write_text('999\n')
                elif scenario == 'zero_pid':
                    (self.state / 'service_pid').write_text('0\n')
                else:
                    (self.state / scenario).touch()
                self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi; test \"$media_write_failed\" = 1")
                self.assertFalse((self.state / 'writes').exists())

    def test_missing_or_ambiguous_target_card_never_write(self):
        (self.sound / 'card5/id').write_text('another-card\n')
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        (self.sound / 'card5/id').write_text('mt6853mt6359\n')
        (self.sound / 'card6').mkdir()
        (self.sound / 'card6/id').write_text('mt6853mt6359\n')
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        self.assertFalse((self.state / 'writes').exists())

    def test_exclusive_native_guard_blocks_bash_until_release(self):
        process = self.start(self.binary, '--hold')
        self.assertEqual(process.stdout.readline().strip(), 'held')
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        self.assertFalse((self.state / 'writes').exists())
        stdout, stderr = process.communicate('1', timeout=3)
        self.assertEqual(process.returncode, 0, stderr)
        self.bash("ctl 'Speaker Switch' 0")
        self.assertTrue((self.state / 'writes').exists())

    def test_inflight_mixer_retains_lock_after_parent_death(self):
        (self.state / 'hold_amixer').touch()
        body = f'source {shlex.quote(str(self.fragment))}; echo $$ >"$TEST_STATE/helper_pid"; ctl "Speaker Switch" 0'
        process = self.start('bash', '-c', body)
        self.wait_file('write_started')
        self.assertEqual(self.native('--try', check=False).returncode, 75)
        helper_pid = int((self.state / 'helper_pid').read_text())
        os.kill(helper_pid, signal.SIGKILL)
        process.wait(timeout=3)
        mixer_pid = int((self.state / 'amixer_pid').read_text())
        os.kill(mixer_pid, 0)
        self.assertEqual(self.native('--try', check=False).returncode, 75)
        (self.state / 'release_amixer').touch()
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if self.native('--try', check=False).returncode == 0:
                break
            time.sleep(0.02)
        else:
            self.fail('The real file lock did not drain after the fixture mixer exited')

    def test_unsafe_mutex_files_fail_closed(self):
        self.lock.chmod(0o660)
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        self.lock.chmod(0o640)
        self.route.chmod(0o770)
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        self.route.chmod(0o750)
        self.lock.unlink()
        self.lock.symlink_to(self.group)
        self.bash("if ctl 'Speaker Switch' 1; then exit 2; fi")
        self.assertFalse((self.state / 'writes').exists())

    def test_failed_route_not_cached_and_foreign_pause_does_not_mute(self):
        (self.state / 'mixer_error').touch()
        self.bash('hp=off; if refresh_route; then exit 2; fi; test -z "$applied_route"')
        (self.state / 'mixer_error').unlink()
        (self.state / 'writes').unlink()
        (self.state / 'owner_pid').write_text('999\n')
        self.bash('hp=off; if refresh_route; then exit 2; fi; test "$media_paused" = 1; test -z "$applied_route"')
        self.assertFalse((self.state / 'writes').exists())

    def test_long_lived_children_do_not_inherit_route_fd(self):
        self.bash('''
sub_pid=
fifo=$TEST_STATE/events.fifo
mkfifo "$fifo"
exec 3<>"$fifo"
start_headset_loop
start_subscription
sleep 0.1
test ! -e /proc/$headset_loop_pid/fd/9
test ! -e /proc/$sub_pid/fd/9
"''' + str(self.binary) + '''" --try
stop_process "$sub_pid"
stop_headset_loop
exec 3>&-
''')

    def test_full_helper_pauses_and_resumes_without_a_jack_change(self):
        (self.state / 'owner_pid').write_text('999\n')
        process = self.start('bash', HELPER)

        def wait_queries(expected):
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                self.assertIsNone(process.poll())
                try:
                    if int((self.state / 'pid_queries').read_text()) >= expected:
                        return
                except (FileNotFoundError, ValueError):
                    pass
                time.sleep(0.02)
            self.fail('The actual helper did not process the expected local ownership query')

        def event():
            fifo = next(self.state.glob('pecm30-audio-jack.*.fifo'))
            descriptor = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(descriptor, b"Event 'change' on card #1\n")
            finally:
                os.close(descriptor)

        self.wait_file('subscriber_pid')
        wait_queries(3)
        self.assertFalse((self.state / 'writes').exists())
        event()
        wait_queries(4)
        self.assertFalse((self.state / 'writes').exists())
        (self.state / 'owner_pid').write_text('525\n')
        event()
        self.wait_file('writes')
        self.assertIn('-c mt6853mt6359 cset', (self.state / 'writes').read_text())


if __name__ == '__main__':
    unittest.main()
