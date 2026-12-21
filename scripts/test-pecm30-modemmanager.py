#!/usr/bin/env python3
"""Validate PECM30 registration and guarded native bearer integration."""

from pathlib import Path
import shlex
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "out/pecm30-modemmanager"


class ModemManagerTests(unittest.TestCase):
    def test_registration_parser(self):
        flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "glib-2.0"], text=True))
        binary = OUTPUT / "test-registration"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-I", str(OUTPUT),
                        str(ROOT / "scripts/tests/pecm30-modemmanager.c"),
                        "-o", str(binary), *flags], check=True)
        subprocess.run([str(binary)], check=True)

    def test_control_plane_does_not_activate_data(self):
        source = (OUTPUT / "mm-plugin-pecm30.c").read_text()
        start = source.index("create_bearer (MMIfaceModem")
        end = source.index("static MMBaseBearer *", start)
        self.assertIn("mm_bearer_pecm30_new", source[start:end])
        self.assertNotIn("mm_base_modem_at_command", source[start:end])
        for forbidden in ("+CGACT=", "+CGDATA=", "+EAPNACT=", "ttyCMIPC", "+EFUN=", "+CMGS=", '"ATD'):
            self.assertNotIn(forbidden, source)

    def test_radio_control_uses_dedicated_ports_and_verified_order(self):
        source = (OUTPUT / "mm-radio-pecm30.c").read_text()
        self.assertIn('"gsmtty3", "gsmtty59"', source)
        self.assertIn('MM_PORT_SERIAL_AT_INIT_SEQUENCE_ENABLED, FALSE', source)
        self.assertIn('iface->load_current_modes = load_current_modes', source)
        self.assertIn('iface->set_current_modes = set_current_modes', source)
        self.assertIn('iface->load_signal_quality = load_signal_quality', source)
        self.assertIn('ports->changing = TRUE', source)
        self.assertIn('ports->changing = FALSE', source)
        self.assertIn('"+E5GOPT?", 5, (GAsyncReadyCallback) nr_option_ready', source)
        self.assertIn('"+EOPS=0", 60, (GAsyncReadyCallback) automatic_selection_ready', source)
        self.assertIn('"+ERAT=%u,0"', source)
        self.assertIn('"+ERAT?", 5, (GAsyncReadyCallback) mode_readback_ready', source)
        self.assertIn('g_file_test ("/sys/module/pecm30_dpmaif"', source)
        self.assertIn('"+CESQ", 5', source)
        self.assertIn('MM_RSRP_TO_QUALITY (rsrp)', source)
        for forbidden in ('+E5GOPT=', '+CGACT=', '+CGDATA=', '+CMGS=', '+EFUN=', '+CFUN=',
                          '"+CSQ"', 'systemctl', 'rmmod', 'arm_smccc'):
            self.assertNotIn(forbidden, source)

    def test_native_registration_refresh_is_bounded_and_released(self):
        source = (OUTPUT / "mm-plugin-pecm30.c").read_text()
        self.assertIn('MMPortSerialAt *network = pecm30_radio_peek_network', source)
        self.assertIn('g_timeout_add_seconds (30,', source)
        self.assertIn('!self->registration_poll_pending', source)
        self.assertIn('self->registration_poll_pending = TRUE', source)
        self.assertIn('self->registration_poll_pending = FALSE', source)
        self.assertIn('g_source_remove (self->registration_poll_source)', source)
        self.assertIn('mm_iface_modem_3gpp_run_registration_checks_finish', source)

    def test_automatic_registration_uses_vendor_network_port_and_cancellation(self):
        source = (OUTPUT / 'mm-radio-pecm30.c').read_text()
        registration = source[source.index('register_in_network (MMIfaceModem3gpp'):source.index('typedef struct {\n    gboolean mutating;')]
        self.assertIn('g_task_return_error_if_cancelled (task)', registration)
        self.assertIn('operator_id && operator_id[0]', registration)
        self.assertIn('"/sys/class/net/ccmni0"', registration)
        self.assertIn('MM_IFACE_PORT_AT (ports->network)', registration)
        self.assertIn('"+EOPS=0", 60, FALSE, FALSE, cancellable', registration)
        self.assertIn('iface->register_in_network = register_in_network', registration)
        self.assertIn('ports->changing = TRUE', registration)
        self.assertNotIn('+COPS=', registration)
        plugin = (OUTPUT / 'mm-plugin-pecm30.c').read_text()
        self.assertIn('pecm30_radio_3gpp_iface_init (iface)', plugin)


if __name__ == "__main__":
    unittest.main()
