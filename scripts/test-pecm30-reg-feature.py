#!/usr/bin/env python3
"""Validate source-gated native feature queries without sending any notification setter."""

import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-modemmanager-reg-feature-20261210'
BASELINE = ROOT / 'out/pecm30-modemmanager-ecreg-query-20261210'


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('reg_feature_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('reg_feature_builder', 'scripts/build-pecm30-reg-feature.py')
FIXTURE.UPGRADE = load('reg_feature_updater', 'scripts/upgrade-pecm30-reg-feature.py')


class PackageTests(FIXTURE.PackageTests):
    def test_neither_registration_nor_only_one_query_is_enough(self):
        for journal in ('registered', 'native feature REG_REPORT_MODE version 5 on network DLCI3; no notification settings changed'):
            utility = MagicMock()
            utility.command.side_effect = ['123', journal]
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
                with self.assertRaises(ValueError):
                    FIXTURE.UPGRADE.require_query_readback(MagicMock(), FIXTURE.PACKAGE, utility, Path(directory))

    def test_actual_capability_and_original_mode_are_recorded_without_claiming_policy_changes(self):
        utility, core = MagicMock(), MagicMock()
        utility.command.side_effect = ['123',
            'native feature REG_REPORT_MODE version 5 on network DLCI3; no notification settings changed\n'
            'native EREG query mode 0 on network DLCI3; no notification settings changed']
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            FIXTURE.UPGRADE.require_query_readback(core, FIXTURE.PACKAGE, utility, Path(directory))
        self.assertEqual(core.save.call_args.args[1]['REG_REPORT_MODE_version'], 5)
        self.assertEqual(core.save.call_args.args[1]['native_EREG_mode'], 0)
        self.assertFalse(core.save.call_args.args[1]['notification_settings_changed'])


class RuntimeTests(unittest.TestCase):
    def test_only_the_query_hook_changes(self):
        candidate = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        baseline = (BASELINE / 'mm-plugin-pecm30.c').read_text()
        marker = 'typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;'
        start, previous_start = candidate.index(marker), baseline.index(marker)
        end = candidate.index('static void\niface_3gpp_init (', start)
        previous_end = baseline.index('static void\niface_3gpp_init (', previous_start)
        self.assertEqual(candidate[:start] + candidate[end:], baseline[:previous_start] + baseline[previous_end:])
        for path in CANDIDATE.glob('*.[ch]'):
            if path.name != 'mm-plugin-pecm30.c':
                self.assertEqual(path.read_bytes(), (BASELINE / path.name).read_bytes())
        for setter in ('"+EREG=', '"+ECREG=', '"+CREG=', '"+CEREG=', '"+CGREG='):
            self.assertNotIn(setter, candidate[start:end])

    def test_actual_query_callbacks_parse_only_one_unambiguous_feature(self):
        source = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        start = source.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
        end = source.index('static void\niface_3gpp_init (', start)
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='reg-feature-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'ecreg-actual.inc').write_text(source[start:end])
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-reg-feature-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
