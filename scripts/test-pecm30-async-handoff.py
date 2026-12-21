#!/usr/bin/env python3
"""Model the new stock handoff's stop ordering and real reset commit with virtual registers."""

import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


CONTROL = load('async_handoff', ROOT / 'artifacts/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py')
ORIGINAL = load('accepted_handoff', ROOT / 'artifacts/pecm30-scp-latency-20261209/controlled-handoff-once.py')
OFF = {'0x1000616c': 0, '0x10006300': 0, '0x10006398': 3,
       '0x10001228': 0x80, '0x10001b90': 0x101004}


class RegisterMap(bytearray):
    def __init__(self, nonrst=0, corrupt=False):
        super().__init__(4096)
        struct.pack_into('<I', self, 0x24, nonrst)
        struct.pack_into('<I', self, 0, 0x59)
        struct.pack_into('<I', self, 0xc, 0x44)
        self.writes, self.corrupt = [], corrupt

    def __enter__(self):
        return self

    def __exit__(self, *arguments):
        pass

    def __setitem__(self, location, value):
        self.writes.append((location.start, bytes(value)))
        super().__setitem__(location, value)
        if self.corrupt and location.start == 0x24:
            super().__setitem__(location, bytes(4))


class HandoffTests(unittest.TestCase):
    def test_default_and_missing_identity_do_not_touch_hardware(self):
        with patch('sys.argv', ['handoff']), patch.object(CONTROL, 'preflight') as action, patch('builtins.print'):
            CONTROL.main()
            action.assert_not_called()
        with patch('sys.argv', ['handoff', '--execute']), patch.object(CONTROL, 'preflight') as action:
            with self.assertRaises(SystemExit):
                CONTROL.main()
            action.assert_not_called()

    def test_actual_commit_exact_writes_and_fail_closed_guards(self):
        for mode in ('valid', 'wrong-boot', 'MD-on', 'changed-marker', 'bad-readback'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                evidence = Path(directory)
                registers = RegisterMap(nonrst=8 if mode == 'changed-marker' else 0, corrupt=mode == 'bad-readback')
                radio = MagicMock()
                radio.identity.return_value = 'wrong' if mode == 'wrong-boot' else CONTROL.BOOT_ID
                original = MagicMock()
                original.snapshot.return_value = OFF | ({'0x1000616c': 1} if mode == 'MD-on' else {})
                original.verify_off.side_effect = ORIGINAL.verify_off
                with patch.object(CONTROL, 'EVIDENCE', evidence), \
                        patch.object(CONTROL.os, 'open', return_value=123) as opened, \
                        patch.object(CONTROL.os, 'close'), patch.object(CONTROL.os, 'sync'), \
                        patch.object(CONTROL.mmap, 'mmap', return_value=registers), \
                        patch.object(CONTROL.subprocess, 'run'), patch('builtins.print'):
                    result = {}
                    if mode == 'valid':
                        CONTROL.commit_reset(radio, original, 0, result)
                        self.assertEqual([offset for offset, _ in registers.writes], [0x20, 0, 0x24, 0x14])
                        self.assertEqual(registers.writes[-1][1], struct.pack('<I', 0x1209))
                        self.assertEqual(struct.unpack_from('<I', registers, 0)[0], 0x22000000)
                        self.assertEqual(struct.unpack_from('<I', registers, 0x24)[0], 4)
                        self.assertIn('verified-before-one-reset', result['state'])
                    else:
                        with self.assertRaises(ValueError):
                            CONTROL.commit_reset(radio, original, 0, result)
                        self.assertFalse(any(offset == 0x14 for offset, _ in registers.writes))
                        if mode in ('wrong-boot', 'MD-on'):
                            opened.assert_not_called()

    def run_ordered_stop(self, owner_remains):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            evidence = directory / 'attempt'
            sys_module = directory / 'sys-module'
            parameters = sys_module / 'pecm30_fastboot_handoff/parameters'
            parameters.mkdir(parents=True)
            for name, value in {'scp_stopped': 'Y', 'marked': 'Y', 'pdn1_before': '0', 'pdn1_after': '8192'}.items():
                (parameters / name).write_text(value)

            def redirected(path):
                if str(path).startswith('/sys/module'):
                    return sys_module / str(path).removeprefix('/sys/module').lstrip('/')
                return Path(path)

            radio = MagicMock()
            radio.SERIAL = 'PECM30TEST000001'
            radio.command.return_value = '100' if owner_remains else '0'
            original = MagicMock()
            original.snapshot.return_value = OFF
            original.verify_off.side_effect = ORIGINAL.verify_off
            calls = []
            with patch.object(CONTROL, 'preflight', return_value=(radio, original, directory / 'previous', 0)), \
                    patch.object(CONTROL, 'EVIDENCE', evidence), patch.object(CONTROL, 'Path', side_effect=redirected), \
                    patch.object(CONTROL, 'command', side_effect=lambda arguments, **options: calls.append(arguments)), \
                    patch.object(CONTROL, 'commit_reset', side_effect=lambda *arguments: calls.append(['commit'])), \
                    patch('sys.argv', ['handoff', '--execute', '--expect-boot-id', CONTROL.BOOT_ID]):
                if owner_remains:
                    with self.assertRaises(ValueError):
                        CONTROL.main()
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(json.loads((evidence / 'result.json').read_text())['state'], 'failed-no-reset-retry')
                else:
                    CONTROL.main()
                    self.assertLess(calls.index(['rmmod', 'pecm30_scp_sensor_event']), calls.index(['rmmod', 'scp_pwr2']))
                    self.assertLess(calls.index(['rmmod', 'pecm30_scp_logger']), calls.index(['rmmod', 'scp_pwr2']))
                    poweroff = next(index for index, command in enumerate(calls) if 'power_off_only=1' in command)
                    handoff = next(index for index, command in enumerate(calls) if 'prepare=1' in command)
                    self.assertLess(poweroff, handoff)
                    self.assertEqual(calls[-1], ['commit'])
                    self.assertFalse(any('pecm30_scp_probe' in command for command in calls))
                count = len(calls)
                with self.assertRaises(FileExistsError):
                    CONTROL.main()
                self.assertEqual(len(calls), count)

    def test_actual_ordered_shutdown_drains_irqs_before_reset(self):
        self.run_ordered_stop(False)

    def test_live_owner_aborts_before_unload_or_reset_and_never_retries(self):
        self.run_ordered_stop(True)


if __name__ == '__main__':
    unittest.main()
