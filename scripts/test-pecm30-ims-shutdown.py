#!/usr/bin/env python3
"""Verify native pre-shutdown identity fences, JSON parsing and fail-closed dispatch offline."""

import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('ims_shutdown', ROOT / 'scripts/pecm30-ims-shutdown.py')
SHUTDOWN = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(SHUTDOWN)
BOOT = 'cca99c0c-9ba9-4dd0-a10a-a8eec6ab25f7'
PID = 54427
OWNER = ':1.616'
MODEM_PATH = SHUTDOWN.ROOT_PATH + '/Modem/27'


def value(signature, data):
    return {'type': signature, 'data': data}


def result(signature, data):
    return value(signature, [data])


def clean_status(generation=7, prepared=True):
    return result('a{sv}', {
        'api-generation': value('t', generation), 'shutdown-requested': value('b', prepared),
        'configuration-control': value('a{sv}', {
            'mode': value('s', 'stopped'), 'durable-intent': value('b', False),
            'command-pending': value('b', False), 'configuration-accepted': value('b', False)}),
        'bearer-control': value('a{sv}', {
            'mode': value('u', 0), 'queued': value('u', 0), 'write-pending': value('b', False),
            'durable-intent': value('b', False), 'notification-mode-uncertain': value('b', False),
            'subscription-attempted': value('b', True)})})


def native_objects():
    return result('a{oa{sa{sv}}}', {MODEM_PATH: {
        SHUTDOWN.MODEM: {'Device': value('s', 'pecm30-modem'), 'Plugin': value('s', 'PECM30')},
        SHUTDOWN.IMS: {}}})


class FakeBusctl:
    def __init__(self):
        self.calls = []
        self.prepared = False
        self.objects = native_objects()
        self.status = clean_status()
        self.failure = None
        self.prepare_response = None
        self.owner_after_prepare = OWNER
        self.owner_pid = PID

    def run(self, command, **kwargs):
        self.calls.append(command)
        self.assert_command(command, kwargs)
        method = command[8]
        if method == self.failure:
            raise subprocess.TimeoutExpired(command, kwargs['timeout'])
        if method == 'GetNameOwner':
            response = result('s', self.owner_after_prepare if self.prepared else OWNER)
        elif method == 'GetConnectionUnixProcessID':
            response = result('u', self.owner_pid)
        elif method == 'GetManagedObjects':
            response = self.objects
        elif method == 'GetStatus':
            response = copy.deepcopy(self.status)
            response['data'][0]['shutdown-requested'] = value('b', self.prepared)
        elif method == 'PrepareShutdown':
            self.prepared = True
            response = self.prepare_response if self.prepare_response is not None else self.status
        elif method == 'Enable':
            if not self.prepared or command[9:] != ['b', 'false']:
                raise AssertionError('unexpected disable dispatch')
            return SimpleNamespace(stdout='')
        else:
            raise AssertionError('unexpected D-Bus method')
        return SimpleNamespace(stdout=json.dumps(response))

    def assert_command(self, command, kwargs):
        if command[:3] != ['/usr/bin/busctl', '--system', '--json=short'] or command[4] != 'call':
            raise AssertionError('unexpected busctl invocation')
        if command[8] not in ('GetNameOwner', 'GetConnectionUnixProcessID') and command[5] != OWNER:
            raise AssertionError('modem operation did not bind unique owner')
        if kwargs['timeout'] > 45 or kwargs.get('shell'):
            raise AssertionError('unbounded or shell dispatch')
        if any(key.startswith(('DBUS_', 'SYSTEMD_BUS_')) for key in kwargs['env']):
            raise AssertionError('bus address environment override was not removed')

    def mutations(self):
        return [command[8] for command in self.calls if command[8] in ('PrepareShutdown', 'Enable')]


class ShutdownTests(unittest.TestCase):
    def execute(self, bus, identity=None):
        with patch.object(SHUTDOWN, 'read_identity', side_effect=identity or (lambda pid: (BOOT, pid, 461550))), \
                patch.object(SHUTDOWN.subprocess, 'run', side_effect=bus.run), \
                patch.dict(SHUTDOWN.os.environ, {'DBUS_SYSTEM_BUS_ADDRESS': 'unix:path=/wrong',
                                                'SYSTEMD_BUS_ADDRESS': 'unix:path=/wrong'}):
            SHUTDOWN.Shutdown(PID).execute()

    def test_offline_default_does_not_read_identity_or_contact_bus(self):
        with patch.object(SHUTDOWN, 'Shutdown') as controller, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(SHUTDOWN.main([]), 0)
        controller.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())['execute'])

    def test_standard_disable_only_after_native_quiescence_with_nonzero_modem_index(self):
        bus = FakeBusctl()
        self.execute(bus)
        self.assertEqual(bus.mutations(), ['PrepareShutdown', 'Enable'])
        self.assertEqual(bus.calls[-1][6], MODEM_PATH)
        self.assertEqual(bus.calls[-1][7], SHUTDOWN.MODEM)

    def test_never_activated_passive_owner_does_not_fabricate_notification_off_proof(self):
        for mode in ('passive', 'stopped'):
            with self.subTest(mode=mode):
                bus = FakeBusctl()
                status = bus.status['data'][0]
                status['configuration-control']['data']['mode'] = value('s', mode)
                status['bearer-control']['data']['notification-mode-uncertain'] = value('b', True)
                status['bearer-control']['data']['subscription-attempted'] = value('b', False)
                self.execute(bus)
                self.assertEqual(bus.mutations(), ['PrepareShutdown', 'Enable'])

    def test_actual_cached_objectmanager_result_matches_native_uid_but_old_interface_is_refused(self):
        captured = ROOT / 'artifacts/pecm30-ims-dbus-20261211/passive-managed-objects-v1.json'
        objects = SHUTDOWN.decode(captured.read_text())
        with self.assertRaisesRegex(ValueError, 'interface mismatch'):
            SHUTDOWN.discover(objects)
        matches = [interfaces for interfaces in objects['data'][0].values()
                   if SHUTDOWN.MODEM in interfaces and
                   interfaces[SHUTDOWN.MODEM]['Device']['data'] == 'pecm30-modem']
        self.assertEqual(len(matches), 1)
        matches[0][SHUTDOWN.IMS] = {}
        self.assertRegex(SHUTDOWN.discover(objects), r'/Modem/[0-9]+$')

    def test_ambiguous_uid_wrong_plugin_and_missing_interface_refuse_before_mutation(self):
        for fault in ('duplicate', 'plugin', 'interface', 'path'):
            with self.subTest(fault=fault):
                bus = FakeBusctl()
                objects = bus.objects['data'][0]
                if fault == 'duplicate':
                    objects[SHUTDOWN.ROOT_PATH + '/Modem/28'] = copy.deepcopy(objects[MODEM_PATH])
                elif fault == 'plugin':
                    objects[MODEM_PATH][SHUTDOWN.MODEM]['Plugin'] = value('s', 'generic')
                elif fault == 'interface':
                    del objects[MODEM_PATH][SHUTDOWN.IMS]
                else:
                    objects[MODEM_PATH + '/bad'] = objects.pop(MODEM_PATH)
                with self.assertRaises(ValueError):
                    self.execute(bus)
                self.assertEqual(bus.mutations(), [])

    def test_unproven_configuration_or_bearer_cleanup_blocks_disable(self):
        faults = [('configuration-control', 'mode', value('s', 'faulted')),
                  ('configuration-control', 'durable-intent', value('b', True)),
                  ('configuration-control', 'command-pending', value('b', True)),
                  ('configuration-control', 'configuration-accepted', value('b', True)),
                  ('bearer-control', 'mode', value('u', 4)),
                  ('bearer-control', 'queued', value('u', 1)),
                  ('bearer-control', 'write-pending', value('b', True)),
                  ('bearer-control', 'notification-mode-uncertain', value('b', True)),
                  ('bearer-control', 'durable-intent', value('b', True))]
        for group, key, wrong in faults:
            with self.subTest(group=group, key=key):
                bus = FakeBusctl()
                bus.status['data'][0][group]['data'][key] = wrong
                with self.assertRaises(ValueError):
                    self.execute(bus)
                self.assertEqual(bus.mutations(), ['PrepareShutdown'])

    def test_owner_pid_or_api_generation_changes_cannot_disable(self):
        for fault in ('pid', 'owner', 'generation', 'fence', 'starttime'):
            with self.subTest(fault=fault):
                bus = FakeBusctl()
                identity = None
                if fault == 'pid':
                    bus.owner_pid = PID + 1
                elif fault == 'owner':
                    bus.owner_after_prepare = ':1.999'
                elif fault == 'generation':
                    bus.prepare_response = clean_status(generation=8)
                elif fault == 'fence':
                    bus.prepare_response = clean_status(prepared=False)
                else:
                    identity = lambda pid: (BOOT, pid, 461551 if bus.prepared else 461550)
                with self.assertRaises(ValueError):
                    self.execute(bus, identity=identity)
                self.assertNotIn('Enable', bus.mutations())

    def test_timeout_has_no_fallback_or_automatic_retry(self):
        for method in ('GetStatus', 'PrepareShutdown', 'Enable'):
            with self.subTest(method=method):
                bus = FakeBusctl()
                bus.failure = method
                with self.assertRaises(subprocess.TimeoutExpired):
                    self.execute(bus)
                self.assertEqual([command[8] for command in bus.calls].count(method), 1)
                if method != 'Enable':
                    self.assertNotIn('Enable', bus.mutations())

    def test_strict_json_types_reject_duplicate_boolean_unsigned_and_multiple_results(self):
        for output in ('{"type":"t","type":"u","data":[1]}',
                       '{"type":"a{sv}","data":[{"x":1,"x":2}]}'):
            with self.assertRaises(ValueError):
                SHUTDOWN.decode(output)
        for malformed in (value('t', True), value('t', -1), value('t', 1 << 64), value('u', '1')):
            with self.assertRaises(ValueError):
                SHUTDOWN.typed(malformed, malformed['type'])
        with self.assertRaises(ValueError):
            SHUTDOWN.result_value(value('s', ['a', 'b']), 's')
        with self.assertRaises(ValueError):
            SHUTDOWN.status_generation(clean_status(generation=0))

    def test_total_deadline_prevents_another_command(self):
        bus = FakeBusctl()
        with patch.object(SHUTDOWN, 'read_identity', return_value=(BOOT, PID, 1)), \
                patch.object(SHUTDOWN.subprocess, 'run', side_effect=bus.run):
            controller = SHUTDOWN.Shutdown(PID)
            controller.deadline = -1
            before = len(bus.calls)
            with self.assertRaisesRegex(ValueError, 'deadline'):
                controller.execute()
            self.assertEqual(len(bus.calls), before)

    def test_physical_serial_boot_and_mainpid_starttime_are_checked(self):
        stat_line = str(PID) + ' (ModemManager worker) ' + ' '.join(['S'] + ['0'] * 18 + ['461550'])
        contents = {'/proc/sys/kernel/random/boot_id': BOOT, '/proc/cmdline': 'androidboot.serialno=' + SHUTDOWN.SERIAL,
                    '/proc/' + str(PID) + '/stat': stat_line}
        with patch.object(SHUTDOWN.os, 'geteuid', return_value=0), \
                patch.object(SHUTDOWN.os, 'readlink', return_value='/usr/bin/ModemManager'), \
                patch.object(SHUTDOWN.Path, 'stat', return_value=SimpleNamespace(st_uid=0)), \
                patch.object(SHUTDOWN.Path, 'read_text', lambda path: contents[str(path)]):
            self.assertEqual(SHUTDOWN.read_identity(PID), (BOOT, PID, 461550))
            for cmdline in ('androidboot.serialno=WRONG',
                            'androidboot.serialno=' + SHUTDOWN.SERIAL + ' oplusboot.serialno=WRONG', ''):
                contents['/proc/cmdline'] = cmdline
                with self.assertRaises(ValueError):
                    SHUTDOWN.read_identity(PID)
            contents['/proc/cmdline'] = 'androidboot.serialno=' + SHUTDOWN.SERIAL
            contents['/proc/' + str(PID) + '/stat'] = stat_line.replace(') S ', ') Z ')
            with self.assertRaises(ValueError):
                SHUTDOWN.read_identity(PID)
            with self.assertRaises(ValueError):
                SHUTDOWN.read_identity(None)


if __name__ == '__main__':
    unittest.main()
