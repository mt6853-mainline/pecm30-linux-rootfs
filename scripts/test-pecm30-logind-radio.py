#!/usr/bin/env python3
"""Exercise owned runtime target overrides, native resume evidence and dynamic modem selection."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('logind_radio', ROOT / 'scripts/pecm30-logind-radio-test.py')
LOGIND = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(LOGIND)


def runtime_fixture():
    assert os.geteuid() == 0
    with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
        directory = Path(directory)
        persistent, vendor, control, runtime = (directory / name for name in ('etc', 'usr', 'control', 'private'))
        for path in (persistent, vendor, control):
            path.mkdir()
        for name in LOGIND.TARGETS:
            (persistent / name).symlink_to('/dev/null')
            (vendor / name).write_text('[Unit]\nDescription=bounded test\nDefaultDependencies=no\n')
        original = {name: LOGIND.mask_identity(persistent / name) for name in LOGIND.TARGETS}
        core = MagicMock()
        core.save.side_effect = lambda path, value: path.write_text(json.dumps(value))
        with patch.object(LOGIND, 'protected_directory'):
            owner = LOGIND.prepare_targets(core, runtime, control, persistent, vendor)
        LOGIND.expose_targets(owner, runtime, control, persistent)
        for name in LOGIND.TARGETS:
            assert (control / name).stat().st_ino == (runtime / name).stat().st_ino
            assert original[name] == LOGIND.mask_identity(persistent / name)
        LOGIND.remove_targets(owner, runtime, control, persistent)
        LOGIND.remove_targets(owner, runtime, control, persistent)
        for name in LOGIND.TARGETS:
            assert not (control / name).exists()
            assert original[name] == LOGIND.mask_identity(persistent / name)
        LOGIND.expose_targets(owner, runtime, control, persistent)
        name = LOGIND.TARGETS[0]
        (control / name).unlink()
        (control / name).write_text('foreign owner')
        try:
            LOGIND.remove_targets(owner, runtime, control, persistent)
        except ValueError:
            pass
        else:
            raise AssertionError('foreign runtime target was removed')
        assert (control / name).read_text() == 'foreign owner'
        assert original[name] == LOGIND.mask_identity(persistent / name)
        (control / name).unlink()
        (control / name).symlink_to('/dev/null')
        try:
            LOGIND.remove_targets(owner, runtime, control, persistent)
        except ValueError:
            pass
        else:
            raise AssertionError('foreign runtime symlink was removed')
        assert (control / name).is_symlink()
    print('real root-namespace hardlink publication/removal/foreign-owner refusal passed; persistent masks untouched')


class LogindTests(unittest.TestCase):
    def test_completed_invocation_comes_from_child_journal_not_inactive_unit_property(self):
        journal = LOGIND.load('logind_actual_journal_test', ROOT / 'scripts/pecm30-logind-radio-journal.py',
                              'd79782c69bb9563cd13a08e588db1ec119ff29e7c9427e95ae6bc2a3ac2f41ee')
        invocation = '448a825062fd4ba3b312eb76950f83af'
        messages = ("Successfully froze unit 'user.slice'.", "Performing sleep operation 'suspend'...",
                    "System returned from sleep operation 'suspend'.", "Successfully thawed unit 'user.slice'.")
        records = [{'_SYSTEMD_UNIT': 'systemd-suspend.service', '_SYSTEMD_INVOCATION_ID': invocation,
                    'MESSAGE': message} for message in messages]
        records.append({'_SYSTEMD_UNIT': 'init.scope', 'INVOCATION_ID': invocation, 'MESSAGE': 'Finished System Suspend.'})
        self.assertEqual(journal.invocation_from_journal('\n'.join(map(json.dumps, records))), invocation)
        for index in range(len(records)):
            with self.subTest(index=index), self.assertRaises(ValueError):
                journal.invocation_from_journal('\n'.join(map(json.dumps, records[:index] + records[index + 1:])))
        records[0]['_SYSTEMD_INVOCATION_ID'] = '0' * 32
        with self.assertRaises(ValueError):
            journal.invocation_from_journal('\n'.join(map(json.dumps, records)))

    def test_real_filesystem_override_ownership_and_original_mask_identity(self):
        subprocess.run(['unshare', '-Ur', sys.executable, str(Path(__file__).resolve()), '--runtime-fixture'], check=True)

    def test_native_readback_must_follow_real_resume_and_policy_errors_fail(self):
        messages = ['system is about to suspend', 'ready to sleep; dropping inhibitor', 'system is resuming',
                    'native EREG policy readback mode 5 on network DLCI3; EPS policy unchanged']
        self.assertEqual(LOGIND.native_resume('\n'.join(messages))['native_EREG_post_resume_readback'], 5)
        for index in range(len(messages)):
            with self.subTest(index=index), self.assertRaises(ValueError):
                LOGIND.native_resume('\n'.join(messages[:index] + messages[index + 1:]))
        with self.assertRaises(ValueError):
            LOGIND.native_resume('\n'.join(messages[3:] + messages[:3]))
        with self.assertRaises(ValueError):
            LOGIND.native_resume('\n'.join(messages) + '\nnative EREG policy operation failed: busy')

    def test_modem_object_can_change_but_must_be_the_unique_native_device(self):
        device = MagicMock()
        modem = {'dbus-path': '/org/freedesktop/ModemManager1/Modem/1',
                 'generic': {'physdev': '/sys/devices/platform/pecm30-modem', 'plugin': 'PECM30', 'state': 'registered',
                             'bearers': [], 'current-modes': 'allowed: 2g, 3g, 4g, 5g; preferred: none',
                             'access-technologies': ['5gnr']},
                 '3gpp': {'registration-state': 'home', 'packet-service-state': 'attached'}}
        device.command.side_effect = [json.dumps({'modem-list': [modem['dbus-path']]}), json.dumps({'modem': modem})]
        self.assertEqual(LOGIND.modem_snapshot(device), modem)
        self.assertIn(modem['dbus-path'], device.command.call_args.args[0])
        device.command.side_effect = [json.dumps({'modem-list': [modem['dbus-path']] * 2})] + [json.dumps({'modem': modem})] * 2
        with self.assertRaises(ValueError):
            LOGIND.modem_snapshot(device)
        modem['generic']['bearers'] = ['/bearer/0']
        device.command.side_effect = [json.dumps({'modem-list': [modem['dbus-path']]}), json.dumps({'modem': modem})]
        with self.assertRaises(ValueError):
            LOGIND.modem_snapshot(device)

    def test_cleanup_keeps_devices_stage_and_RTC_while_sleep_action_is_live(self):
        factory, core, device, pm, reader = (MagicMock() for unused in range(5))
        factory.hardware.return_value = (core, device, pm, reader)
        device.radio.identity.return_value = LOGIND.BOOT_ID
        ownership = {'boot_id': LOGIND.BOOT_ID, 'targets': dict.fromkeys(LOGIND.TARGETS)}
        with patch.object(LOGIND, 'load', return_value=factory), patch.object(Path, 'read_text', return_value=json.dumps(ownership)), \
                patch.object(LOGIND, 'remove_targets') as remove, patch.object(LOGIND, 'command'), \
                patch.object(LOGIND, 'property_value', side_effect=['masked', 'masked', 'activating']):
            with self.assertRaisesRegex(ValueError, 'preserve devices'):
                LOGIND.cleanup()
            remove.assert_called_once_with(ownership)
            reader.write.assert_not_called()

    def test_default_and_wrong_boot_never_initialize_hardware(self):
        with patch('sys.argv', ['logind']), patch.object(LOGIND, 'run') as run, patch('builtins.print'):
            LOGIND.main()
            run.assert_not_called()

    def test_read_only_witness_and_current_accessor_defaults_are_hardware_free(self):
        for filename, entrypoint in (('pecm30-logind-radio-observe-once.py', 'run'), ('pecm30-logind-radio-live.py', 'hardware')):
            specification = importlib.util.spec_from_file_location('logind_default_' + filename, ROOT / 'scripts' / filename)
            module = importlib.util.module_from_spec(specification)
            specification.loader.exec_module(module)
            with patch('sys.argv', ['logind']), patch.object(module, entrypoint) as hardware, patch('builtins.print'):
                module.main()
                hardware.assert_not_called()
            with patch('sys.argv', ['logind', '--execute']), patch.object(module, entrypoint) as hardware:
                with self.assertRaises(SystemExit):
                    module.main()
                hardware.assert_not_called()
        with patch('sys.argv', ['logind', '--execute']), patch.object(LOGIND, 'run') as run:
            with self.assertRaises(SystemExit):
                LOGIND.main()
            run.assert_not_called()


if __name__ == '__main__':
    if '--runtime-fixture' in sys.argv:
        runtime_fixture()
    else:
        unittest.main()
