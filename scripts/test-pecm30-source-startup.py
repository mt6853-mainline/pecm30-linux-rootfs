#!/usr/bin/env python3
"""Exercise managed boot gates, busy observations, physical REQ and the complete binary-preserving package."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


POLICY = load('source_boot_policy_test', ROOT / 'scripts/pecm30-source-policy.py')
BUILD = load('source_boot_package_test', ROOT / 'scripts/build-pecm30-source-startup.py')


def observation():
    evidence = (ROOT / 'artifacts/pecm30-md-recovery-20261210/managed-PM-v1/var/lib/pecm30-creg-state-20261210' /
                ('managed-PM-generation5-v1-' + BOOT_ID) / 'final-health.json')
    actual = json.loads(evidence.read_text())
    driver = {name: actual['parameters'].get(name, '0') for name in POLICY.MD_FIELDS}
    driver.update(resource_generation='5', md_src_lock_en='1', md_src_held='0', md_src_error='0')
    return {'owner': actual['source_owner'], 'MD': driver,
            'modules': {'pecm30_md_resource_owner': 'live', 'pecm30_md_loader': 'live'}}


class PolicyTests(unittest.TestCase):
    def test_default_and_missing_boot_are_hardware_free(self):
        with patch('sys.argv', ['policy']), patch.object(POLICY, 'identity') as identity, patch('builtins.print'):
            POLICY.main()
            identity.assert_not_called()
        for action in ('--startup-health', '--online-idle'):
            with self.subTest(action=action), patch('sys.argv', ['policy', action]), patch.object(POLICY, 'identity') as identity:
                with self.assertRaises(SystemExit):
                    POLICY.main()
                identity.assert_not_called()

    def test_actual_managed_checkpoint_passes_without_zeroing_source_history(self):
        actual = observation()
        POLICY.validate(actual)
        self.assertTrue(POLICY.idle(actual))
        self.assertEqual(actual['owner']['source_requests_on'], '8687')

    def test_busy_startup_does_not_read_REQ_or_require_identical_idle_counters(self):
        busy = observation()
        busy['owner'].update(source_requests_on='4938', source_requests_off='4937', source_pending='Y', source_awake='Y')
        busy['MD']['md_src_held'] = '1'
        read_source = MagicMock()
        with patch.object(POLICY, 'identity', return_value=BOOT_ID):
            accepted = POLICY.observe('startup-health', reader=lambda: busy, read_source=read_source)
        self.assertEqual(accepted['owner'], busy['owner'])
        read_source.assert_not_called()
        self.assertFalse(POLICY.idle(busy))

    def test_wrong_owner_fault_generation_source_policy_and_uncompleted_requests_are_rejected(self):
        for section, field, value in (('owner', 'fault_events', '1'), ('owner', 'refcnt', '3'),
                                       ('owner', 'source_error', '-110'), ('owner', 'rail_enables', '0'),
                                       ('owner', 'source_requests_on', '0'), ('owner', 'source_requests_off', '0'),
                                       ('owner', 'source_users', '4'), ('owner', 'released_generation', '3'),
                                       ('MD', 'resource_generation', '4'), ('MD', 'md_src_lock_en', '0'),
                                       ('MD', 'md_src_error', '-110'), ('MD', 'md_exceptions', '1'),
                                       ('modules', 'pecm30_md_loader', 'coming')):
            changed = observation()
            changed[section][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                POLICY.validate(changed)

    def test_fresh_cold_generation1_and_recovered_generation5_are_both_bound_to_actual_MD(self):
        fresh = observation()
        fresh['owner'].update(generation='1', released_generation='0')
        fresh['MD']['resource_generation'] = '1'
        POLICY.validate(fresh)

    def test_changing_source_snapshot_is_reobserved_without_clock_or_off_retry(self):
        before, after = observation(), observation()
        after['owner'].update(source_requests_on='8688', source_requests_off='8688')
        reader = MagicMock(side_effect=[before, after, after, after])
        read_source = MagicMock(side_effect=[0x51, 0x40])
        with patch.object(POLICY, 'identity', return_value=BOOT_ID), patch.object(POLICY.time, 'sleep'):
            accepted = POLICY.observe('online-idle', reader=reader, read_source=read_source)
        self.assertEqual(accepted['SPM_source'], 0x40)
        self.assertEqual(reader.call_count, 4)

    def test_physical_REQ_asserted_under_unchanged_idle_owner_is_not_accepted_or_cleared(self):
        actual = observation()
        with patch.object(POLICY, 'identity', return_value=BOOT_ID), self.assertRaisesRegex(ValueError, 'physical source REQ'):
            POLICY.observe('online-idle', reader=lambda: actual, read_source=lambda: 0x51)

    def test_busy_online_timeout_is_not_reclassified_as_success(self):
        busy = observation()
        busy['owner']['source_pending'] = 'Y'
        with patch.object(POLICY, 'identity', return_value=BOOT_ID), \
                patch.object(POLICY.time, 'monotonic', side_effect=[0, 9]), self.assertRaises(TimeoutError):
            POLICY.observe('online-idle', reader=lambda: busy)


class PackageTests(unittest.TestCase):
    def test_actual_generated_shell_command_passes_only_the_reviewed_policy_arguments(self):
        runtime = BUILD.runtime_source((BUILD.BASELINE / 'bundle/assets/pecm30-md-runtime-test').read_text())
        command = next(line for line in runtime.splitlines() if line.startswith('python3 "$scp_assets/pecm30-source-policy.py"'))
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            stub = directory / 'python3'
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$capture"\n')
            stub.chmod(0o700)
            capture = directory / 'arguments'
            environment = {**os.environ, 'PATH': str(directory) + ':' + os.environ['PATH'],
                           'capture': str(capture), 'scp_assets': '/reviewed-assets', 'evidence_dir': str(directory)}
            subprocess.run(['sh', '-c', command], env=environment, check=True)
            arguments = capture.read_text().splitlines()
            self.assertEqual(arguments[:3], ['/reviewed-assets/pecm30-source-policy.py', '--startup-health', '--expect-boot-id'])
            self.assertEqual(len(arguments), 4)
            self.assertNotIn('+', arguments)
            self.assertEqual(arguments[3], Path('/proc/sys/kernel/random/boot_id').read_text().strip())

    def test_complete_package_keeps_every_binary_and_installed_file_and_does_not_mutate_predecessor(self):
        baseline = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        previous = BUILD.digest(BUILD.BASELINE / 'bundle/bundle.json')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            BUILD.validate_delta(baseline, candidate)
            self.assertEqual(candidate['installed_files'], baseline['installed_files'])
            for name, expected in baseline['files'].items():
                if name.endswith(('.ko', '.bin')):
                    self.assertEqual(candidate['files'][name], expected)
            pins = json.loads((output / 'bundle/assets/pins.json').read_text())
            for name, expected in candidate['files'].items():
                self.assertEqual(BUILD.digest(output / 'bundle' / name), expected)
                if name.startswith('assets/') and name != 'assets/pins.json':
                    self.assertEqual(pins[Path(name).name], expected)
            runtime = (output / 'bundle/assets/pecm30-md-runtime-test').read_text()
            self.assertEqual(runtime.count('md_src_lock_en=1'), 1)
            self.assertIn('--startup-health', runtime)
            self.assertIn('power_off_only=1', runtime)
            self.assertIn('source_requests_on source_requests_off; do', runtime)
            subprocess.run(['sh', '-n'], input=runtime, text=True, check=True)
            stage = load('new_managed_stage_test', output / 'bundle/assets/pecm30-md-stage-start.py')
            radio = load('new_managed_radio_test', output / 'bundle/pecm30-radio-boot.py')
            self.assertIn('pecm30-source-policy.py', stage.FILES)
            self.assertIn('pecm30-source-policy.py', radio.ASSET_NAMES)
            with patch.object(stage.SOURCE_POLICY, 'observe', return_value={'owner': {'source_requests_on': '8687'}}) as observe:
                self.assertEqual(stage.resource_owner_status(), {'source_requests_on': '8687'})
                observe.assert_called_once_with('startup-health')
                stage.resource_owner_status('online-idle')
                observe.assert_called_with('online-idle')
            self.assertIn("resource_owner_status('online-idle')", (output / 'bundle/pecm30-radio-boot.py').read_text())
            with self.assertRaises(FileExistsError):
                BUILD.build(output)
        self.assertEqual(BUILD.digest(BUILD.BASELINE / 'bundle/bundle.json'), previous)

    def test_plugin_or_other_policy_change_is_not_a_source_only_boot_delta(self):
        baseline = json.loads((BUILD.BASELINE / 'bundle/bundle.json').read_text())
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            candidate = json.loads((output / 'bundle/bundle.json').read_text())
            candidate['installed_files']['/usr/lib/ModemManager/libmm-plugin-pecm30.so'] = 'wrong'
            with self.assertRaisesRegex(ValueError, 'installed software'):
                BUILD.validate_delta(baseline, candidate)

    def test_candidate_bundle_verifies_its_new_inventory_and_actual_module_dependencies(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            output = BUILD.build(Path(directory) / 'candidate')
            radio = load('source_managed_verify_test', output / 'bundle/pecm30-radio-boot.py')
            with patch.object(radio, 'protected'), patch.object(radio.os, 'uname', return_value=SimpleNamespace(
                    release='7.3.0-00055-g3eb8974ab7f6-dirty')):
                manifest = radio.verify_bundle(output / 'bundle', installed_root=output / 'install')
                self.assertEqual(manifest['md_source_clock_policy'], POLICY.POLICY)


if __name__ == '__main__':
    unittest.main()
