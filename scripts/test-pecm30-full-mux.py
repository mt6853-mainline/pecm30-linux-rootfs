#!/usr/bin/env python3
"""Check passive full-MUX lifetime, ownership restoration and actual CRC-checked decoding."""

import importlib.util
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


TRACE = load('full_mux_trace_test', 'pecm30-md-passive-mux-trace.py')
ANALYSIS = load('full_mux_analysis_test', 'analyze-pecm30-full-mux.py')


def dump(payload, function='gsmld_receive_buf', timestamp=1.0):
    rows = []
    for offset in range(0, len(payload), 16):
        octets = ' '.join(f'{value:02x}' for value in payload[offset:offset + 16])
        rows.append(f'[{timestamp:12.6f}] {function}: {offset:08x}: {octets:47s}  ................')
    return '\n'.join(rows)


class CaptureTests(unittest.TestCase):
    def test_default_and_wrong_boot_never_access_hardware(self):
        with patch('sys.argv', ['trace']), patch.object(TRACE, 'run') as run, patch('builtins.print') as output:
            TRACE.main()
            self.assertFalse(json.loads(output.call_args.args[0])['hardware_access'])
            run.assert_not_called()
        with patch('sys.argv', ['trace', '--execute']), patch.object(TRACE, 'run') as run:
            with self.assertRaises(SystemExit):
                TRACE.main()
            run.assert_not_called()

    def test_data_only_debug_does_not_enable_carrier_or_open_AT_ports(self):
        source = (ROOT / 'scripts/pecm30-md-passive-mux-trace.py').read_text()
        self.assertIn("PARAMETER.write_text('4\\n')", source)
        self.assertIn('--on-active=240s', source)
        self.assertLess(source.index("command(['systemd-run'"), source.index("PARAMETER.write_text('4\\n')"))
        self.assertEqual(TRACE.DURATION, 180)
        for forbidden in ('/dev/gsmtty', '/dev/ttyCCCI', '/sys/power/state', 'mmcli', 'insmod', 'rmmod'):
            self.assertNotIn(forbidden, source)

    def test_full_frame_larger_than_old_64_byte_limit_is_decoded(self):
        backend = ANALYSIS.codec()
        payload = b'\r\n+EXAMPLE: ' + b'a' * 380 + b'\r\n'
        wire = backend.encode_frame(2, payload)
        result = ANALYSIS.decode(dump(wire), 0, 2, backend)
        self.assertEqual(result['largest_RX_chunk'], len(wire))
        self.assertEqual(bytes.fromhex(result['RX_URC_frames'][0]['payload_hex']), payload)
        self.assertFalse(result['previous_uncaptured_wake_payload_identified'])

    def test_frames_split_between_receive_callbacks_and_interleaved_TX(self):
        backend = ANALYSIS.codec()
        incoming = backend.encode_frame(2, b'\r\n+CREG: 1\r\n')
        outgoing = backend.encode_frame(3, b'AT+CEREG?\r')
        text = '\n'.join((dump(incoming[:9]), dump(outgoing, 'gsmld_output'), dump(incoming[9:])))
        result = ANALYSIS.decode(text, 0, 2, backend)
        self.assertEqual([(frame['direction'], frame['dlci']) for frame in result['frames']], [('TX', 3), ('RX', 2)])
        self.assertEqual(result['TX_AT_commands'], [{'dlci': 3, 'text': 'AT+CEREG?\r'}])

    def test_single_character_TX_frames_reassemble_without_concealing_partial_commands(self):
        backend = ANALYSIS.codec()
        text = '\n'.join(dump(backend.encode_frame(3, bytes([value])), 'gsmld_output') for value in b'AT+CESQ\rAT+')
        result = ANALYSIS.decode(text, 0, 2, backend)
        self.assertEqual(result['TX_AT_commands'], [{'dlci': 3, 'text': 'AT+CESQ\r'}])
        self.assertEqual(result['incomplete_TX_commands'], [{'dlci': 3, 'payload_hex': b'AT+'.hex()}])

    def test_missing_hex_rows_bad_FCS_and_incomplete_frames_are_rejected(self):
        backend = ANALYSIS.codec()
        incoming = backend.encode_frame(2, b'a' * 90)
        rows = dump(incoming).splitlines()
        with self.assertRaises(ValueError):
            ANALYSIS.decode('\n'.join(rows[:1] + rows[2:]), 0, 2, backend)
        with self.assertRaises(ValueError):
            ANALYSIS.decode(dump(incoming[:-3]), 0, 2, backend)
        corrupt = bytearray(incoming)
        corrupt[-2] ^= 1
        with self.assertRaises(ValueError):
            ANALYSIS.decode(dump(bytes(corrupt)), 0, 2, backend)

    def test_capture_time_bounds_exclude_old_debug_payload(self):
        backend = ANALYSIS.codec()
        incoming = backend.encode_frame(2, b'old')
        result = ANALYSIS.decode(dump(incoming, timestamp=1.0), 2, 3, backend)
        self.assertEqual(result['frames'], [])

    def test_restore_does_not_overwrite_an_unrelated_debug_owner(self):
        with patch.object(TRACE, 'identity'), patch.object(TRACE, 'protected'), patch.object(TRACE, 'ownership', return_value={}), \
                patch.object(Path, 'read_text', side_effect=['{}', '2']), patch.object(Path, 'write_text') as write:
            with self.assertRaisesRegex(ValueError, 'another owner'):
                TRACE.restore()
            write.assert_not_called()

    def test_restore_returns_only_its_data_debug_and_is_repeatable(self):
        with patch.object(TRACE, 'identity'), patch.object(TRACE, 'protected'), patch.object(TRACE, 'ownership', return_value={}), \
                patch.object(Path, 'read_text', side_effect=['{}', '4', '0', '{}', '0', '0']), \
                patch.object(Path, 'exists', return_value=True), patch.object(Path, 'write_text') as write:
            TRACE.restore()
            TRACE.restore()
            write.assert_called_once_with('0\n')

    def exercise_capture(self, failure=None):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out', prefix='full-mux-test-') as directory:
            directory = Path(directory)
            parameter = directory / 'debug'
            parameter.write_text('0\n')
            (directory / 'at_rx_dump').write_text('0\n')
            device = SimpleNamespace(lock=lambda: nullcontext())
            reader = SimpleNamespace(snapshot=Mock(return_value={'invariants': {'same': True}}))
            evidence = directory / 'once'
            with patch.object(TRACE, 'identity'), patch.object(TRACE, 'protected'), \
                    patch.object(TRACE, 'factory', return_value=(None, device, None, reader)), \
                    patch.object(TRACE, 'BASE', directory), patch.object(TRACE, 'EVIDENCE', evidence), \
                    patch.object(TRACE, 'PARAMETER', parameter), patch.object(TRACE, 'MD', directory), \
                    patch.object(TRACE, 'physical', return_value={'packets': 1}), patch.object(TRACE, 'command', return_value='') as command, \
                    patch.object(TRACE.signal, 'signal'), patch.object(TRACE.time, 'sleep', side_effect=failure):
                if failure is None:
                    TRACE.run(execute=True)
                else:
                    with self.assertRaises(type(failure)):
                        TRACE.run(execute=True)
                self.assertEqual(parameter.read_text().strip(), '0')
                self.assertEqual(json.loads((evidence / 'restored.json').read_text())['debug'], '0')
                result = json.loads((evidence / 'result.json').read_text())
                self.assertEqual(result['state'], 'failed-no-retry' if failure else 'full-MUX-passive-window-and-restoration-verified')
                self.assertEqual(command.call_args_list[0].args[0][0], 'systemd-run')
                self.assertIn(['systemctl', 'stop', TRACE.TIMER + '.timer'], [call.args[0] for call in command.call_args_list])
                self.assertEqual(reader.snapshot.call_count, 2)
                with self.assertRaisesRegex(ValueError, 'already attempted'):
                    TRACE.run(execute=True)

    def test_actual_capture_control_flow_restores_after_success(self):
        self.exercise_capture()

    def test_actual_capture_control_flow_restores_after_interruption(self):
        self.exercise_capture(RuntimeError('interrupted'))


class ActualCaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/device-passive-full-MUX-v1.tar.gz'
        if hashlib.sha256(path.read_bytes()).hexdigest() != 'c5a677de72ab8bc5ab45698bf249228ab83503e2a620f560ad98e1b2246bc544':
            raise ValueError('actual passive full-MUX capture changed')
        cls.archive = tarfile.open(path, 'r:gz')
        cls.addClassCleanup(cls.archive.close)
        cls.prefix = 'var/lib/pecm30-creg-state-20261210/passive-full-MUX-v1-' + TRACE.BOOT_ID + '/'

    def read(self, name):
        return self.archive.extractfile(self.prefix + name).read().decode()

    def document(self, name):
        return json.loads(self.read(name))

    def decoded(self):
        start, end = self.document('start.json'), self.document('end.json')
        return ANALYSIS.decode(self.read('dmesg.log'), start['clock']['monotonic_ns'] / 1e9, end['clock']['monotonic_ns'] / 1e9)

    def test_actual_new_405_byte_frame_is_complete_CRC_checked_DMF_network_info(self):
        result = self.decoded()
        self.assertEqual(result['largest_RX_chunk'], 405)
        self.assertEqual(len(result['RX_URC_frames']), 1)
        frame = result['RX_URC_frames'][0]
        self.assertEqual(frame['dlci'], 2)
        self.assertEqual(len(bytes.fromhex(frame['payload_hex'])), 398)
        self.assertTrue(frame['text'].startswith('\r\n+EDMFAPP: 20000,203,'))
        self.assertFalse(result['previous_uncaptured_wake_payload_identified'])

    def test_complete_RX_and_TX_bytes_match_independent_physical_counters(self):
        result = self.decoded()
        start, end = self.document('start.json'), self.document('end.json')
        self.assertEqual(result['full_RX_bytes'], end['physical']['at_rx_bytes'] - start['physical']['at_rx_bytes'])
        self.assertEqual(result['full_TX_bytes'], end['physical']['at_tty_tx_sent_bytes'] - start['physical']['at_tty_tx_sent_bytes'])
        self.assertEqual((result['full_RX_bytes'], result['full_TX_bytes']), (2772, 2940))
        self.assertEqual(result['incomplete_TX_commands'], [])
        self.assertEqual({entry['text'] for entry in result['TX_AT_commands']},
                         {'AT+CGATT?\r', 'AT+COPS=3,2\r', 'AT+COPS?\r', 'AT+COPS=3,0\r', 'AT+CEREG?\r', 'AT+CESQ\r'})

    def test_actual_capture_restored_debug_and_preserved_native_owners_and_PM(self):
        result = self.document('result.json')
        self.assertEqual(result['state'], 'full-MUX-passive-window-and-restoration-verified')
        self.assertFalse(result['sleep_requested'])
        self.assertFalse(result['commands_sent'])
        self.assertFalse(result['raw_TTY_opened'])
        self.assertFalse(result['data_enabled'])
        self.assertEqual(self.document('restored.json')['debug'], '0')
        before, after = self.document('before.json'), self.document('after.json')
        self.assertEqual(before['invariants'], after['invariants'])
        self.assertEqual(before['stats'], after['stats'])
        stable = lambda snapshot: {name: value for name, value in snapshot['parameters'].items()
                                   if name != 'at_tty_tx_sent_bytes'}
        self.assertEqual(stable(before), stable(after))
        self.assertEqual(int(after['parameters']['at_tty_tx_sent_bytes']) - int(before['parameters']['at_tty_tx_sent_bytes']), 2940)
        self.assertEqual(after['stats']['success'], '17')
        self.assertEqual(after['modem']['dbus-path'], '/org/freedesktop/ModemManager1/Modem/7')

    def test_own_RIL_identifies_DMF_and_does_not_justify_disabling_it_with_zero(self):
        path = ROOT / 'artifacts/pecm30-md-recovery-20261210/ida-own-ril-EDMFAPP-v1.json'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), '62931c95171e348ec7fa85ce0c043b0fb25fd5d964fafc04affdae3d2faa4522')
        evidence = json.loads(path.read_text())
        self.assertTrue(evidence['read_only'])
        self.assertFalse(evidence['hardware_commands_sent'])
        functions = {entry['address']: entry['pseudocode'] for entry in evidence['functions']}
        self.assertIn('EDMFAPP NWInfo:', functions['0x399b38'])
        self.assertIn('AT+EDMFAPP=2,5,%d', functions['0x416efc'])
        self.assertIn('*v5 > 0', functions['0x416efc'])
        self.assertIn('1800LL * *v5', functions['0x416efc'])
        self.assertIn('AT+EDMFAPP=2,4,%u', functions['0x4171e0'])


if __name__ == '__main__':
    unittest.main()
