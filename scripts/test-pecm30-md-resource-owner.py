#!/usr/bin/env python3
"""Exercise the actual persistent owner and verify the candidate delegates rather than leaking refs."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'out/pecm30-md-resource-owner-20261210/module'
SPECIFICATION = importlib.util.spec_from_file_location('owner_extract', ROOT / 'scripts/test-pecm30-md-ccif-irq.py')
EXTRACT = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(EXTRACT)


class OwnerTests(unittest.TestCase):
    def test_actual_owner_fault_positions_generations_and_inherited_references(self):
        with tempfile.TemporaryDirectory(prefix='md-owner-', dir=ROOT / 'out') as directory:
            directory = Path(directory)
            for source, destination in (('mt6853-md-power.h', 'md-power.inc'),
                                        ('mt6853-md-resources.h', 'md-resources.inc'),
                                        ('pecm30-md-resource-api.h', 'owner-api.inc'),
                                        ('pecm30-md-owner-core.h', 'owner-core.inc')):
                text = re.sub(r'^#include .*\n', '', (MODULE / source).read_text(), flags=re.M)
                (directory / destination).write_text(text)
            binary = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), '-I', str(ROOT / 'scripts/tests'),
                            str(ROOT / 'scripts/tests/pecm30-md-resource-owner.c'), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_existing_power_and_resource_helpers_are_copied_without_private_sequence_changes(self):
        for name in ('mt6853-md-power.h', 'mt6853-md-resources.h'):
            self.assertEqual((MODULE / name).read_bytes(),
                             (ROOT / 'linux/drivers/pmdomain/mediatek' / name).read_bytes())

    def test_real_loader_delegates_all_resources_before_any_owned_source_writes(self):
        source = (MODULE / 'pecm30-md-loader.c').read_text()
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'md_loader_init')
        self.assertLess(initializer.index('md1_power_off('), initializer.index('pecm30_md_owner_begin()'))
        self.assertLess(initializer.index('pecm30_md_owner_begin()'), initializer.index('topckgen_before ='))
        self.assertLess(initializer.index('if (power_off_only)'), initializer.index('pecm30_md_owner_begin()'))
        self.assertNotIn('direct infra gate fallback', source)
        for forbidden in ('regulator_get_optional(', 'regulator_enable(', 'regulator_put(',
                          'clk_prepare_enable(', 'of_clk_get_from_provider('):
            self.assertNotIn(forbidden, source)
        for name in ('begin', 'gates', 'top', 'boot_rails', 'vrfdig', 'status'):
            self.assertIn('pecm30_md_owner_' + name + '(', source)
        exit_function = EXTRACT.actual_function(source.replace('__exit ', ''), 'md_loader_exit')
        self.assertEqual(exit_function.count('md_service_stop();'), 1)
        self.assertNotIn('release', exit_function)

    def test_irq_pm_transport_nv_and_firmware_functions_are_unchanged(self):
        original = (ROOT / 'out/pecm30-md-unowned-ims-20261210/module/pecm30-md-loader.c').read_text()
        candidate = (MODULE / 'pecm30-md-loader.c').read_text()
        pattern = r'^static [^\n;{}]*\b([A-Za-z_]\w*)\s*\([^;{}]*\)\n\{'
        names = set(re.findall(pattern, original, re.M))
        self.assertEqual(names, set(re.findall(pattern, candidate, re.M)))
        changed = {name for name in names if EXTRACT.actual_function(original, name) !=
                   EXTRACT.actual_function(candidate, name)}
        self.assertEqual(changed, {'enable_md_clocks', 'enable_top_clock', 'enable_md_boot_rails',
                                   'enable_vrfdig', 'md_loader_init'})

    def test_constructor_only_gets_providers_and_does_not_touch_power_or_clock_enables(self):
        source = (MODULE / 'pecm30-md-resource-owner.c').read_text()
        initializer = EXTRACT.actual_function(source.replace('__init ', ''), 'resource_owner_init')
        for forbidden in ('writel(', 'regmap_write(', 'clk_prepare_enable(', 'regulator_enable(',
                          'regulator_set_voltage(', 'arm_smccc', 'pecm30_owner_begin('):
            self.assertNotIn(forbidden, initializer)
        self.assertLess(initializer.index('target_serial(command_line)'), initializer.index('ioremap('))
        self.assertIn('regulator_is_equal', initializer)
        self.assertIn('clk_is_match', initializer)
        self.assertIn('cache_type = REGCACHE_NONE', initializer)

    def test_module_pin_and_no_dependent_users_are_real_release_gates(self):
        source = (MODULE / 'pecm30-md-resource-owner.c').read_text()
        release = EXTRACT.actual_function(source, 'release_generation')
        self.assertIn('module_refcount(THIS_MODULE) != 1', release)
        self.assertLess(release.index('module_refcount('), release.index('pecm30_owner_release('))
        self.assertIn('readl(regions[3])', release)
        self.assertIn('readl(regions[4])', release)
        self.assertLess(release.index('pecm30_owner_release('), release.index('module_put(THIS_MODULE)'))
        self.assertIn('__module_get(THIS_MODULE)', source)
        self.assertNotIn('arm_smccc', source)
        self.assertNotIn('writel(', source)
        self.assertIn('module_param_cb(release_generation, &release_ops, NULL, 0200)', source)


if __name__ == '__main__':
    unittest.main()
