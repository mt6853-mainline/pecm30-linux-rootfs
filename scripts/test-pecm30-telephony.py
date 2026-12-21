#!/usr/bin/env python3
"""Offline checks of the actual telephony implementations; no device or network access."""

from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "out/pecm30-modemmanager"
PLUGIN = OUTPUT / "mm-plugin-pecm30.c"


def function_source(source, name):
    signature = re.search(rf"\n{name} \(", source)
    if signature is None:
        raise ValueError(f"missing actual function {name}")
    start = source.rfind("\nstatic ", 0, signature.start()) + 1
    opening = source.index("\n{", signature.end()) + 1
    lexical = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*.*?\*/',
                     lambda match: " " * len(match[0]), source, flags=re.S)
    depth = 0
    for position in range(opening, len(source)):
        if lexical[position] == "{":
            depth += 1
        elif lexical[position] == "}":
            depth -= 1
            if depth == 0:
                return source[start:position + 1]
    raise ValueError(f"unclosed actual function {name}")


class TelephonyTests(unittest.TestCase):
    def test_actual_direct_receive_lifecycles(self):
        source = (OUTPUT / "mm-sms-receive-pecm30.c").read_text()
        source = re.sub(r"^#include[^\n]*\n", "", source, flags=re.M)
        flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "mm-glib", "gio-2.0"], text=True))
        with tempfile.TemporaryDirectory(prefix="receive-offline-", dir=OUTPUT) as temporary:
            generated = Path(temporary) / "receive-actual.inc"
            generated.write_text(source)
            binary = OUTPUT / "test-sms-receive-runtime"
            subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", str(OUTPUT), "-I", temporary,
                            str(ROOT / "scripts/tests/pecm30-sms-receive-runtime.c"),
                            "-o", str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)

    def test_actual_sms_voice_and_relay_lifecycles(self):
        source = PLUGIN.read_text()
        sms = (OUTPUT / "mm-sms-pecm30.c").read_text()
        sms = re.sub(r"^#include[^\n]*\n", "", sms, flags=re.M)
        native = function_source(source, "setup_native_urc_port")
        pattern = re.search(r"regex = g_regex_new \(\s*(.*?)\s*,\s*G_REGEX_RAW", native, re.S).group(1)
        pattern = " ".join(pattern.splitlines())
        actual = "\n".join(function_source(source, name) for name in
                           ("messaging_storage_ready", "messaging_storage_probe",
                            "voice_support_ready", "voice_check_support", "create_call", "voice_events_ready",
                            "voice_enable_events", "voice_disable_events", "relay_unsolicited"))
        flags = shlex.split(subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "mm-glib", "gio-2.0"], text=True))
        with tempfile.TemporaryDirectory(prefix="telephony-offline-", dir=OUTPUT) as temporary:
            generated = Path(temporary) / "telephony-actual.inc"
            generated.write_text(sms + f"\n#define PECM30_RELAY_PATTERN {pattern}\n" + actual)
            binary = OUTPUT / "test-telephony-runtime"
            subprocess.run(["cc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", str(OUTPUT), "-I", temporary,
                            str(ROOT / "scripts/tests/pecm30-telephony-runtime.c"),
                            "-o", str(binary), *flags], check=True)
            subprocess.run([str(binary)], check=True)

    def test_sms_reuses_mm_pdu_and_explicit_user_operations(self):
        source = (OUTPUT / "mm-sms-pecm30.c").read_text()
        self.assertIn("mm_sms_part_3gpp_get_submit_pdu", source)
        self.assertIn("mm_sms_part_set_message_reference", source)
        self.assertIn("mm_broadband_modem_lock_sms_storages", source)
        self.assertIn("g_hash_table_contains (self->sent_parts, part)", source)
        self.assertNotIn("system (", source)
        self.assertNotIn("/dev/", source)
        self.assertNotIn("g_timeout_add", source)
        self.assertNotIn("+CMSS", source)

    def test_submission_uses_original_sms_port_without_data_fallback(self):
        source = (OUTPUT / "mm-sms-pecm30.c").read_text()
        operation = function_source(source, "sms_operation")
        self.assertIn('mm_base_modem_peek_port (context->modem, "gsmtty5")', operation)
        self.assertIn("no data-port fallback", operation)
        self.assertIn("if (store)\n        context->port = mm_base_modem_get_best_at_port", operation)

    def test_initialization_cannot_submit_or_hang_up(self):
        source = PLUGIN.read_text()
        for name in ("initialization_started", "voice_check_support", "setup_ports", "setup_native_urc_port"):
            body = function_source(source, name)
            for forbidden in ('"H"', '"ATH"', '"ATD', "+CMGS=", "+CMGW=", "+CHUP", "+CNMA"):
                self.assertNotIn(forbidden, body)
        support = function_source(source, "messaging_check_support")
        self.assertIn("parent_messaging_iface->check_support", support)
        self.assertNotIn("g_task_return_boolean (task, TRUE)", support)
        self.assertIn('"+CLCC=?"', function_source(source, "voice_check_support"))
        enable = function_source(source, "voice_enable_events")
        self.assertIn('"+ECPI=4294967295"', enable)
        for forbidden in ("+CLIP=", "+CRC=", "+CCWA=", "+CGACT=", "+EAPNACT="):
            self.assertNotIn(forbidden, enable)

    def test_urc_only_channel_is_readable_but_never_commanded(self):
        source = PLUGIN.read_text()
        body = function_source(source, "setup_native_urc_port")
        self.assertIn('"gsmtty44"', body)
        self.assertIn('"gsmtty2"', body)
        self.assertIn('"gsmtty5"', body)
        self.assertIn("&self->sms_port", body)
        self.assertIn("MM_PORT_SERIAL_AT_INIT_SEQUENCE_ENABLED, FALSE", body)
        self.assertIn("mm_port_serial_open", body)
        self.assertNotIn("mm_base_modem_at_command", body)
        self.assertIn("serial->parse_unsolicited", function_source(source, "relay_unsolicited"))
        self.assertNotIn("mm_base_modem_at_command", function_source(source, "relay_unsolicited"))
        cleanup = function_source(source, "dispose")
        self.assertIn("mm_port_serial_close (MM_PORT_SERIAL (self->sms_port))", cleanup)
        self.assertIn("g_clear_object (&self->sms_port)", cleanup)

    def test_boot_mux_holds_original_general_notification_channel(self):
        source = (ROOT / "scripts/pecm30-gsm-mux.py").read_text()
        self.assertIn("for channel in (1, 2, 3, 5, 59, 45, 44):", source)
        self.assertIn('"gsmtty1", "gsmtty2", "gsmtty3", "gsmtty5", "gsmtty59", "gsmtty45", "gsmtty44"', source)
        rules = (ROOT / "scripts/78-mm-pecm30-native.rules").read_text()
        self.assertIn('KERNEL=="gsmtty2"', rules)
        probe = function_source(PLUGIN.read_text(), "native_probe_init")
        self.assertIn('"gsmtty2"', probe)
        self.assertIn("MM_PORT_SERIAL_AT_INIT_SEQUENCE_ENABLED, FALSE", probe)

    def test_vendor_progress_triggers_real_call_reload_not_guessed_call_state(self):
        source = PLUGIN.read_text()
        self.assertIn("mm_iface_modem_voice_reload_all_calls", function_source(source, "reload_calls"))
        body = function_source(source, "call_progress_received")
        self.assertIn("call_reload_pending", body)
        self.assertIn("call_reload_source", body)
        self.assertNotIn("mm_iface_modem_voice_report_call", body)

    def test_sms_readiness_retries_only_completed_transient_queries(self):
        source = PLUGIN.read_text()
        support = function_source(source, "messaging_check_support")
        self.assertIn("GUINT_TO_POINTER (30)", support)
        probe = function_source(source, "messaging_storage_probe")
        self.assertIn('"+CPMS=?"', probe)
        self.assertNotIn("TRUE", probe)
        ready = function_source(source, "messaging_storage_ready")
        self.assertIn("MM_MOBILE_EQUIPMENT_ERROR_SIM_BUSY", ready)
        self.assertIn("MM_MOBILE_EQUIPMENT_ERROR_UNKNOWN", ready)
        self.assertNotIn("MM_SERIAL_ERROR", ready)
        self.assertIn("mm_3gpp_parse_cpms_test_response", ready)


if __name__ == "__main__":
    unittest.main()
