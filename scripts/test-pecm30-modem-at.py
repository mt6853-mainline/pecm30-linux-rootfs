#!/usr/bin/env python3
"""Check AT framing and identity guards without contacting hardware."""

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import select
import termios
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("pecm30_at", Path(__file__).with_name("pecm30-modem-at.py"))
AT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AT)


class ATTests(unittest.TestCase):
    def test_main_locks_and_configures_before_reading_or_writing(self):
        steps = mock.Mock()
        with mock.patch("sys.argv", ["pecm30-modem-at.py", "--device=/dev/gsmtty59", "AT"]), \
                mock.patch.object(AT.Path, "read_text", side_effect=[
                    "androidboot.serialno=PECM30TEST000001", "Y", "0"]), \
                mock.patch.object(AT.os, "open", return_value=9) as open_port, \
                mock.patch.object(AT.os, "close") as close_port, \
                mock.patch.object(AT.fcntl, "flock") as lock_port, \
                mock.patch.object(AT, "configure_at_port") as configure, \
                mock.patch.object(AT, "read_available", return_value=b"") as read_pending, \
                mock.patch.object(AT, "report_command", return_value=(b"OK\r\n", "OK")) as report:
            steps.attach_mock(lock_port, "lock")
            steps.attach_mock(configure, "configure")
            steps.attach_mock(read_pending, "pending")
            steps.attach_mock(report, "command")
            self.assertEqual(AT.main(), 0)
            self.assertEqual(steps.mock_calls, [
                mock.call.lock(9, AT.fcntl.LOCK_EX | AT.fcntl.LOCK_NB),
                mock.call.configure(9), mock.call.pending(9),
                mock.call.command(9, "AT", 8, False)])
            self.assertTrue(open_port.call_args.args[1] & os.O_NOCTTY)
            close_port.assert_called_once_with(9)

    def test_busy_port_is_not_reconfigured(self):
        with mock.patch("sys.argv", ["pecm30-modem-at.py", "AT"]), \
                mock.patch.object(AT.Path, "read_text", side_effect=[
                    "androidboot.serialno=PECM30TEST000001", "Y", "0"]), \
                mock.patch.object(AT.os, "open", return_value=9), \
                mock.patch.object(AT.os, "close") as close_port, \
                mock.patch.object(AT.fcntl, "flock", side_effect=BlockingIOError("busy")), \
                mock.patch.object(AT, "configure_at_port") as configure, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as failure:
                AT.main()
            self.assertEqual(failure.exception.code, 1)
            configure.assert_not_called()
            close_port.assert_called_once_with(9)

    def test_non_tty_character_device_does_not_use_termios(self):
        with mock.patch.object(AT.os, "isatty", return_value=False), \
                mock.patch.object(AT.tty, "setraw") as set_raw:
            AT.configure_at_port(9)
            set_raw.assert_not_called()

    def test_tty_configuration_preserves_pending_notification(self):
        master, slave = os.openpty()
        try:
            os.write(master, b"pending notification\n")
            self.assertTrue(select.select([slave], [], [], 1)[0])
            AT.configure_at_port(slave)
            self.assertTrue(select.select([slave], [], [], 1)[0])
            self.assertEqual(os.read(slave, 1024), b"pending notification\n")
            settings = termios.tcgetattr(slave)
            self.assertFalse(settings[3] & (termios.ECHO | termios.ICANON | termios.ISIG))
            self.assertFalse(settings[0] & termios.ICRNL)
            self.assertFalse(settings[1] & termios.OPOST)
        finally:
            os.close(slave)
            os.close(master)

    def test_tty_does_not_translate_at_bytes_or_echo_modem_responses(self):
        master, slave = os.openpty()
        try:
            AT.configure_at_port(slave)
            os.write(slave, b"AT\r\n")
            self.assertTrue(select.select([master], [], [], 1)[0])
            self.assertEqual(os.read(master, 1024), b"AT\r\n")
            response = b"\r\n+CEREG: 3,1\r\n\r\nOK\r\n"
            os.write(master, response)
            self.assertTrue(select.select([slave], [], [], 1)[0])
            self.assertEqual(os.read(slave, 1024), response)
            self.assertFalse(select.select([master], [], [], 0.05)[0])
        finally:
            os.close(slave)
            os.close(master)

    def test_target_identity(self):
        AT.verify_identity("console=tty0 androidboot.serialno=PECM30TEST000001")
        AT.verify_identity("oplusboot.serialno=PECM30TEST000001 console=tty0")
        for command_line in ("", "androidboot.serialno=unrelated",
                             "androidboot.serialno=PECM30TEST000001-extra",
                             "androidboot.serialno=PECM30TEST000001 oplusboot.serialno=unrelated"):
            with self.assertRaises(ValueError):
                AT.verify_identity(command_line)

    def test_fragmented_terminal(self):
        response = b'\r\n+CPIN: READY\r\n\r\nOK\r\n'
        for length in range(len(response) - 1):
            self.assertIsNone(AT.terminal_result(response[:length]))
        self.assertEqual(AT.terminal_result(response), "OK")

    def test_urc_and_echo_are_not_completion(self):
        self.assertIsNone(AT.terminal_result(b'AT+CPIN?\r\n+ESIMAPP: 1, 0, "460", "00"\r\n'))
        self.assertIsNone(AT.terminal_result(b'\r\n+MESSAGE: "OK"\r\n'))
        self.assertEqual(AT.terminal_result(b'\r\n+CME ERROR: SIM busy\r\n'), "+CME ERROR: SIM busy")

    def test_receive_buffer_is_bounded_even_without_terminal(self):
        with mock.patch.object(AT.select, "select", return_value=([9], [], [])), \
                mock.patch.object(AT.os, "read", return_value=b"x" * 16384) as read:
            with self.assertRaisesRegex(ValueError, "bounded receive buffer"):
                AT.read_available(9)
            self.assertEqual(read.call_count, 3)

    def test_transact_passes_remaining_receive_budget(self):
        with mock.patch.object(AT.os, "write", return_value=4), \
                mock.patch.object(AT.time, "monotonic", side_effect=[0, 0, 0, 1, 1]), \
                mock.patch.object(AT.select, "select", return_value=([9], [], [])), \
                mock.patch.object(AT, "read_available", side_effect=[b"x" * 32760, ValueError("bounded")]) as read:
            with self.assertRaisesRegex(ValueError, "bounded"):
                AT.transact(9, "AT", 900)
            self.assertEqual(read.call_args_list, [mock.call(9, 32768), mock.call(9, 8)])

    def test_slow_reply_keeps_health_checks_and_original_deadline(self):
        health = mock.Mock()
        with mock.patch.object(AT.os, "write", return_value=4) as write, \
                mock.patch.object(AT.time, "monotonic", side_effect=[0, 0, 0, 100, 100]), \
                mock.patch.object(AT.select, "select", side_effect=[([], [], []), ([9], [], [])]), \
                mock.patch.object(AT, "read_available", return_value=b"OK\r\n"):
            self.assertEqual(AT.transact(9, "AT", 900, health), (b"OK\r\n", "OK"))
            self.assertEqual(health.call_count, 2)
            write.assert_called_once_with(9, b"AT\r\n")

    def test_health_check_crossing_deadline_does_not_pass_negative_timeout(self):
        health = mock.Mock()
        with mock.patch.object(AT.os, "write", return_value=4), \
                mock.patch.object(AT.time, "monotonic", side_effect=[0, 899.9, 900.1]), \
                mock.patch.object(AT.select, "select") as select_ready:
            self.assertEqual(AT.transact(9, "AT", 900, health), (b"", None))
            health.assert_called_once_with()
            select_ready.assert_not_called()

    def test_health_failure_stops_wait_without_another_write(self):
        with mock.patch.object(AT.os, "write", return_value=4) as write, \
                mock.patch.object(AT.select, "select") as select_ready:
            with self.assertRaisesRegex(ValueError, "DMA stopped"):
                AT.transact(9, "AT", 900, mock.Mock(side_effect=ValueError("DMA stopped")))
            write.assert_called_once()
            select_ready.assert_not_called()

    def test_identifiers_are_redacted(self):
        response = b'+CIMI: 123456789012345\r\n+CCID: 12345678901234567890\r\nOK\r\n'
        self.assertNotIn("123456789012345", AT.printable(response))
        self.assertIn("OK", AT.printable(response))
        self.assertIn("123456789012345", AT.printable(response, raw=True))

    def test_registration_query_not_urc(self):
        self.assertIsNone(AT.registration_state(b'+CEREG: 1,"580032","12345",11\r\n'))
        self.assertIsNone(AT.registration_state(b'+CEREG: 1\r\n'))
        self.assertEqual(AT.registration_state(b'+CEREG: 3,1,"580032","12345",11,0,0\r\n'), 1)
        self.assertEqual(AT.registration_state(b'+CEREG: 2,5\r\n'), 5)

    def test_sim_snapshot_requires_all_states(self):
        responses = {"AT+CPIN?": b'\r\n+CPIN: READY\r\nOK\r\n',
                     "AT+CEREG?": b'\r\n+CEREG: 3,1,"580032","12345",11,0,0\r\nOK\r\n',
                     "AT+CGATT?": b'\r\n+CGATT: 1\r\nOK\r\n'}
        self.assertEqual(AT.sim_snapshot(responses),
                         {"sim_ready": True, "registration": 1, "attached": True})
        responses["AT+CPIN?"] = b'\r\n+CME ERROR: SIM busy\r\n'
        responses["AT+CGATT?"] = b'\r\n+CGATT: 10\r\nOK\r\n'
        self.assertEqual(AT.sim_snapshot(responses),
                         {"sim_ready": False, "registration": 1, "attached": False})

    def test_wait_registered_success_and_pin_guard(self):
        for pin_state in (b'READY', b'SIM PIN'):
            replies = [(b'\r\n+CPIN: ' + pin_state + b'\r\n', "OK"),
                       (b'\r\n+CEREG: 3,1\r\n', "OK"),
                       (b'\r\n+CGATT: 1\r\n', "OK")]
            with mock.patch.object(AT, "report_command", side_effect=replies) as report:
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    if pin_state == b'READY':
                        AT.wait_registered(0, 1, 2, False)
                        self.assertIn('"registered": true', output.getvalue())
                    else:
                        with self.assertRaisesRegex(ValueError, "manual PIN/PUK"):
                            AT.wait_registered(0, 1, 2, False)
                self.assertEqual(report.call_count, 3)

    def test_wait_registered_stops_on_at_timeout(self):
        with mock.patch.object(AT, "report_command", side_effect=TimeoutError("AT timeout")) as report:
            with self.assertRaises(TimeoutError):
                AT.wait_registered(0, 1, 2, False)
            report.assert_called_once()


if __name__ == "__main__":
    unittest.main()
