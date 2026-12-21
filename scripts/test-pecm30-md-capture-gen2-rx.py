#!/usr/bin/env python3
"""Check the passive trace's offline default, bounded lifetime and restoration gates."""

import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/pecm30-md-capture-gen2-rx.sh'


class TraceTests(unittest.TestCase):
    def test_EREG_filter_trace_is_passive_and_covers_one_normal_poll_interval(self):
        source = ROOT / 'scripts/pecm30-md-capture-ereg-filter-rx.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['commands_sent'])
        self.assertIn('sleep 35', source.read_text())
        self.assertIn('--on-active=90s', source.read_text())

    def test_ECREG_query_and_filter_traces_are_passive_and_have_bounded_cleanup(self):
        for filename in ('pecm30-md-capture-ecreg-query-rx.sh', 'pecm30-md-capture-ecreg-filter-rx.sh'):
            source = ROOT / 'scripts' / filename
            with self.subTest(filename=filename):
                subprocess.run(['bash', '-n', str(source)], check=True)
                result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
                self.assertFalse(result['hardware_access'])
                self.assertFalse(result['commands_sent'])
                self.assertIn('--on-active=90s', source.read_text())
                self.assertIn('sleep 25', source.read_text())
                self.assertNotIn('/sys/power/state', source.read_text())

    def test_native_policy_trace_has_offline_default_and_bounded_restoration(self):
        source = ROOT / 'scripts/pecm30-md-capture-creg-native-rx.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['commands_sent'])
        self.assertIn('--on-active=90s', source.read_text())
        self.assertIn('sleep 25', source.read_text())

    def test_vendor_mode3_trace_is_passive_and_has_independent_restoration(self):
        source = ROOT / 'scripts/pecm30-md-capture-creg-vendor-rx.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['commands_sent'])
        self.assertIn('--on-active=90s', source.read_text())
        self.assertIn('sleep 25', source.read_text())

    def test_initialization_trace_restarts_only_MM_and_keeps_a_bounded_restore(self):
        source = ROOT / 'scripts/pecm30-md-capture-creg-init.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertIn('timeout 35 systemctl restart ModemManager.service', source.read_text())
        self.assertIn('--on-active=90s', source.read_text())
        for forbidden in ('insmod', 'rmmod', '/sys/power/state'):
            self.assertNotIn(forbidden, source.read_text())

    def test_state_only_profile_trace_has_same_offline_default_and_bounded_restoration(self):
        source = ROOT / 'scripts/pecm30-md-capture-creg-state-rx.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertIn('--on-active=90s', source.read_text())
        self.assertIn('sleep 25', source.read_text())

    def test_network_profile_trace_remains_passive_and_bounded(self):
        source = ROOT / 'scripts/pecm30-md-capture-creg-network-rx.sh'
        subprocess.run(['bash', '-n', str(source)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(source)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['commands_sent'])
        self.assertIn('--on-active=90s', source.read_text())
        self.assertIn('sleep 25', source.read_text())

    def test_shell_syntax_and_offline_default(self):
        subprocess.run(['bash', '-n', str(SOURCE)], check=True)
        result = json.loads(subprocess.check_output(['bash', str(SOURCE)], text=True))
        self.assertFalse(result['hardware_access'])
        self.assertFalse(result['commands_sent'])
        self.assertFalse(result['sleep_requested'])

    def test_trace_has_independent_timer_and_no_modem_control_or_real_sleep(self):
        source = SOURCE.read_text()
        self.assertIn('--on-active=90s', source)
        self.assertIn('sleep 25', source)
        self.assertLess(source.index('systemd-run --unit='), source.index('printf \'1\\n\' > "$PARAMETER"'))
        self.assertIn('trap finish_capture EXIT', source)
        self.assertIn('resource_generation")" = 2', source)
        for forbidden in ('/sys/power/state', 'mmcli', 'insmod', 'rmmod', '/dev/gsmtty', 'at_auto_ok'):
            self.assertNotIn(forbidden, source)


if __name__ == '__main__':
    unittest.main()
