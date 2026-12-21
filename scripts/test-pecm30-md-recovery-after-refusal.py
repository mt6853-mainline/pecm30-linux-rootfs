#!/usr/bin/env python3
"""Exercise the exact observed no-write refusal and its independent, once-only continuation."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CONTINUATION = load('refusal_continuation', ROOT / 'scripts/pecm30-md-recovery-after-refusal.py')
FIXTURE = load('refusal_fixture', ROOT / 'scripts/test-pecm30-md-recovery-once.py')
CORE = CONTINUATION.core_module(ROOT / 'scripts/pecm30-md-recovery-once.py')


class RefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive_path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-refusal-v1.tar.gz'
        if hashlib.sha256(archive_path.read_bytes()).hexdigest() != 'bcc4482393c8c80064f934537a908709b20705f150c08f0f99498416b60696f0':
            raise ValueError('original failure archive changed')
        with tarfile.open(archive_path) as archive:
            prefix = 'pecm30-md-recovery-20261210/'
            observed = archive.extractfile(prefix + 'observed-refusal-v1.json').read()
            failed = archive.extractfile(prefix + 'generation-1-to-2-' + CORE.BOOT_ID + '/result.json').read()
            if hashlib.sha256(observed).hexdigest() != CONTINUATION.OBSERVATION_HASH or hashlib.sha256(failed).hexdigest() != CONTINUATION.FAILED_HASH:
                raise ValueError('observed refusal inputs changed')
            cls.observed, cls.failed = json.loads(observed), json.loads(failed)

    def test_default_and_wrong_boot_never_load_the_control_core(self):
        with patch('sys.argv', ['continue']), patch.object(CONTINUATION, 'core_module') as core, patch('builtins.print'):
            CONTINUATION.main()
            core.assert_not_called()
        with patch('sys.argv', ['continue', '--execute']), patch.object(CONTINUATION, 'core_module') as core:
            with self.assertRaises(SystemExit):
                CONTINUATION.main()
            core.assert_not_called()

    def test_actual_original_ff01_alias_refusal_is_a_no_write_gate_not_a_timeout(self):
        observed = self.observed
        self.assertEqual(observed['registers']['0x10730000'], 0xff01)
        self.assertEqual(observed['registers']['0x10730004'], 0xff01)
        self.assertEqual(observed['owner']['refcnt'], '1')
        CONTINUATION.validate_refusal(CORE, self.failed, observed, [observed['stop_refusal']],
                                     observed['owner'], observed['records'], observed['registers'])
        self.assertNotIn('release-generation-1', self.failed['completed'])
        self.assertNotIn('start-generation-2', self.failed['completed'])

    def test_changed_gate_log_lease_record_or_reset_epoch_cannot_be_continued(self):
        for case in ('completed-reset', 'completed-release', 'timeout', 'wrong-generation', 'record-changed',
                     'core0-changed', 'core1-changed', 'MD-on', 'source-active'):
            observed, failed = copy.deepcopy(self.observed), copy.deepcopy(self.failed)
            status, records, registers = copy.deepcopy(observed['owner']), dict(observed['records']), dict(observed['registers'])
            lines = [observed['stop_refusal']]
            if case.startswith('completed-'):
                failed['completed'].append('assert-SCP-reset' if case == 'completed-reset' else 'release-generation-1')
            elif case == 'timeout':
                lines[0] = lines[0].replace('ret=-16', 'ret=-110')
            elif case == 'wrong-generation':
                status['generation'] = '2'
            elif case == 'record-changed':
                records[next(iter(records))] = 'changed'
            elif case == 'core0-changed':
                registers['0x10730000'] ^= 1
            elif case == 'core1-changed':
                registers['0x10740000'] ^= 1
            elif case == 'MD-on':
                registers['0x1000616c'] |= 1
            else:
                registers['0x10006430'] |= 1
            with self.subTest(case=case), self.assertRaises(ValueError):
                CONTINUATION.validate_refusal(CORE, failed, observed, lines, status, records, registers)

    def hardware(self):
        hardware = FIXTURE.FakeHardware()
        hardware.phase = 'detached1'
        hardware.md_cold = hardware.stopped = hardware.masked = True
        for name in ('pecm30_md_loader', 'pecm30_scp_logger', 'pecm30_scp_sensor_event', 'n_gsm'):
            hardware.modules[name] = False
        return hardware

    def test_actual_common_tail_never_repeats_old_shutdown_and_keeps_both_attempts(self):
        hardware = self.hardware()
        before = {'owner': hardware.owner(), 'records': hardware.records()}
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                patch.object(CONTINUATION, 'preflight', return_value=before):
            result = CONTINUATION.run(CORE, hardware, True, Path(directory))
            self.assertFalse(result['original_shutdown_replayed'])
            self.assertEqual(result['state'], 'controlled-generation-1-release-and-generation-2-registration-verified')
            self.assertEqual((hardware.release_writes, hardware.runtime_starts), (1, 1))
            self.assertFalse(any('power_off_only=1' in command or command[:2] == ['systemctl', 'stop'] for command in hardware.commands))
            count = len(hardware.commands)
            with self.assertRaises(FileExistsError):
                CONTINUATION.run(CORE, hardware, True, Path(directory))
            self.assertEqual(count, len(hardware.commands))

    def test_failed_corrected_stop_or_release_is_not_retried_or_bypassed(self):
        for condition in ('partial_reset', 'fail_release', 'fail_runtime'):
            hardware = self.hardware()
            setattr(hardware, condition, True)
            before = {'owner': hardware.owner(), 'records': hardware.records()}
            with self.subTest(condition=condition), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(CONTINUATION, 'preflight', return_value=before):
                with self.assertRaises((OSError, ValueError)):
                    CONTINUATION.run(CORE, hardware, True, Path(directory))
                self.assertLessEqual(hardware.release_writes, 1)
                self.assertTrue(hardware.masked)
                self.assertNotIn('retire-after-new-HS2', hardware.trace)


if __name__ == '__main__':
    unittest.main()
