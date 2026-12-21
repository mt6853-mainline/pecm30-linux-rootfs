#!/usr/bin/env python3
"""Validate the native read-only ECREG hook, strict query proof, package delta and offline default."""

import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'out/pecm30-modemmanager-ecreg-query-20261210'
BASELINE = ROOT / 'out/pecm30-modemmanager-creg-diagnostic-20261210'


def load(name, filename):
    specification = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


FIXTURE = load('ecreg_query_package_fixture', 'scripts/test-pecm30-creg-state-package.py')
FIXTURE.PACKAGE = load('ecreg_query_builder', 'scripts/build-pecm30-ecreg-query.py')
FIXTURE.UPGRADE = load('ecreg_query_updater', 'scripts/upgrade-pecm30-ecreg-query.py')


class PackageTests(FIXTURE.PackageTests):
    def test_query_proof_is_required_and_ambiguous_modes_are_rejected(self):
        messages = ['registered but no ECREG readback',
                    'native ECREG query mode 0 on network DLCI3; no notification settings changed\n'
                    'native ECREG query mode 1 on network DLCI3; no notification settings changed']
        for message in messages:
            utility = MagicMock()
            utility.command.side_effect = ['123', message]
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory, \
                    patch.object(FIXTURE.UPGRADE.time, 'monotonic', side_effect=[0, 6]):
                with self.assertRaises(ValueError):
                    FIXTURE.UPGRADE.require_query_readback(MagicMock(), FIXTURE.PACKAGE, utility, Path(directory))

    def test_query_mode_is_saved_without_claiming_settings_were_changed(self):
        def save(path, value):
            with path.open('x') as output:
                json.dump(value, output)

        for mode in (0, 1):
            utility = MagicMock()
            utility.command.side_effect = ['123', f'native ECREG query mode {mode} on network DLCI3; no notification settings changed']
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                evidence = directory / ('upgrade-' + FIXTURE.UPGRADE.BOOT_ID)
                evidence.mkdir()
                FIXTURE.UPGRADE.require_query_readback(SimpleNamespace(save=save), FIXTURE.PACKAGE, utility, directory)
                value = json.loads((evidence / 'ECREG-query-observed.json').read_text())
                self.assertEqual(value['native_ECREG_mode'], mode)
                self.assertFalse(value['notification_settings_changed'])


class RuntimeTests(unittest.TestCase):
    def test_only_the_CS_hook_changes_and_it_never_sends_a_setter(self):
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
        actual = candidate[start:end]
        self.assertIn('"+ECREG?"', actual)
        for setter in ('"+CREG=', '"+ECREG=', '"+EREG=', '"+CEREG=', '"+CGREG=', 'open (', 'write ('):
            self.assertNotIn(setter, actual)

    def test_actual_asynchronous_query_callbacks(self):
        source = (CANDIDATE / 'mm-plugin-pecm30.c').read_text()
        start = source.index('typedef struct {\n    MMPortSerialAt *network;\n    gboolean cs_supported;')
        end = source.index('static void\niface_3gpp_init (', start)
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='ecreg-query-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'ecreg-actual.inc').write_text(source[start:end])
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(ROOT / 'scripts/tests/pecm30-ecreg-query-runtime.c'),
                            '-o', str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()
