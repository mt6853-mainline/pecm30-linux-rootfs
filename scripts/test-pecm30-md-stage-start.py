#!/usr/bin/env python3
"""Host-only fail-closed checks of the once-per-boot MD startup entry."""

from pathlib import Path
import hashlib
import importlib.util
import json
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("stage_start", ROOT / "scripts/pecm30-md-stage-start.py")
START = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(START)
BOOT_ID = "574cfba2-d429-4db9-aa0c-1486da6f3f68"
RAW = struct.pack("<8I", 0x4d445354, 1, 0x3ff, 0, 0, 0, 0, 0)


class StageStartTests(unittest.TestCase):
    def test_installed_entry_uses_its_own_frozen_pack(self):
        self.assertEqual(START.PACK, Path(START.__file__).resolve().parent)

    def test_default_is_offline(self):
        with patch("sys.argv", ["start"]), patch("builtins.print") as output, \
                patch.object(START, "preflight") as inspect, patch.object(START, "start") as execute:
            START.main()
            inspect.assert_not_called()
            execute.assert_not_called()
            self.assertEqual(json.loads(output.call_args.args[0])["mode"], "offline-plan")

    def test_execute_needs_explicit_boot_id(self):
        with patch("sys.argv", ["start", "--execute"]), patch.object(START, "start") as execute:
            with self.assertRaises(SystemExit):
                START.main()
            execute.assert_not_called()

    def test_wrong_identity_never_reads_ram_or_verifies_pack(self):
        with patch.object(START.os, "geteuid", return_value=0), \
                patch.object(START.STAGE.BOOT, "verify_identity", side_effect=ValueError("identity")), \
                patch.object(START.STAGE, "read_status") as read, \
                patch.object(START, "verify_pack") as pins:
            with self.assertRaises(ValueError):
                START.preflight(BOOT_ID, Path("/pack"))
            read.assert_not_called()
            pins.assert_not_called()

    def test_invalid_boot_id_and_nonroot_never_read_ram(self):
        for uid, boot_id in ((1000, BOOT_ID), (0, "../../bad"), (0, BOOT_ID.upper())):
            with patch.object(START.os, "geteuid", return_value=uid), \
                    patch.object(START.STAGE, "read_status") as read:
                with self.assertRaises(ValueError):
                    START.preflight(boot_id, Path("/pack"))
                read.assert_not_called()

    def test_missing_release_stops_before_smc_or_owners(self):
        with patch.object(START.os, "geteuid", return_value=0), \
                patch.object(START.STAGE.BOOT, "verify_identity"), \
                patch.object(START.STAGE, "read_status", return_value=b"\0" * 32), \
                patch.object(START, "no_existing_owner") as owner, \
                patch.object(START, "verify_pack") as pins, \
                patch.object(START.BROM, "probe") as brom:
            with self.assertRaises(ValueError):
                START.preflight(BOOT_ID, Path("/pack"))
            owner.assert_not_called()
            pins.assert_not_called()
            brom.assert_not_called()

    def test_existing_owner_prevents_initialization(self):
        with patch.object(START.os, "geteuid", return_value=0), \
                patch.object(START.STAGE.BOOT, "verify_identity"), \
                patch.object(START.STAGE, "read_status", return_value=RAW), \
                patch.object(START, "validate_reserved_memory"), \
                patch.object(START, "no_existing_owner", side_effect=ValueError("already owned")), \
                patch.object(START, "verify_pack") as pins:
            with self.assertRaises(ValueError):
                START.preflight(BOOT_ID, Path("/pack"))
            pins.assert_not_called()

    def test_changed_memory_reservation_blocks_startup(self):
        region = {"reg_matches": True, "no_map": True, "reusable": False, "available": True,
                  "expected_compatible": "expected", "compatible": ["expected"],
                  "base": "0x8e000000", "size": 0xb00000}
        with patch.object(START.STAGE.BOOT, "inventory", return_value={"reservations": {"nc": region}}), \
                patch.object(Path, "read_text", return_value="visible iomem"), \
                patch.object(START.STAGE.BOOT, "validate_iomem") as ranges:
            START.validate_reserved_memory()
            ranges.assert_called_once_with("visible iomem", 0x8e000000, 0xb00000)
            for name, changed in (("reg_matches", False), ("no_map", False), ("reusable", True),
                                  ("available", False), ("compatible", ["other"])):
                original = region[name]
                region[name] = changed
                with self.assertRaises(ValueError):
                    START.validate_reserved_memory()
                region[name] = original
            ranges.side_effect = ValueError("not reserved in iomem")
            with self.assertRaises(ValueError):
                START.validate_reserved_memory()

    def test_pack_inventory_hash_and_vermagic(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            pack = Path(directory)
            pins = {}
            for name in START.FILES:
                (pack / name).write_bytes(b"pinned fixture")
                pins[name] = hashlib.sha256(b"pinned fixture").hexdigest()
            (pack / "pins.json").write_text(json.dumps(pins))
            with patch.object(START, "protected"), \
                    patch.object(START.subprocess, "check_output",
                                 return_value=START.os.uname().release + " SMP") as modinfo:
                self.assertEqual(START.verify_pack(pack), pins)
                self.assertEqual(modinfo.call_count, 4)
                modinfo.reset_mock()
                (pack / "pecm30-scp-probe.ko").write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                    START.verify_pack(pack)
                modinfo.assert_not_called()
                pins.pop("pecm30-scp-probe.ko")
                (pack / "pins.json").write_text(json.dumps(pins))
                with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                    START.verify_pack(pack)

    def exercise_start(self, directory, brom_ready=True, hs2="Y", timeout=False,
                       ap_owned_imu=False, ownership_error=None, scp_logger=False, logger_error=None,
                       scp_sensor_events=False, sensor_error=None, boot_service=False,
                       quiescence_error=None, nv_error=None):
        pack = Path(directory)
        parameters = pack / "parameters"
        parameters.mkdir(exist_ok=True)
        for name, value in zip(START.RUNTIME_PARAMETERS, (hs2, "0", "2392", "3", "3")):
            (parameters / name).write_text(value)
        pins = {"pecm30-modem-brom-live.ko": "pinned"}
        if scp_logger:
            pins["pecm30-scp-logger.ko"] = "pinned-logger"
        if scp_sensor_events:
            pins["pecm30-scp-sensor-event.ko"] = "pinned-sensor-events"
        brom = {"snapshot_valid": True, "brom_ready": brom_ready}

        def command(arguments, **kwargs):
            if timeout and arguments[0] == "sh":
                raise subprocess.TimeoutExpired(arguments, START.RUNTIME_TIMEOUT)
            return MagicMock(returncode=0)

        with patch.object(START, "preflight", return_value=(RAW, pins)), \
                patch.object(START, "protected"), patch.object(START, "no_existing_owner"), \
                patch.object(START, "prepare_mounts"), \
                patch.object(START, "protect_nv_partitions", side_effect=nv_error,
                             return_value={name: {"block_readonly": True} for name in START.NV_PARTITIONS}), \
                patch.object(START, "boot_service_quiescent", side_effect=quiescence_error), \
                patch.object(START.STAGE.BOOT, "verify_identity"), \
                patch.object(START, "PARAMETERS", parameters), \
                patch.object(START.BROM, "probe", return_value=brom) as probe, \
                patch.object(START, "run_runtime", side_effect=lambda arguments, output:
                             START.subprocess.run(arguments)), \
                patch.object(START, "cancel_pending_shm"), \
                patch.object(START, "scp_ownership_status", side_effect=ownership_error,
                             return_value={"ap_owns_imu": "Y", "sensor_policy_ready": "Y"}), \
                patch.object(START, "scp_logger_status", side_effect=logger_error,
                             return_value={"initialized": "Y", "init_consumed": "Y",
                                           "irq_events": "1", "last_error": "0", "unexpected": "0"}), \
                patch.object(START, "scp_sensor_event_status", side_effect=sensor_error,
                             return_value={"received": "Y", "irq_events": "1"}), \
                patch.object(START.subprocess, "run", side_effect=command) as commands:
            try:
                result = START.start(BOOT_ID, pack, ap_owned_imu=ap_owned_imu, scp_logger=scp_logger,
                                     scp_sensor_events=scp_sensor_events, boot_service=boot_service)
                error = None
            except (ValueError, OSError, subprocess.SubprocessError) as caught:
                error = caught
                result = json.loads((pack / "runs" / BOOT_ID / "result.json").read_text())
            return result, error, probe.call_count, commands.call_args_list

    def test_brom_not_ready_never_starts_md_or_scp(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, brom_ready=False)
            self.assertIsInstance(error, ValueError)
            self.assertEqual(count, 1)
            self.assertEqual(result["state"], "failed-no-automatic-retry")
            self.assertEqual([call.args[0][0] for call in commands], ["dmesg"])

    def test_duplicate_attempt_never_replays_brom(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            self.exercise_start(directory, brom_ready=False)
            _, error, count, commands = self.exercise_start(directory)
            self.assertIsInstance(error, FileExistsError)
            self.assertEqual(count, 0)
            self.assertEqual(commands, [])

    def test_success_is_only_hs2_and_at_not_registration(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory)
            self.assertIsNone(error)
            self.assertEqual(count, 1)
            self.assertEqual(result["state"], "HS2-and-AT-verified-not-registered")
            self.assertFalse(result["data_enabled"])
            runtime = [call.args[0] for call in commands if call.args[0][0] == "sh"]
            self.assertEqual(len(runtime), 1)
            self.assertEqual(runtime[0][-3:], ["--cold-scp", str(Path(directory) / "pecm30-scp-probe.ko"),
                                             directory])
            self.assertFalse(any("reboot" in word for call in commands for word in call.args[0]))

    def test_changed_hs2_fails_without_retry(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, hs2="N")
            self.assertIsInstance(error, ValueError)
            self.assertEqual(result["state"], "failed-no-automatic-retry")
            self.assertEqual(count, 1)
            self.assertEqual(sum(call.args[0][0] == "sh" for call in commands), 1)

    def test_ownership_flag_and_actual_readback_are_recorded(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, ap_owned_imu=True)
            self.assertIsNone(error)
            self.assertEqual(count, 1)
            runtime = [call.args[0] for call in commands if call.args[0][0] == "sh"]
            self.assertEqual(runtime[0][-1], "--ap-owned-imu")
            self.assertEqual(result["imu_policy_requested"], "ap-owned")
            self.assertEqual(result["scp_ownership"], {"ap_owns_imu": "Y", "sensor_policy_ready": "Y"})

    def test_ownership_failure_does_not_become_success_or_retry(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(
                directory, ap_owned_imu=True, ownership_error=ValueError("ownership failed"))
            self.assertIsInstance(error, ValueError)
            self.assertEqual(count, 1)
            self.assertEqual(result["state"], "failed-no-automatic-retry")
            self.assertEqual(sum(call.args[0][0] == "sh" for call in commands), 1)

    def test_ownership_status_requires_both_readbacks(self):
        for owner, ready in (("Y", "Y"), ("Y", "N"), ("N", "Y")):
            with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
                parameters = Path(directory)
                (parameters / "ap_owns_imu").write_text(owner)
                (parameters / "sensor_policy_ready").write_text(ready)
                with patch.object(START, "Path", return_value=parameters):
                    if owner == ready == "Y":
                        self.assertEqual(START.scp_ownership_status()["sensor_policy_ready"], "Y")
                    else:
                        with self.assertRaises(ValueError):
                            START.scp_ownership_status()

    def test_logger_requires_pinned_module_before_attempt(self):
        with patch.object(START, "preflight", return_value=(RAW, {})), \
                patch.object(START.BROM, "probe") as probe:
            with self.assertRaises(ValueError):
                START.start(BOOT_ID, Path("/does-not-exist"), ap_owned_imu=True, scp_logger=True)
            probe.assert_not_called()
        with patch.object(START, "preflight") as inspect:
            with self.assertRaises(ValueError):
                START.start(BOOT_ID, Path("/does-not-exist"), scp_logger=True)
            inspect.assert_not_called()

    def test_logger_flag_and_actual_status_are_recorded(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, ap_owned_imu=True, scp_logger=True)
            self.assertIsNone(error)
            self.assertEqual(count, 1)
            runtime = [call.args[0] for call in commands if call.args[0][0] == "sh"]
            self.assertEqual(runtime[0][-2:], ["--ap-owned-imu", "--scp-logger"])
            self.assertTrue(result["scp_logger_requested"])
            self.assertEqual(result["scp_logger"]["irq_events"], "1")

    def test_logger_failure_does_not_become_success_or_retry(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(
                directory, ap_owned_imu=True, scp_logger=True, logger_error=ValueError("no IRQ"))
            self.assertIsInstance(error, ValueError)
            self.assertEqual(count, 1)
            self.assertEqual(result["state"], "failed-no-automatic-retry")
            self.assertEqual(sum(call.args[0][0] == "sh" for call in commands), 1)

    def test_logger_status_requires_real_irq_and_complete_init(self):
        good = {"initialized": "Y", "init_consumed": "Y", "irq_events": "1",
                "last_error": "0", "unexpected": "0"}
        for changed in ({}, {"initialized": "N"}, {"init_consumed": "N"},
                        {"irq_events": "0"}, {"last_error": "-110"}, {"unexpected": "128"}):
            with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
                parameters = Path(directory)
                for name, value in (good | changed).items():
                    (parameters / name).write_text(value)
                with patch.object(START, "Path", return_value=parameters):
                    if changed:
                        with self.assertRaises(ValueError):
                            START.scp_logger_status()
                    else:
                        self.assertEqual(START.scp_logger_status(), good)

    def test_pack_accepts_only_the_named_optional_service_modules(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            pack = Path(directory)
            pins = {}
            for name in (*START.FILES, *START.OPTIONAL_MODULES):
                (pack / name).write_bytes(b"pinned fixture")
                pins[name] = hashlib.sha256(b"pinned fixture").hexdigest()
            (pack / "pins.json").write_text(json.dumps(pins))
            with patch.object(START, "protected"), \
                    patch.object(START.subprocess, "check_output",
                                 return_value=START.os.uname().release + " SMP") as modinfo:
                self.assertEqual(START.verify_pack(pack), pins)
                self.assertEqual(modinfo.call_count, 6)
                del pins['pecm30-scp-logger.ko']
                (pack / 'pins.json').write_text(json.dumps(pins))
                with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                    START.verify_pack(pack)
                pins["unknown.ko"] = "unknown"
                (pack / "pins.json").write_text(json.dumps(pins))
                with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                    START.verify_pack(pack)

    def test_sensor_events_need_logger_and_pinned_module_before_attempt(self):
        with patch.object(START, 'preflight') as inspect:
            with self.assertRaises(ValueError):
                START.start(BOOT_ID, Path('/absent'), scp_sensor_events=True)
            inspect.assert_not_called()
        with patch.object(START, 'preflight', return_value=(RAW, {'pecm30-scp-logger.ko': 'pin'})), \
                patch.object(START.BROM, 'probe') as probe:
            with self.assertRaises(ValueError):
                START.start(BOOT_ID, Path('/absent'), ap_owned_imu=True, scp_logger=True,
                            scp_sensor_events=True)
            probe.assert_not_called()

    def test_sensor_event_flag_and_receipt_are_recorded_without_retry(self):
        for failure in (None, ValueError('unsupported notification')):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                result, error, count, commands = self.exercise_start(
                    directory, ap_owned_imu=True, scp_logger=True, scp_sensor_events=True,
                    sensor_error=failure)
                self.assertIs(error, failure)
                self.assertEqual(count, 1)
                runtime = [call.args[0] for call in commands if call.args[0][0] == 'sh']
                self.assertEqual(len(runtime), 1)
                self.assertEqual(runtime[0][-3:], ['--ap-owned-imu', '--scp-logger', '--scp-sensor-events'])
                self.assertTrue(result['scp_sensor_events_requested'])
                self.assertEqual(result['state'], 'failed-no-automatic-retry' if failure else
                                 'HS2-and-AT-verified-not-registered')

    def test_sensor_event_status_requires_real_irq_and_exact_packet(self):
        good = {'received': 'Y', 'irq_events': '1', 'last_error': '0', 'unexpected': '0',
                'captured': '3,48,1791,0,0,0,0,0,0,0,0,0,0,0'}
        for changed in ({}, {'received': 'N'}, {'irq_events': '0'}, {'last_error': '-5'},
                        {'unexpected': '1'}, {'captured': '3,48,1791,0,1'}):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                parameters = Path(directory)
                for name, value in (good | changed).items():
                    (parameters / name).write_text(value)
                with patch.object(START, 'Path', return_value=parameters):
                    if changed:
                        with self.assertRaises(ValueError):
                            START.scp_sensor_event_status()
                    else:
                        self.assertEqual(START.scp_sensor_event_status(), good)

    def test_boot_service_requires_all_verified_services_before_preflight(self):
        for flags in ({}, {'ap_owned_imu': True}, {'ap_owned_imu': True, 'scp_logger': True}):
            with patch.object(START, 'preflight') as inspect:
                with self.assertRaises(ValueError):
                    START.start(BOOT_ID, Path('/absent'), boot_service=True, **flags)
                inspect.assert_not_called()

    def test_boot_service_checks_policy_unit_and_both_owners(self):
        for policy, pids, success in (
                ('', [], False), ('pecm30.radio=0', [], False),
                ('pecm30.radio=1 pecm30.radio=0', [], False),
                ('pecm30.radio=1 pecm30.radio=1', [], False),
                ('pecm30.radio=1', ['different'], False),
                ('pecm30.radio=1', [str(START.os.getpid()), '12'], False),
                ('pecm30.radio=1', [str(START.os.getpid()), '0', '12'], False),
                ('pecm30.radio=1', [str(START.os.getpid()), '0', '0'], True)):
            with self.subTest(policy=policy, pids=pids), \
                    patch.object(Path, 'read_text', return_value=policy), \
                    patch.object(START.subprocess, 'check_output', side_effect=pids) as command:
                if success:
                    START.boot_service_quiescent()
                    self.assertEqual(command.call_count, 3)
                else:
                    with self.assertRaises(ValueError):
                        START.boot_service_quiescent()

    def test_boot_service_does_not_cancel_systemd_dependency_jobs(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result, error, count, commands = self.exercise_start(
                directory, ap_owned_imu=True, scp_logger=True, scp_sensor_events=True, boot_service=True)
            self.assertIsNone(error)
            self.assertEqual(count, 1)
            self.assertTrue(result['boot_service_requested'])
            self.assertFalse(any(call.args[0][0] == 'systemctl' for call in commands))

    def test_boot_service_owner_race_after_brom_stops_before_runtime(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
            result, error, count, commands = self.exercise_start(
                directory, ap_owned_imu=True, scp_logger=True, scp_sensor_events=True, boot_service=True,
                quiescence_error=[None, ValueError('owner race')])
            self.assertIsInstance(error, ValueError)
            self.assertEqual(count, 1)
            self.assertEqual(result['state'], 'failed-no-automatic-retry')
            self.assertEqual([call.args[0][0] for call in commands], ['dmesg'])

    def test_runtime_deadline_covers_kernel_receiver_and_cold_start(self):
        self.assertGreaterEqual(START.RUNTIME_TIMEOUT, 600 + 180)

    def test_runtime_timeout_terminates_whole_group_then_drains(self):
        process = MagicMock(pid=4321)
        process.wait.side_effect = [subprocess.TimeoutExpired("runtime", 780), None]
        with patch.object(START.subprocess, "Popen") as popen, \
                patch.object(START.os, "killpg") as kill:
            popen.return_value.__enter__.return_value = process
            with self.assertRaises(subprocess.TimeoutExpired):
                START.run_runtime(["sh", "runtime"], None)
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            kill.assert_called_once_with(4321, START.signal.SIGTERM)

    def test_runtime_unresponsive_group_gets_killed(self):
        process = MagicMock(pid=4321)
        process.wait.side_effect = [subprocess.TimeoutExpired("runtime", 780),
                                    subprocess.TimeoutExpired("runtime", 10), None]
        with patch.object(START.subprocess, "Popen") as popen, \
                patch.object(START.os, "killpg") as kill:
            popen.return_value.__enter__.return_value = process
            with self.assertRaises(subprocess.TimeoutExpired):
                START.run_runtime(["sh", "runtime"], None)
            self.assertEqual([call.args[1] for call in kill.call_args_list],
                             [START.signal.SIGTERM, START.signal.SIGKILL])

    def test_real_runtime_timeout_runs_shell_cleanup(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            marker = Path(directory).resolve() / "cleaned"
            command = ["sh", "-c", 'trap \'printf drained > "$1"; exit 143\' TERM; sleep 60 & wait',
                       "runtime", str(marker)]
            with patch.object(START, "RUNTIME_TIMEOUT", 0.2), self.assertRaises(subprocess.TimeoutExpired):
                START.run_runtime(command, subprocess.DEVNULL)
            self.assertEqual(marker.read_text(), "drained")

    def test_parent_fallback_cancels_only_pending_async_receiver(self):
        for pending, async_mode in (("Y", "Y"), ("N", "Y"), ("Y", "N")):
            with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
                directory = Path(directory)
                parameters = directory / "parameters"
                parameters.mkdir()
                for name in ("shm_init_pending", "shm_init_ok", "shm_init_error",
                             "shm_tx_consumed", "shm_init_elapsed_ms"):
                    (parameters / name).write_text(pending if name == "shm_init_pending" else "0")
                (parameters / "async_shm").write_text(async_mode)
                with patch.object(START, "Path", return_value=parameters), \
                        patch.object(START.STAGE.BOOT, "verify_identity"), \
                        patch.object(START.subprocess, "run") as command:
                    START.cancel_pending_shm(BOOT_ID, directory)
                    self.assertEqual(command.call_count, int(pending == async_mode == "Y"))

    def test_timeout_keeps_failed_attempt_and_never_retries(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, timeout=True)
            self.assertIsInstance(error, subprocess.TimeoutExpired)
            self.assertEqual(result["state"], "failed-no-automatic-retry")
            self.assertEqual(count, 1)
            self.assertEqual(sum(call.args[0][0] == "sh" for call in commands), 1)

    def test_nv_protection_failure_prevents_brom_and_runtime(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            result, error, count, commands = self.exercise_start(directory, nv_error=ValueError("NV not isolated"))
            self.assertIsInstance(error, ValueError)
            self.assertEqual(count, 0)
            self.assertEqual([call.args[0][0] for call in commands], ["dmesg"])
            self.assertEqual(result["state"], "failed-no-automatic-retry")

    def test_readonly_mounts_preserve_existing_mounts(self):
        def check_mount_parent(path):
            if path != Path('/mnt'):
                raise ValueError('NV filesystem roots need not be root-owned')

        with patch.object(Path, "mkdir"), patch.object(START, "protected", side_effect=check_mount_parent), \
                patch.object(Path, "samefile", return_value=True), \
                patch.object(START.subprocess, "check_output", return_value="/dev/sda1 ro,norecovery"), \
                patch.object(START.subprocess, "run", return_value=MagicMock(returncode=0)) as command:
            START.prepare_mounts()
            self.assertEqual(command.call_count, 4)
            self.assertTrue(all(call.args[0][0] == "mountpoint" for call in command.call_args_list))

    def test_existing_mount_symlink_is_rejected(self):
        with patch.object(Path, "mkdir"), patch.object(START, "protected"), \
                patch.object(Path, "is_symlink", return_value=True), \
                patch.object(START.subprocess, "run", return_value=MagicMock(returncode=0)) as command:
            with self.assertRaises(ValueError):
                START.prepare_mounts()
            self.assertEqual(command.call_count, 1)
            self.assertEqual(command.call_args.args[0][0], 'mountpoint')

    def test_wrong_partition_or_rw_mount_rejected(self):
        for same, options in ((False, "ro,norecovery"), (True, "rw,norecovery"), (True, "ro,relatime")):
            with patch.object(Path, "mkdir"), patch.object(START, "protected"), \
                    patch.object(Path, "samefile", return_value=same), \
                    patch.object(START.subprocess, "check_output", return_value="/dev/sda1 " + options), \
                    patch.object(START.subprocess, "run", return_value=MagicMock(returncode=0)):
                with self.assertRaises(ValueError):
                    START.prepare_mounts()

    def test_runtime_ack_gate_precedes_ccism_done(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        self.assertLess(source.index("parameters/shm_init_ok"), source.index('> "$parameters/ccism_done"'))
        self.assertLess(source.index("parameters/md_state_ok"), source.index("descriptor = os.open('/dev/ccci_at'"))
        self.assertIn('probe_module=${verified_probe:-/home/alarm/pecm30-scp-probe-r.ko}', source)
        self.assertEqual(source.count('set -- "$@" skip_awake=0'), 2)


if __name__ == "__main__":
    unittest.main()
