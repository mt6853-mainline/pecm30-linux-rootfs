#!/usr/bin/env python3
"""Exercise every recovery transition and failure without a device or modem ports."""

from contextlib import contextmanager
import copy
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('generation_recovery', ROOT / 'scripts/pecm30-md-recovery-once.py')
RECOVERY = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(RECOVERY)
MODULE = ROOT / 'out/pecm30-md-recovery-20261210/module'


def owner(phase):
    idle = phase == 'idle1'
    detached = phase == 'detached1'
    status = {'available': 'Y', 'generation': '2' if phase == 'online2' else '1',
              'released_generation': '1' if phase in ('idle1', 'online2') else '0',
              'stage': '0' if idle else '6', 'clock_enables': '0' if idle else '4095',
              'rail_enables': '0' if idle else '3', 'source_touched': '0' if idle else '7',
              'client_ready': 'N' if idle or detached else 'Y', 'pinned': 'N' if idle else 'Y',
              'source_awake': 'Y' if detached else 'N', 'source_pending': 'N', 'release_attempted': 'N',
              'refcnt': '0' if idle else '1' if detached else '2'}
    status.update({name: '0' for name in ('last_error', 'fault_events', 'source_users', 'source_error',
                                         'source_requests_on', 'source_requests_off')})
    return status


class FakeHardware(RECOVERY.Hardware):
    def __init__(self):
        self.radio, self.startup = MagicMock(), MagicMock()
        self.radio.identity.return_value = RECOVERY.BOOT_ID
        self.phase = 'online1'
        self.modules = {name: name not in ('pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_scp_probe')
                        for name in RECOVERY.MODULES}
        self.trace, self.commands = [], []
        self.failed_action = None
        self.partial_reset = self.fail_release = self.fail_runtime = False
        self.locked = self.stopped = self.masked = self.md_cold = self.scp_reset = self.temporary_md = False
        self.source_vote = False
        self.release_writes = self.runtime_starts = 0

    def preflight(self):
        RECOVERY.validate_owner(self.owner(), 'online1')
        return {'owner': self.owner(), 'records': self.records()}

    @contextmanager
    def lock(self):
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def owner(self):
        status = owner(self.phase)
        if self.temporary_md:
            status['refcnt'] = '2'
        return status

    def records(self):
        return {'original-once-per-boot.json': 'untouched'}

    def exists(self, path):
        path = Path(path)
        if path.parent == Path('/sys/module'):
            return self.modules[path.name]
        if path == RECOVERY.RUNTIME / 'ready.json':
            return not self.stopped
        raise AssertionError(path)

    def read(self, path):
        path = str(path)
        if path == '/sys/module/pecm30_md_loader/refcnt':
            return '0'
        if path.startswith('/sys/module/pecm30_scp_stop/parameters/'):
            return 'Y'
        if path in ('/sys/kernel/debug/clk/clk_summary', '/sys/kernel/debug/regulator/regulator_summary'):
            return 'private reference snapshot'
        if path == '/proc/vmallocinfo':
            return 'mapping [scp_pwr2]' if self.modules['scp_pwr2'] else ''
        raise AssertionError(path)

    def registers(self):
        return {'0x1000616c': 0 if self.md_cold else 1, '0x10006300': 0 if self.md_cold else 5,
                '0x10006398': 3 if self.md_cold else 0, '0x10001228': 0x80 if self.md_cold else 0,
                '0x10001b90': 0x101004 if self.md_cold else 0, '0x10006430': int(self.source_vote),
                '0x10730000': 0 if self.scp_reset else 1, '0x10730004': 0,
                '0x10740000': int(self.partial_reset), '0x10740004': 0}

    def command(self, arguments, timeout=30):
        self.commands.append(arguments)
        if arguments == ['dmesg']:
            return 'captured without any reset retry'
        assert self.locked
        name = arguments[0] + ':' + arguments[1]
        self.trace.append(name)
        if self.failed_action == name:
            raise OSError('injected command failure ' + name)
        if arguments[:2] == ['systemctl', 'mask']:
            self.masked = True
        elif arguments[:2] == ['systemctl', 'stop']:
            self.stopped = True
        elif arguments[:2] == ['systemctl', 'show']:
            return '0'
        elif arguments[:2] == ['systemctl', 'unmask']:
            self.masked = False
        elif arguments[:2] == ['systemctl', 'start']:
            assert self.phase == 'online2' and not self.masked
        elif arguments[0] == 'rmmod':
            name = arguments[1]
            assert self.stopped and self.modules[name]
            if name == 'pecm30_md_loader':
                if self.temporary_md:
                    self.temporary_md = False
                else:
                    self.phase = 'detached1'
            if name == 'scp_pwr2':
                assert self.scp_reset
            self.modules[name] = False
        elif arguments[0] == 'insmod':
            name = Path(arguments[1]).stem.replace('-', '_')
            assert not self.modules[name]
            if name == 'pecm30_md_loader':
                assert arguments[2:] == ['inspect=1', 'power_off_only=1']
                self.temporary_md = self.md_cold = True
            elif name == 'pecm30_scp_stop':
                assert self.md_cold and not self.modules['pecm30_scp_logger'] and not self.modules['pecm30_scp_sensor_event']
                self.scp_reset = True
            elif name == 'n_gsm':
                assert self.phase == 'online2'
            else:
                raise AssertionError(arguments)
            self.modules[name] = True
        else:
            raise AssertionError(arguments)
        return ''

    def write(self, path, value):
        assert self.locked and str(path).endswith('/release_generation') and value == 1
        assert self.phase == 'detached1' and self.md_cold and self.scp_reset
        assert not any(self.modules[name] for name in self.modules if name != 'pecm30_md_resource_owner')
        self.release_writes += 1
        self.trace.append('release')
        if self.fail_release:
            raise OSError('injected partial release failure')
        self.phase = 'idle1'

    def runtime(self, evidence):
        assert self.locked and self.phase == 'idle1' and self.scp_reset
        self.runtime_starts += 1
        self.trace.append('runtime')
        if self.fail_runtime:
            raise OSError('injected startup failure; no implicit rollback')
        self.phase = 'online2'
        self.md_cold = self.scp_reset = False
        for name in ('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_logger', 'pecm30_scp_sensor_event'):
            self.modules[name] = True

    def retire_mux_marker(self, evidence):
        assert self.phase == 'online2' and self.masked
        self.trace.append('retire-after-new-HS2')

    def wait_registered(self):
        return {'generic': {'state': 'registered', 'bearers': [], 'access-technologies': ['5gnr']},
                '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}}


class RecoveryTests(unittest.TestCase):
    def test_default_and_wrong_boot_do_not_construct_hardware(self):
        with patch('sys.argv', ['recovery']), patch.object(RECOVERY, 'Hardware') as hardware, patch('builtins.print'):
            RECOVERY.main()
            hardware.assert_not_called()
        with patch('sys.argv', ['recovery', '--execute']), patch.object(RECOVERY, 'Hardware') as hardware:
            with self.assertRaises(SystemExit):
                RECOVERY.main()
            hardware.assert_not_called()

    def test_all_real_owner_phase_fields_are_required(self):
        for phase in ('online1', 'detached1', 'idle1', 'online2'):
            original = owner(phase)
            RECOVERY.validate_owner(original, phase)
            for name, value in original.items():
                changed = dict(original)
                changed[name] = '1' if value != '1' else '0'
                with self.subTest(phase=phase, field=name), self.assertRaises(ValueError):
                    RECOVERY.validate_owner(changed, phase)

    def test_full_cold_source_idle_and_dual_reset_witnesses_are_required(self):
        hardware = FakeHardware()
        hardware.md_cold = hardware.scp_reset = True
        original = hardware.registers()
        RECOVERY.verify_cold(original)
        RECOVERY.verify_scp_reset(original)
        for name in original:
            changed = dict(original)
            if name.startswith('0x107'):
                changed[name] |= 1
                verifier = RECOVERY.verify_scp_reset
            else:
                changed[name] ^= 1 if name in ('0x1000616c', '0x10006300', '0x10006398', '0x10006430') else 0x80 if name == '0x10001228' else 4
                verifier = RECOVERY.verify_cold
            with self.subTest(register=name), self.assertRaises(ValueError):
                verifier(changed)

    def test_preflight_and_wrong_generation_never_write_or_stop_services(self):
        hardware = FakeHardware()
        result = RECOVERY.run(hardware=hardware)
        self.assertEqual(result['state'], 'generation-1-to-2-preflight-passed')
        self.assertFalse(hardware.commands)
        hardware.phase = 'online2'
        with self.assertRaises(ValueError):
            RECOVERY.run(execute=True, hardware=hardware)
        self.assertFalse(hardware.commands)

    def test_actual_controller_orders_one_release_and_new_epoch_without_brom_or_boot_replay(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            hardware = FakeHardware()
            result = RECOVERY.run(True, hardware, Path(directory))
            self.assertEqual(result['state'], 'controlled-generation-1-release-and-generation-2-registration-verified')
            self.assertEqual(hardware.phase, 'online2')
            self.assertEqual((hardware.release_writes, hardware.runtime_starts), (1, 1))
            trace = hardware.trace
            self.assertLess(trace.index('rmmod:pecm30_scp_logger'), trace.index('rmmod:scp_pwr2'))
            self.assertLess(trace.index('rmmod:pecm30_scp_sensor_event'), trace.index('rmmod:scp_pwr2'))
            self.assertLess(trace.index('insmod:' + str(RECOVERY.SOURCE / 'pecm30-scp-stop.ko')), trace.index('rmmod:scp_pwr2'))
            self.assertLess(trace.index('rmmod:scp_pwr2'), trace.index('release'))
            self.assertLess(trace.index('release'), trace.index('runtime'))
            self.assertLess(trace.index('runtime'), trace.index('retire-after-new-HS2'))
            self.assertEqual(sum('power_off_only=1' in command for command in hardware.commands), 1)
            self.assertFalse(any(command[0] in ('fastboot', 'reboot', 'shutdown') or any('brom' in word for word in command)
                                 for command in hardware.commands))
            for name in ('SMS_sent', 'calls_placed', 'data_enabled', 'system_rebooted'):
                self.assertIs(result[name], False)

    def test_each_failed_command_stops_without_release_restart_or_cold_marker_replay(self):
        reference = FakeHardware()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            RECOVERY.run(True, reference, Path(directory))
        actions = list(dict.fromkeys(command[0] + ':' + command[1] for command in reference.commands if command[0] != 'dmesg'))
        for action in actions:
            with self.subTest(action=action), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                hardware = FakeHardware()
                hardware.failed_action = action
                with self.assertRaises(OSError):
                    RECOVERY.run(True, hardware, Path(directory))
                self.assertLessEqual(hardware.trace.count(action), 1)
                if hardware.runtime_starts == 0:
                    self.assertNotIn('retire-after-new-HS2', hardware.trace)
                result = json.loads((Path(directory) / ('generation-1-to-2-' + RECOVERY.BOOT_ID) / 'result.json').read_text())
                self.assertEqual(result['state'], 'failed-no-automatic-retry-resources-retained-as-observed')
                count = len(hardware.commands)
                hardware.failed_action = None
                with self.assertRaises((FileExistsError, ValueError)):
                    RECOVERY.run(True, hardware, Path(directory))
                self.assertEqual(len(hardware.commands), count)

    def test_partial_scp_reset_or_release_failure_never_starts_a_new_generation(self):
        for condition in ('partial_reset', 'fail_release', 'fail_runtime'):
            with self.subTest(condition=condition), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                hardware = FakeHardware()
                setattr(hardware, condition, True)
                with self.assertRaises((OSError, ValueError)):
                    RECOVERY.run(True, hardware, Path(directory))
                if condition == 'partial_reset':
                    self.assertEqual(hardware.release_writes, 0)
                self.assertLessEqual(hardware.release_writes, 1)
                self.assertNotIn('retire-after-new-HS2', hardware.trace)
                self.assertTrue(hardware.masked)

    def test_actual_marker_is_retired_only_after_hardware_epoch_change_and_is_preserved(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            runtime, evidence = directory / 'runtime', directory / 'evidence'
            runtime.mkdir()
            evidence.mkdir()
            marker = runtime / 'cold-recovery-required'
            marker.write_bytes(b'native mux detached; do not reuse raw AT\n')
            hardware = FakeHardware()
            with patch.object(RECOVERY, 'RUNTIME', runtime):
                with self.assertRaises(ValueError):
                    RECOVERY.Hardware.retire_mux_marker(hardware, evidence)
                self.assertTrue(marker.exists())
                hardware.phase, hardware.stopped, hardware.locked = 'online2', True, True
                RECOVERY.Hardware.retire_mux_marker(hardware, evidence)
                self.assertFalse(marker.exists())
                retired = runtime / ('retired-generation-1-' + RECOVERY.BOOT_ID)
                self.assertEqual(retired.read_bytes(), (evidence / 'original-cold-recovery-required').read_bytes())
                self.assertEqual(RECOVERY.digest(retired), RECOVERY.COLD_MARKER_HASH)

    def test_generation_start_keeps_real_boot_code_and_rejects_any_second_resource_acquisition(self):
        runtime = (MODULE / 'pecm30-md-generation2-start').read_text()
        subprocess.run(['sh', '-n', str(MODULE / 'pecm30-md-generation2-start')], check=True)
        for block in re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", runtime, re.S):
            compile(block, 'generation-runtime-heredoc', 'exec')
        self.assertNotIn('insmod "$scp_assets/pecm30-md-resource-owner.ko"', runtime)
        self.assertNotIn('power_off_only=1', runtime)
        self.assertIn('"$owner_parameters/released_generation")" = 1', runtime)
        self.assertIn('"$parameters/resource_generation")" = 2', runtime)
        self.assertIn('"$parameters/ccism_scp_supported")" = N', runtime)
        self.assertNotIn('insmod "$probe_module"', runtime)
        self.assertIn('ap_owns_imu=1 use_sensor_template=1', runtime)
        self.assertIn('service_irq=1', runtime)
        original = (ROOT / 'out/pecm30-md-owner-atf-20261210/module/pecm30-md-runtime-test').read_text()
        start = '\ninsmod "$module_path" inspect=1 release=1'
        end = '\nif [ "$(cat "$parameters/ccism_hs2_seen")" != Y ]; then'
        self.assertEqual(runtime[runtime.index(start):runtime.index(end)], original[original.index(start):original.index(end)])


if __name__ == '__main__':
    unittest.main()
