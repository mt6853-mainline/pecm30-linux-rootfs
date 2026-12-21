#!/usr/bin/env python3
"""Test cold MUX anchors, the actual native verifier and worker compatibility without target access."""

from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)
    return module


BUILD = load('ims_transport_build', ROOT / 'scripts/build-pecm30-ims-core.py')


class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='ims-transport-', dir=ROOT / 'out')
        cls.directory = Path(cls.temporary.name)
        cls.candidate = cls.directory / 'candidate'
        cls.manifest = BUILD.build(cls.candidate)
        for name in ('pecm30-modem-mux.py', 'pecm30-netagent-codec.py', 'pecm30-modem-at.py'):
            shutil.copyfile(ROOT / 'scripts' / name, cls.candidate / name)
        cls.attach = load('ims_transport_cold_attach', cls.candidate / 'pecm30-gsm-mux.py')

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def generated_record(self):
        attach = self.attach
        record = {}
        paths = ['/dev/ttyCCCI0', '/dev/gsmtty1', '/dev/gsmtty2', '/dev/gsmtty3', '/dev/gsmtty5',
                 '/dev/gsmtty59', '/dev/gsmtty45', '/dev/gsmtty44', '/dev/gsmtty58']
        with ExitStack() as stack:
            capabilities = stack.enter_context(mock.patch.object(attach, 'limit_mux_capabilities'))
            runtime = stack.enter_context(mock.patch.object(attach, 'RUNTIME'))
            runtime.__truediv__.return_value.exists.return_value = False
            path = stack.enter_context(mock.patch.object(attach, 'Path'))
            path.return_value.read_text.side_effect = [
                'androidboot.serialno=PECM30TEST000001', ' '.join(['0'] * 21 + ['456'])]
            path.return_value.__truediv__.return_value.read_text.side_effect = ['Y', '0', 'N', 'N']
            stack.enter_context(mock.patch.object(attach.os, 'geteuid', return_value=0))
            stack.enter_context(mock.patch.object(attach.os, 'getpid', return_value=123))
            opened = stack.enter_context(mock.patch.object(attach.os, 'open', side_effect=range(10, 19)))
            closed = stack.enter_context(mock.patch.object(attach.os, 'close'))
            written = stack.enter_context(mock.patch.object(attach.os, 'write'))
            stack.enter_context(mock.patch.object(attach.os, 'chmod'))
            raw = stack.enter_context(mock.patch.object(attach.tty, 'setraw'))
            stack.enter_context(mock.patch.object(attach.fcntl, 'flock'))

            def ioctl(descriptor, request, buffer=None, mutate=True):
                if request == attach.GSM_GETCONF:
                    buffer[:] = attach.configuration(bytes(76))
                elif request == attach.GSM_GETFIRST:
                    buffer[:] = attach.struct.pack('=I', 1)

            def run(arguments, **keywords):
                if arguments[0] == 'udevadm':
                    self.assertEqual(opened.call_count, 9)
                    self.assertEqual(raw.call_count, 9)
                    closed.assert_not_called()
                return mock.Mock(stdout='inactive')

            stack.enter_context(mock.patch.object(attach.fcntl, 'ioctl', side_effect=ioctl))
            stack.enter_context(mock.patch.object(attach.MUX.AT, 'transact', return_value=(b'OK', 'OK')))
            stack.enter_context(mock.patch.object(attach.MUX, 'transition_end', return_value=0))
            stack.enter_context(mock.patch.object(attach.subprocess, 'run', side_effect=run))
            stack.enter_context(mock.patch.object(attach.signal, 'signal'))
            stack.enter_context(mock.patch.dict(attach.os.environ, {}, clear=True))
            stack.enter_context(mock.patch('builtins.print'))
            stack.enter_context(mock.patch.object(attach.json, 'dump', side_effect=lambda value, stream: record.update(value)))

            def pause():
                closed.assert_not_called()
                self.assertEqual([call.args[0] for call in opened.call_args_list], paths)
                written.assert_called_once_with(10, attach.MUX.CMUX_COMMAND + b'\r')
                self.assertEqual([call.args[0] for call in raw.call_args_list], list(range(10, 19)))
                raise SystemExit(0)

            stack.enter_context(mock.patch.object(attach.signal, 'pause', side_effect=pause))
            with self.assertRaises(SystemExit):
                attach.attach()
            self.assertEqual(closed.call_args_list, [mock.call(descriptor) for descriptor in reversed(range(10, 19))])
        capabilities.assert_called_once_with()
        return record

    def test_actual_generated_mux_holds_raw_58_before_any_udev_probe(self):
        record = self.generated_record()
        self.assertEqual(record['ports'][-1], 'gsmtty58')
        self.assertEqual(record['ims_anchor'], 'cold-before-probe-v1')
        self.assertTrue(self.manifest['ims_cold_mux_attach_required'])
        self.assertFalse(self.manifest['ims_base_mux_preserved'])
        self.assertFalse(self.manifest['ims_cold_anchor_live_validated'])

    def test_actual_kernel_capability_parity_allows_proc_inspection_without_ptrace(self):
        output = subprocess.check_output(
            ['unshare', '-Ur', sys.executable, str(ROOT / 'scripts/tests/pecm30-ims-mux-capabilities.py'),
             str(self.candidate / 'pecm30-gsm-mux.py')], text=True)
        result = json.loads(output)
        expected = (1 << 12) | (1 << 21)
        for actual in (result['limited'], result['allowed']['status'], result['denied']['status']):
            for key in ('CapEff', 'CapPrm', 'CapBnd'):
                self.assertEqual(int(actual[key], 16), expected)
            for key in ('CapInh', 'CapAmb'):
                self.assertEqual(int(actual[key], 16), 0)
            self.assertEqual(actual['NoNewPrivs'], '1')
        self.assertEqual(result['allowed']['target'], '/dev/null')
        self.assertTrue(result['repeat_idempotent'])
        self.assertTrue(result['missing_bound_refused_before_changes'])
        self.assertTrue(self.manifest['ims_mux_privileges_limited_before_tty'])

    def test_privilege_failure_stops_before_any_tty_or_service_operation(self):
        attach = self.attach
        with mock.patch.object(attach, 'Path') as path, \
                mock.patch.object(attach.os, 'geteuid', return_value=0), \
                mock.patch.object(attach, 'limit_mux_capabilities', side_effect=PermissionError('capability refusal')), \
                mock.patch.object(attach.os, 'open') as opened, \
                mock.patch.object(attach.subprocess, 'run') as service, \
                mock.patch.object(attach.MUX.AT, 'transact') as transaction:
            path.return_value.read_text.return_value = 'androidboot.serialno=PECM30TEST000001'
            path.return_value.exists.return_value = True
            with self.assertRaisesRegex(PermissionError, 'capability refusal'):
                attach.attach()
            opened.assert_not_called()
            service.assert_not_called()
            transaction.assert_not_called()

    def test_actual_native_verifier_accepts_generated_record_and_rejects_stale_or_unsafe_owners(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        source = (self.candidate / 'mm-ims-transport-pecm30.c').read_text()
        (self.directory / 'ims-transport-actual.inc').write_text(re.sub(r'^#include[^\n]*\n', '', source, flags=re.M))
        record = self.directory / 'actual-generated-ready.json'
        record.write_text(json.dumps(self.generated_record()))
        binary = self.directory / 'transport-test'
        subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                        '-I', str(self.directory), str(ROOT / 'scripts/tests/pecm30-ims-transport-runtime.c'),
                        '-o', str(binary), *flags], check=True)
        subprocess.run([str(binary)], env=dict(os.environ, TMPDIR=str(self.directory),
                       PECM30_IMS_TEST_GENERATED_RECORD=str(record)), check=True)

    def test_generated_worker_preserves_legacy_preflights(self):
        tests = load('ims_transport_worker_regressions', ROOT / 'scripts/test-pecm30-cellular-mm.py')
        worker = types.ModuleType('ims_transport_generated_worker')
        worker.__file__ = str(ROOT / 'scripts/pecm30-cellular-mm-worker.py')
        sys.modules[worker.__name__] = worker
        exec(compile((self.candidate / 'pecm30-cellular-mm-worker.py').read_text(),
                     str(self.candidate / 'pecm30-cellular-mm-worker.py'), 'exec'), worker.__dict__)
        tests.WORKER = worker
        suite = unittest.defaultTestLoader.loadTestsFromModule(tests)
        result = unittest.TestResult()
        suite.run(result)
        self.assertEqual(result.failures + result.errors, [])

    def test_generated_worker_accepts_eight_anchors_only_with_cold_marker(self):
        worker = types.ModuleType('ims_transport_worker_eight')
        worker.__file__ = str(ROOT / 'scripts/pecm30-cellular-mm-worker.py')
        sys.modules[worker.__name__] = worker
        exec(compile((self.candidate / 'pecm30-cellular-mm-worker.py').read_text(),
                     str(self.candidate / 'pecm30-cellular-mm-worker.py'), 'exec'), worker.__dict__)
        backend = worker.NativeBackend.__new__(worker.NativeBackend)
        backend.dma_started = False
        backend.evidence = mock.MagicMock()
        backend.checkpoint = lambda: None
        replies = {'AT+CPIN?': '+CPIN: READY', 'AT+CEREG?': '+CEREG: 3,1,"580032","221019002",11,0,0',
                   'AT+CGATT?': '+CGATT: 1'}
        backend.at = lambda command, timeout: replies[command] + '\r\nOK\r\n'
        marker = mock.Mock()
        marker.stat.return_value = mock.Mock(st_uid=0, st_mode=0o100600)
        process = mock.Mock()
        process.read_text.return_value = ' '.join(['0'] * 21 + ['456'])
        values = {'run': 'N', 'probe': 'N', 'probe_source': '0.0.0.0', 'faulted': 'N', 'netif': '0',
                  'tx_bytes': '0', 'rx_bytes': '0', 'probe_target': '1.1.1.1', 'md_exceptions': '0',
                  'ccism_hs2_seen': 'Y', 'at_char_active': 'N', 'at_tty_active': 'Y',
                  'status': 'run=0 touched=0 pinned=0 pit_sw=0 budget_rx=0 budget_tx=0 md_pit_init=4000008f'}
        record = self.generated_record()
        with mock.patch.object(worker, 'Path', side_effect=lambda value: marker if str(value).startswith('/run/') else process), \
                mock.patch.object(worker.DEVICE, 'read_parameter', side_effect=lambda name, *parent: values[name]), \
                mock.patch.object(worker.DEVICE, 'command', side_effect=lambda arguments: '' if 'netns' in arguments else '[{"flags":[],"addr_info":[]}]'):
            marker.read_text.return_value = json.dumps(record)
            backend.preflight_native()
            record.pop('ims_anchor')
            marker.read_text.return_value = json.dumps(record)
            with self.assertRaises(ValueError):
                backend.preflight_native()

    def test_cold_candidate_cannot_be_used_by_live_mux_preserving_upgrader(self):
        package = load('ims_transport_live_package', ROOT / 'scripts/build-pecm30-ims-package.py')
        destination = self.directory / 'must-not-build-live'
        with self.assertRaisesRegex(ValueError, 'candidate changes the accepted transport'):
            package.build(destination, self.candidate)
        self.assertFalse(destination.exists())
        self.assertFalse(self.manifest['ims_base_mux_preserved'])
        self.assertIn('"$output/mm-ims-transport-pecm30.c"',
                      (self.candidate / 'build-pecm30-modemmanager-plugin.sh').read_text())


if __name__ == '__main__':
    unittest.main()
