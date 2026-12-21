#!/usr/bin/env python3
"""Check the pinned board template and actual private-copy policy against invalid inherited RAM."""

import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-scp-template-20261210/module/scp-pwr2.c'


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


BUILD = load('sensor_template_build', ROOT / 'scripts/build-pecm30-scp-sensor-template.py')
OWNERSHIP = load('template_ownership', ROOT / 'scripts/test-pecm30-scp-ownership.py')


class TemplateTests(unittest.TestCase):
    def test_pinned_own_device_bytes_and_reproducible_header(self):
        data = BUILD.template()
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            header = directory / 'template.h'
            BUILD.generate(header)
            encoded = bytes(int(value, 16) for value in re.findall(r'0x([0-9a-f]{2})', header.read_text()))
            self.assertEqual(encoded, data)
            self.assertEqual(header.read_bytes(), (SOURCE.parent / 'pecm30-scp-sensor-config.h').read_bytes())
            invalid = directory / 'invalid.bin'
            invalid.write_bytes(data)
            with self.assertRaises(ValueError):
                BUILD.template(invalid)

    def test_actual_private_copy_keeps_default_fail_closed_and_template_preserves_original(self):
        source = SOURCE.read_text()
        names = ('SCP_SENSOR_CONFIG_BASE', 'SCP_AP_SENSOR_CONFIG_BASE', 'SCP_SENSOR_CONFIG_SIZE',
                 'SCP_SENSOR_GROUP_SIZE', 'SCP_SENSOR_GROUPS', 'SCP_SENSOR_INFO_OFFSET')
        definitions = [re.search(r'^#define ' + name + r'\s+[^\n]+', source, re.M)[0] for name in names]
        functions = [OWNERSHIP.actual_function(source, name) for name in
                     ('sensor_policy_identity', 'scp_build_ap_imu_config', 'scp_apply_ap_imu_policy')]
        harness = (ROOT / 'scripts/tests/pecm30-scp-ownership.c').read_text()
        harness = harness.replace('static bool sensor_policy_ready,', 'static bool use_sensor_template, sensor_template_used;\nstatic bool sensor_policy_ready,')
        harness = harness.replace('#include "actual-constants.inc"', '#include "actual-constants.inc"\n#include "pecm30-scp-sensor-config.h"')
        insertion = '''
    reset();
    use_sensor_template = true;
    memset(original_memory, 0xB7, sizeof(original_memory));
    memcpy(backup, original_memory, sizeof(backup));
    require(scp_apply_ap_imu_policy() == 0 && sensor_policy_ready && sensor_template_used,
            "verified board template tolerates unknown inherited RAM without changing ownership");
    require(!memcmp(original_memory, backup, sizeof(backup)), "invalid original memory remains untouched");
    memcpy(backup, scp_sensor_template_data, SCP_SENSOR_CONFIG_SIZE);
    put_unaligned_le32(0, backup + 4);
    require(!memcmp(private_memory, backup, SCP_SENSOR_CONFIG_SIZE), "only the same private IMU group is disabled");
    use_sensor_template = false;
'''
        harness = harness.replace('    printf("PASS SCP AP-IMU ownership:', insertion + '    printf("PASS SCP AP-IMU ownership:')
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            directory = Path(directory)
            (directory / 'actual-constants.inc').write_text('\n'.join(definitions) + '\n')
            (directory / 'actual-ownership.inc').write_text('\n\n'.join(functions) + '\n')
            (directory / 'harness.c').write_text(harness)
            BUILD.generate(directory / 'pecm30-scp-sensor-config.h')
            executable = directory / 'test'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(directory), str(directory / 'harness.c'), '-o', str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_template_cannot_change_default_policy_or_bypass_serial_and_ap_driver_gates(self):
        source = SOURCE.read_text()
        self.assertIn('static bool use_sensor_template, sensor_template_used;', source)
        initialize = source[source.index('static int __init scp_pwr_init(void)'):]
        self.assertLess(initialize.index('use_sensor_template && !ap_owns_imu'), initialize.index('ioremap('))
        self.assertLess(initialize.index('scp_sensor_policy_preflight()'), initialize.index('ioremap('))
        preflight = OWNERSHIP.actual_function(source, 'scp_sensor_policy_preflight')
        for value in ('sensor_policy_identity(command_line)', 'st_lsm6dsx_spi', '0x11012000', 'no-map'):
            self.assertIn(value, preflight)

    def test_real_wrapper_requires_template_readback_before_modem_release(self):
        source = (SOURCE.parent / 'pecm30-md-runtime-test').read_text()
        begin = source.index('if [ "$cold_scp" = --cold-scp ]; then')
        end = source.index('\ninsmod "$module_path" inspect=1 release=1')
        for ready in ('Y', 'N', None):
            with self.subTest(ready=ready), tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory)
                for name in ('ap_owns_imu', 'sensor_policy_ready'):
                    (directory / name).write_text('Y')
                if ready is not None:
                    (directory / 'sensor_template_used').write_text(ready)
                preamble = (f'set -eu\nevidence_dir="{directory}"\nscp_parameters="{directory}"\n'
                            'imu_policy=--ap-owned-imu\nlogger_mode=\ncold_scp=--cold-scp\n'
                            'module_path=loader\nscp_assets=pack\nscp_tcm=tcm\n'
                            'insmod() { printf "%s\\n" "$*" >> "$evidence_dir/modules"; }\n'
                            'rmmod() { :; }\n')
                result = subprocess.run(['sh', '-c', preamble + source[begin:end] +
                                         '\nprintf allowed > "$evidence_dir/modem-allowed"\n'],
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, ready == 'Y', result.stderr)
                self.assertEqual((directory / 'modem-allowed').exists(), ready == 'Y')
                self.assertIn('ap_owns_imu=1 use_sensor_template=1', (directory / 'modules').read_text())


if __name__ == '__main__':
    unittest.main()
