#!/usr/bin/env python3
"""Check the explicit IRQ/PM package and boot-bound, read-only preparation gates."""

import copy
import importlib.util
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('irq_pm_build', ROOT / 'scripts/build-pecm30-radio-ccif-pm.py')
CHECK = load('irq_pm_preflight', ROOT / 'artifacts/pecm30-md-ccif-pm-20261210/preflight-stock-once.py')


class PackageTests(unittest.TestCase):
    def test_actual_builder_limits_changes_and_never_overwrites(self):
        original = BUILD.digest(BUILD.BASELINE / 'bundle/bundle.json')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'trial')
            current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            CHECK.validate_change(current, candidate)
            for name, expected in candidate['files'].items():
                self.assertEqual(BUILD.digest(output / 'bundle' / name), expected)
            pins = json.loads((output / 'bundle/assets/pins.json').read_text())
            self.assertEqual(pins['pecm30-md-loader.ko'], BUILD.MODULE_HASH)
            self.assertEqual(pins['pecm30-md-runtime-test'], BUILD.WRAPPER_HASH)
            for name, expected in candidate['installed_files'].items():
                self.assertEqual(BUILD.digest(output / 'install' / name.lstrip('/')), expected)
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
        self.assertEqual(BUILD.digest(BUILD.BASELINE / 'bundle/bundle.json'), original)

    def test_corrupt_candidate_or_frozen_baseline_fails_before_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            module = directory / 'module'
            module.mkdir()
            for name in ('pecm30-md-loader.ko', 'pecm30-md-runtime-test'):
                shutil.copyfile(BUILD.MODULE / name, module / name)
            (module / 'pecm30-md-runtime-test').write_text('changed')
            with patch.object(BUILD, 'MODULE', module), self.assertRaises(ValueError):
                BUILD.build(directory / 'invalid-module')
            baseline = directory / 'baseline'
            shutil.copytree(BUILD.BASELINE, baseline)
            (baseline / 'bundle/assets/scp-tcm-good.bin').write_bytes(b'changed')
            with patch.object(BUILD, 'BASELINE', baseline), self.assertRaises(ValueError):
                BUILD.build(directory / 'invalid-baseline')
            self.assertFalse((directory / 'invalid-module').exists())
            self.assertFalse((directory / 'invalid-baseline').exists())

    def test_manifest_rejects_firmware_services_plugin_or_unsupported_metadata(self):
        current = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        candidate = copy.deepcopy(current)
        candidate.update(ccif_event_service=True, online_md_pm='candidate-unverified', tty_atomic_tx_ready=False)
        candidate['files'].update({'assets/pecm30-md-loader.ko': BUILD.MODULE_HASH,
                                   'assets/pecm30-md-runtime-test': BUILD.WRAPPER_HASH,
                                   'assets/pins.json': 'new-pins'})
        CHECK.validate_change(current, candidate)
        for name in ('files', 'installed_files', 'ccif_event_service', 'online_md_pm', 'tty_atomic_tx_ready', 'serial'):
            invalid = copy.deepcopy(candidate)
            if name in ('files', 'installed_files'):
                invalid[name][next(identifier for identifier in invalid[name] if identifier not in BUILD.CHANGED)] = 'changed'
            else:
                invalid[name] = 'changed'
            with self.assertRaises(ValueError, msg=name):
                CHECK.validate_change(current, invalid)

    def test_default_preflight_never_accesses_hardware(self):
        with patch('sys.argv', ['preflight']), patch.object(CHECK, 'preflight') as action, patch('builtins.print'):
            CHECK.main()
            action.assert_not_called()
        with patch('sys.argv', ['preflight', '--preflight-only']), patch.object(CHECK, 'preflight') as action:
            with self.assertRaises(SystemExit):
                CHECK.main()
            action.assert_not_called()

    def test_actual_wrapper_status_validator_requires_real_events_and_no_pm(self):
        wrapper = (BUILD.MODULE / 'pecm30-md-runtime-test').read_text()
        blocks = re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", wrapper, re.S)
        self.assertGreaterEqual(len(blocks), 3)
        for block in blocks:
            compile(block, 'runtime-heredoc', 'exec')
        actual = next(block for block in blocks if 'CCIF-IRQs-and-AT-verified-PM-not-tested' in block)
        values = {'service_irq': 'Y', 'svc_irq_active': 'Y', 'svc_irq_numbers': '294,295',
                  'svc_irq_events': '3', 'svc_irq_fault': '0', 'svc_irq_empty_events': '0',
                  'svc_pm_fault': '0', 'svc_pm_worker_idle': 'Y', 'svc_pm_preparing': 'N',
                  'svc_pm_suspended': 'N', 'svc_pm_noirq': 'N', 'svc_pm_suspends': '0',
                  'svc_pm_noirq_count': '0', 'svc_pm_resumes': '0'}
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            parameters = directory / 'parameters'
            parameters.mkdir()
            wakeup = directory / 'wakeup'
            result = directory / 'result.json'

            def redirected(value):
                if value == '/sys/module/pecm30_md_loader/parameters':
                    return parameters
                if value == '/sys/devices/platform/pecm30-modem/power/wakeup':
                    return wakeup
                if value == str(result):
                    return result
                raise AssertionError('unexpected access: ' + str(value))

            def run(changes, policy='enabled'):
                for name, value in (values | changes).items():
                    (parameters / name).write_text(value + '\n')
                wakeup.write_text(policy + '\n')
                with patch('pathlib.Path', side_effect=redirected), patch('sys.argv', ['status', str(result)]):
                    exec(compile(actual, 'actual-status-validator', 'exec'), {})

            run({})
            self.assertFalse(json.loads(result.read_text())['suspend_requested'])
            for changes in ({'service_irq': 'N'}, {'svc_irq_active': 'N'}, {'svc_irq_events': '0'},
                            {'svc_irq_numbers': '294,294'}, {'svc_irq_numbers': '0,295'},
                            {'svc_irq_fault': '-110'}, {'svc_pm_fault': '-5'},
                            {'svc_pm_suspended': 'Y'}, {'svc_pm_noirq_count': '1'}):
                with self.assertRaises((SystemExit, ValueError), msg=changes):
                    run(changes)
                for name, value in (values | changes).items():
                    self.assertEqual((parameters / name).read_text().strip(), value)
            with self.assertRaises(SystemExit):
                run({}, policy='disabled')


if __name__ == '__main__':
    unittest.main()
