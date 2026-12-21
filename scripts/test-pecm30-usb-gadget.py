#!/usr/bin/env python3
"""Host-only checks for gadget setup, ACM selection and early USB boot."""

import base64
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-usb-local-validation"
SCRIPT = ROOT / "rootfs/archlinuxarm/usr/local/sbin/pecm30-usb-gadget"
BUSYBOX_INIT = ROOT / "scripts/pecm30-busybox-usb-init"
SCP_EARLY_INIT = ROOT / "scripts/pecm30-scp-early-init"
WORK.mkdir(parents=True, exist_ok=True)
SPECIFICATION = importlib.util.spec_from_file_location(
    "acm", ROOT / "scripts/pecm30-acm-run.py")
ACM = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(ACM)
BOOT_SPECIFICATION = importlib.util.spec_from_file_location(
    "boot", ROOT / "scripts/build-pecm30-rootfs-boot.py")
BOOT = importlib.util.module_from_spec(BOOT_SPECIFICATION)
BOOT_SPECIFICATION.loader.exec_module(BOOT)


class BootCmdlineTests(unittest.TestCase):
    mask = "systemd.mask=systemd-vconsole-setup.service"

    def test_debug_shell_from_extra_cmdline_gets_vconsole_mask(self):
        cmdline = "console=tty0 systemd.debug_shell=ttyGS0"
        hardened = BOOT.ensure_debug_shell_safety(cmdline)
        self.assertIn(self.mask, hardened.split())

    def test_debug_shell_mask_is_not_duplicated(self):
        cmdline = f"systemd.debug_shell=ttyGS0 {self.mask}"
        self.assertEqual(BOOT.ensure_debug_shell_safety(cmdline), cmdline)

    def test_non_debug_shell_cmdline_is_unchanged(self):
        cmdline = "console=tty0 root=PARTLABEL=linux"
        self.assertEqual(BOOT.ensure_debug_shell_safety(cmdline), cmdline)


class AcmSelectionTests(unittest.TestCase):
    serial_number = "PECM30TEST000001"

    def port(self, device, serial_number=None, pid=0x4EE7):
        return SimpleNamespace(device=device, serial_number=serial_number or self.serial_number,
                               vid=0x18D1, pid=pid)

    def test_other_phone_at_acm_zero_is_ignored(self):
        ports = [self.port("/dev/ttyACM0", "OTHER-PHONE"), self.port("/dev/ttyACM3")]
        self.assertEqual(ACM.select_acm_port(self.serial_number, ports), "/dev/ttyACM3")

    def test_changing_pid_does_not_change_identity(self):
        for pid in (0x4EE7, 0x2764, 0x0001):
            with self.subTest(pid=pid):
                self.assertEqual(ACM.select_acm_port(
                    self.serial_number, [self.port("/dev/ttyACM2", pid=pid)]), "/dev/ttyACM2")

    def test_same_serial_on_non_acm_port_is_not_selected(self):
        self.assertIsNone(ACM.select_acm_port(
            self.serial_number, [self.port("/dev/ttyUSB0")]))

    def test_duplicate_ports_require_explicit_selection(self):
        ports = [self.port("/dev/ttyACM1"), self.port("/dev/ttyACM2")]
        with self.assertRaisesRegex(ValueError, "multiple ACM ports"):
            ACM.select_acm_port(self.serial_number, ports)
        self.assertEqual(ACM.select_acm_port(self.serial_number, ports, "/dev/ttyACM2"),
                         "/dev/ttyACM2")

    def test_explicit_port_for_other_phone_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "expected"):
            ACM.select_acm_port(self.serial_number, [self.port("/dev/ttyACM0", "OTHER")],
                                "/dev/ttyACM0")

    def test_missing_target_never_opens_or_writes_a_port(self):
        with patch.object(ACM.list_ports, "comports", return_value=[
                self.port("/dev/ttyACM0", "OTHER")]), patch.object(ACM.serial, "Serial") as opener:
            with self.assertRaisesRegex(TimeoutError, "no ACM port"):
                ACM.wait_acm_port(self.serial_number, None, 0)
            opener.assert_not_called()

    def test_wait_handles_delayed_target_without_selecting_other_phone(self):
        other = self.port("/dev/ttyACM0", "OTHER")
        with patch.object(ACM.list_ports, "comports", side_effect=[
                [other], [other, self.port("/dev/ttyACM4")]]), patch.object(ACM.time, "sleep"):
            self.assertEqual(ACM.wait_acm_port(self.serial_number, None, 1), "/dev/ttyACM4")

    def test_symlink_and_real_path_are_not_ambiguous(self):
        with tempfile.TemporaryDirectory(dir=WORK) as directory:
            device = Path(directory) / "ttyACM6"
            device.touch()
            link = Path(directory) / "pecm30"
            link.symlink_to(device)
            ports = [self.port(str(device)), self.port(str(link))]
            self.assertEqual(ACM.select_acm_port(self.serial_number, ports), str(device))
            self.assertEqual(ACM.select_acm_port(self.serial_number, ports, str(link)), str(device))

    def test_cli_opens_only_the_matching_phone(self):
        ports = [self.port("/dev/ttyACM0", "OTHER"), self.port("/dev/ttyACM5")]
        with patch.object(ACM.list_ports, "comports", return_value=ports), \
                patch.object(ACM, "AcmShell") as shell, \
                patch.object(sys, "argv", ["acm-run", "--serial", self.serial_number]), \
                patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(ACM.main(), 0)
            shell.assert_called_once_with("/dev/ttyACM5", shell_timeout=5)
            shell.return_value.close.assert_called_once_with()

    def test_cli_rejects_wrong_explicit_phone_before_open(self):
        with patch.object(ACM.list_ports, "comports", return_value=[
                self.port("/dev/ttyACM0", "OTHER")]), patch.object(ACM, "AcmShell") as shell, \
                patch.object(sys, "argv", ["acm-run", "--serial", self.serial_number,
                                           "--port", "/dev/ttyACM0"]), \
                patch.object(sys, "stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                ACM.main()
            self.assertEqual(result.exception.code, 1)
            shell.assert_not_called()


class GadgetFixture:
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)
        self.sysfs = self.work / "sys"
        self.gadget = self.sysfs / "kernel/config/usb_gadget/pecm30"
        self.gadget.mkdir(parents=True)
        (self.gadget / "UDC").touch()
        serial = self.sysfs / "firmware/devicetree/base/serial-number"
        serial.parent.mkdir(parents=True)
        serial.write_bytes(b"PECM30TEST000001\0")
        (self.sysfs / "class/udc").mkdir(parents=True)
        self.role = self.sysfs / "class/usb_role/11201000.usb/role"
        self.role.parent.mkdir(parents=True)
        self.role.write_text("device\n")
        self.bindir = self.work / "bin"
        self.bindir.mkdir()
        for name in ("mountpoint", "sleep"):
            executable = self.bindir / name
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o755)

    def controller(self):
        controller = self.sysfs / "class/udc/11201000.usb"
        controller.mkdir()
        (controller / "state").write_text("not attached\n")


class GadgetTests(GadgetFixture, unittest.TestCase):
    def test_tcpc_level_irq_preserves_dual_role_policy(self):
        dtb = ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb"
        if not shutil.which("fdtget") or not dtb.is_file():
            self.skipTest("compiled board DTB and fdtget are required")
        tcpc = "/soc/i2c@11d00000/pmic@34/tcpc"
        interrupts = subprocess.check_output([
            "fdtget", "-t", "u", str(dtb), tcpc, "interrupts"], text=True)
        self.assertEqual([int(value) for value in interrupts.split()], [9, 8])
        for node, property_name, expected in (
                ("/soc/usb@11201000", "dr_mode", "otg"),
                ("/soc/usb@11201000", "role-switch-default-mode", "peripheral"),
                (tcpc + "/connector", "data-role", "dual"),
                (tcpc + "/connector", "power-role", "dual")):
            value = subprocess.check_output([
                "fdtget", "-t", "s", str(dtb), node, property_name], text=True).strip()
            self.assertEqual(value, expected)

    def run_gadget(self, action="start"):
        script = SCRIPT.read_text().replace("/sys/", str(self.sysfs) + "/")
        result = subprocess.run(["bash", "-c", script, "test", action],
                                env=os.environ | {"PATH": f"{self.bindir}:{os.environ['PATH']}"},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(self.role.read_text(), "device\n")
        return result

    def test_binding_creates_acm_links_and_preserves_serial(self):
        self.controller()
        result = self.run_gadget()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.gadget / "UDC").read_text(), "11201000.usb\n")
        self.assertEqual((self.gadget / "strings/0x409/serialnumber").read_text(),
                         "PECM30TEST000001\n")
        for name in ("acm.usb0", "ecm.usb0"):
            self.assertEqual((self.gadget / f"configs/c.1/{name}").resolve(),
                             self.gadget / f"functions/{name}")
        self.assertIn("USB ACM+ECM bound", result.stdout)
        self.assertNotIn("enumerated", result.stdout)

    def test_missing_udc_is_distinct_from_function_creation_failure(self):
        result = self.run_gadget()
        self.assertEqual(result.returncode, 1)
        self.assertIn("phase=wait-udc", result.stderr)
        self.assertIn("UDC: none", result.stderr)
        self.assertEqual((self.gadget / "UDC").read_text(), "")

    def test_acm_function_failure_reports_exact_phase(self):
        (self.gadget / "functions").mkdir()
        (self.gadget / "functions/acm.usb0").touch()
        self.controller()
        result = self.run_gadget()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("phase=create-acm", result.stderr)
        self.assertNotIn("USB ACM+ECM bound", result.stdout)

    def test_ecm_failure_does_not_report_successful_acm_binding(self):
        (self.gadget / "functions").mkdir()
        (self.gadget / "functions/ecm.usb0").touch()
        self.controller()
        result = self.run_gadget()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("phase=create-ecm", result.stderr)
        self.assertEqual((self.gadget / "UDC").read_text(), "")

    def test_binding_error_reports_udc_and_does_not_claim_success(self):
        (self.gadget / "UDC").unlink()
        (self.gadget / "UDC").mkdir()
        self.controller()
        result = self.run_gadget()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("phase=bind-udc", result.stderr)
        self.assertIn("UDC: 11201000.usb", result.stderr)
        self.assertNotIn("USB ACM+ECM bound", result.stdout)

    def test_bound_gadget_without_acm_is_not_success(self):
        (self.gadget / "UDC").write_text("11201000.usb\n")
        result = self.run_gadget()
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing its ACM function", result.stderr)

    def test_existing_complete_gadget_is_idempotent(self):
        self.controller()
        first = self.run_gadget()
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.run_gadget()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("already bound", second.stdout)

    def test_stop_unbinds_without_changing_role(self):
        (self.gadget / "UDC").write_text("11201000.usb\n")
        result = self.run_gadget("stop")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.gadget / "UDC").read_text(), "\n")

    def generate_boot_units(self, systemd_unit=None):
        if not shutil.which("qemu-aarch64-static"):
            self.skipTest("target generator needs QEMU")
        target = ROOT / "out/pecm30-rootfs/staging"
        required = [target / "usr/lib/systemd/system-generators/systemd-debug-generator",
                    ROOT / "linux/out/second/arch/arm64/boot/Image",
                    ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb",
                    ROOT / "linux/out/second/.config",
                    ROOT / "linux/out/second/include/config/kernel.release"]
        if not all(path.is_file() for path in required):
            self.skipTest("target rootfs and built PECM30 kernel are required")
        for command in ("cpio", "mkbootimg", "fdtget", "fdtput", "dtc"):
            if not shutil.which(command):
                self.skipTest(f"image packaging needs {command}")
        output = self.work / "early-usb.img"
        command = [
            sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"), str(output),
            "--root-partlabel", "linux", "--debug-shell", "--early-usb"]
        if systemd_unit:
            command += ["--systemd-unit", systemd_unit]
        subprocess.run(command,
            check=True, capture_output=True, text=True, timeout=30)
        manifest = json.loads(output.with_suffix(".img.json").read_text())
        self.assertLess(len(manifest["cmdline"].encode()), 1535)
        self.assertIn("systemd.mask=systemd-vconsole-setup.service", manifest["cmdline"])
        credentials = self.work / "credentials"
        credentials.mkdir()
        for token in manifest["cmdline"].split():
            if token.startswith("systemd.set_credential_binary="):
                name, value = token.split("=", 1)[1].split(":", 1)
                (credentials / name).write_bytes(base64.b64decode(value))
        generators = [self.work / name for name in ("normal", "early", "late")]
        for directory in generators:
            directory.mkdir()
        subprocess.run([
            "qemu-aarch64-static", "-L", str(target),
            str(target / "usr/lib/systemd/system-generators/systemd-debug-generator"),
            *map(str, generators)], check=True, capture_output=True,
            env=os.environ | {"SYSTEMD_PROC_CMDLINE": manifest["cmdline"],
                              "SYSTEMD_IN_INITRD": "0",
                              "CREDENTIALS_DIRECTORY": str(credentials)}, timeout=10)
        return target, manifest, generators

    def test_early_usb_image_generates_target_systemd_dropins(self):
        target, manifest, generators = self.generate_boot_units()
        gadget_unit = generators[1] / "pecm30-early-usb.service"
        shell_dropin = generators[1] / "debug-shell.service.d/50-credential.conf"
        self.assertIn("DefaultDependencies=no\n", gadget_unit.read_text())
        self.assertIn("Before=sysinit.target", gadget_unit.read_text())
        self.assertIn("Conflicts=shutdown.target", gadget_unit.read_text())
        self.assertIn("ExecStart=/bin/bash -ex /usr/local/sbin/pecm30-usb-gadget start",
                      gadget_unit.read_text())
        self.assertIn("StandardOutput=journal+console", gadget_unit.read_text())
        self.assertIn("RestartSec=1s", shell_dropin.read_text())
        wanted = generators[1] / "default.target.wants/pecm30-early-usb.service"
        self.assertTrue(wanted.is_symlink())
        self.assertEqual((generators[1] / "pecm30-usb-gadget.service").readlink(),
                         Path("/dev/null"))
        if shutil.which("systemd-analyze"):
            units = self.work / "units"
            units.mkdir()
            service = units / gadget_unit.name
            shutil.copy2(gadget_unit, service)
            dropins = units / f"{service.name}.d"
            dropins.mkdir()
            (dropins / "99-host-executable.conf").write_text(
                "[Service]\nExecStart=\nExecStart=/bin/true\nExecStop=\n")
            subprocess.run(["systemd-analyze", "verify", "--man=no", str(service)],
                           env=os.environ | {"SYSTEMD_UNIT_PATH": f"{units}:"},
                           check=True, capture_output=True, text=True, timeout=10)
            if Path("/usr/lib/systemd/systemd").is_file() and os.geteuid() != 0:
                result = subprocess.run([
                    "/usr/lib/systemd/systemd", "--test", "--system",
                    f"--unit={service.name}"],
                    env=os.environ | {"SYSTEMD_UNIT_PATH": f"{units}:",
                                      "SYSTEMD_GENERATOR_PATH": "",
                                      "SYSTEMD_ENVIRONMENT_GENERATOR_PATH": "",
                                      "SYSTEMD_LOG_COLOR": "0"},
                    check=True, capture_output=True, text=True, timeout=20)
                section = re.search(
                    rf"Unit {re.escape(service.name)}:\n(.*?)(?=\n\t[^\t]|\Z)",
                    result.stdout, re.DOTALL)
                self.assertIsNotNone(section, result.stdout)
                ordering = re.findall(r"^\s*After: (\S+)", section[1], re.MULTILINE)
                self.assertIn("sys-kernel-config.mount", ordering)
                for dependency in ("systemd-udevd.service", "sysinit.target", "basic.target"):
                    self.assertNotIn(dependency, ordering)
                self.assertIn("Before: sysinit.target", section[1])

    def test_extra_cmdline_debug_shell_gets_vconsole_mask(self):
        for path in (ROOT / "linux/out/second/arch/arm64/boot/Image",
                     ROOT / "linux/out/second/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dtb",
                     ROOT / "linux/out/second/.config",
                     ROOT / "linux/out/second/include/config/kernel.release"):
            if not path.is_file():
                self.skipTest("built PECM30 kernel, DTB and config are required")
        for command in ("cpio", "mkbootimg", "fdtget", "fdtput", "dtc"):
            if not shutil.which(command):
                self.skipTest(f"image packaging needs {command}")
        output = self.work / "extra-cmdline.img"
        subprocess.run([
            sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"), str(output),
            "--root-partlabel", "linux", "--cmdline-extra",
            "systemd.debug_shell=ttyGS0 systemd.mask=serial-getty@ttyGS0.service"],
            check=True, capture_output=True, text=True, timeout=30)
        manifest = json.loads(output.with_suffix(".img.json").read_text())
        mask = "systemd.mask=systemd-vconsole-setup.service"
        self.assertEqual(manifest["cmdline"].split().count(mask), 1)

    def boot_transaction(self, systemd_unit):
        if not Path("/usr/lib/systemd/systemd").is_file() or os.geteuid() == 0:
            self.skipTest("systemd --test needs a non-root host account")
        target, manifest, generators = self.generate_boot_units(systemd_unit)
        unit_paths = [generators[1], generators[0], generators[2],
                      target / "etc/systemd/system", target / "usr/lib/systemd/system"]
        result = subprocess.run([
            "/usr/lib/systemd/systemd", "--test", "--system", f"--unit={systemd_unit}"],
            env=os.environ | {"SYSTEMD_UNIT_PATH": ":".join(map(str, unit_paths)),
                              "SYSTEMD_GENERATOR_PATH": "",
                              "SYSTEMD_ENVIRONMENT_GENERATOR_PATH": "",
                              "SYSTEMD_LOG_COLOR": "0"},
            check=True, capture_output=True, text=True, timeout=20)
        jobs = re.findall(r"Action: (\S+) -> start", result.stdout)
        self.assertIn("pecm30-early-usb.service", jobs)
        self.assertIn("debug-shell.service", jobs)
        self.assertNotIn("pecm30-usb-gadget.service", jobs)
        return jobs, manifest

    def test_multi_user_transaction_pulls_early_usb(self):
        jobs, manifest = self.boot_transaction("multi-user.target")
        self.assertIn("sysinit.target", jobs)

    def test_minimal_usb_transaction_avoids_normal_initialization(self):
        jobs, manifest = self.boot_transaction("pecm30-early-usb.service")
        self.assertNotIn("systemd.wants=pecm30-early-usb.service", manifest["cmdline"])
        for service in ("sysinit.target", "basic.target", "multi-user.target",
                        "systemd-udevd.service", "systemd-userdbd.service",
                        "systemd-tmpfiles-setup-dev-early.service",
                        "NetworkManager.service", "sddm.service"):
            self.assertNotIn(service, jobs)

    def test_minimal_usb_rejects_missing_required_options(self):
        for options in ([], ["--early-usb"], ["--debug-shell"]):
            with self.subTest(options=options):
                output = self.work / "invalid.img"
                result = subprocess.run([
                    sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"),
                    str(output), "--root-partlabel", "linux", "--systemd-unit",
                    "pecm30-early-usb.service", *options],
                    capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn("minimal USB boot requires", result.stderr)
                self.assertFalse(output.exists())

    def test_busybox_usb_rejects_systemd_options(self):
        for options in (["--early-usb"], ["--debug-shell"],
                        ["--systemd-unit", "multi-user.target"]):
            with self.subTest(options=options):
                output = self.work / "invalid.img"
                result = subprocess.run([
                    sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"),
                    str(output), "--root-partlabel", "linux", "--busybox-usb", *options],
                    capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn("cannot be combined with systemd", result.stderr)
                self.assertFalse(output.exists())

    def test_busybox_image_contains_only_busybox_init_and_firmware(self):
        for command in ("cpio", "mkbootimg", "fdtget", "fdtput", "dtc", "readelf"):
            if not shutil.which(command):
                self.skipTest(f"BusyBox image packaging needs {command}")
        if not (ROOT / "linux/out/second/arch/arm64/boot/Image").is_file():
            self.skipTest("built PECM30 kernel is required")
        output = self.work / "busybox.img"
        subprocess.run([
            sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"), str(output),
            "--root-partlabel", "linux", "--busybox-usb"],
            check=True, capture_output=True, text=True, timeout=30)
        manifest = json.loads(output.with_suffix(".img.json").read_text())
        self.assertTrue(manifest["busybox_usb_diagnostic"])
        self.assertFalse(manifest["early_firmware_only"])
        self.assertIn("rdinit=/init", manifest["cmdline"])
        self.assertNotIn("root=", manifest["cmdline"])
        self.assertNotIn("systemd", manifest["cmdline"])
        data = output.read_bytes()
        page_size = struct.unpack_from("<I", data, 36)[0]
        kernel_size = struct.unpack_from("<I", data, 8)[0]
        ramdisk_size = struct.unpack_from("<I", data, 16)[0]
        offset = page_size + (kernel_size + page_size - 1) // page_size * page_size
        archive = gzip.decompress(data[offset:offset + ramdisk_size])
        listing = subprocess.run(["cpio", "--list", "--quiet"], input=archive,
                                 check=True, capture_output=True, timeout=10)
        names = set(listing.stdout.decode().splitlines())
        self.assertIn("init", names)
        self.assertIn("bin/busybox", names)
        self.assertIn("bin/sh", names)
        self.assertIn("bin/sleep", names)
        self.assertIn("bin/mount", names)
        self.assertIn("bin/switch_root", names)
        applets = {f"bin/{name}" for name in (
            "blkid", "cat", "cp", "date", "dmesg", "getty", "grep", "insmod",
            "ln", "mkdir", "mknod", "mount", "pgrep", "pkill", "rmmod", "sed", "seq",
            "setsid", "sh", "sleep", "switch_root", "sync", "tail", "tee", "tr")}
        self.assertFalse(names - {".", "init", "bin", "bin/busybox", "lib"} - applets - {
            name for name in names if name == "lib/firmware" or name.startswith("lib/firmware/")})
        extracted = subprocess.run(["cpio", "--extract", "--to-stdout", "init"],
                                   input=archive, check=True, capture_output=True, timeout=10)
        self.assertEqual(extracted.stdout, BUSYBOX_INIT.read_bytes())
        fixture = self.work / "busybox-root"
        fixture.mkdir()
        subprocess.run(["cpio", "--extract", "--make-directories", "--no-absolute-filenames"],
                       input=archive, check=True, capture_output=True, cwd=fixture, timeout=10)
        for applet in ("sleep", "mount", "switch_root"):
            self.assertEqual(os.readlink(fixture / "bin" / applet), "busybox")
        if shutil.which("qemu-aarch64-static"):
            shutil.copy2(shutil.which("qemu-aarch64-static"), fixture / "qemu-aarch64-static")
            result = subprocess.run([
                "bash", str(ROOT / "scripts/pecm30-rootfs-rootless.sh"),
                "chroot", str(fixture), "/qemu-aarch64-static", "/bin/sh", "-c",
                "/bin/busybox mkdir /probe && /bin/busybox sleep 0 && "
                "/bin/busybox printf 'BOOTSTRAP_WITHOUT_PROC_OK\\n'"],
                check=True, capture_output=True, text=True, timeout=15)
            self.assertIn("BOOTSTRAP_WITHOUT_PROC_OK", result.stdout)
            self.assertFalse((fixture / "proc").exists())

    def test_busybox_init_can_switch_to_the_disk_rootfs(self):
        for command in ("cpio", "mkbootimg", "fdtget", "fdtput", "dtc", "readelf"):
            if not shutil.which(command):
                self.skipTest(f"BusyBox image packaging needs {command}")
        if not (ROOT / "linux/out/second/arch/arm64/boot/Image").is_file():
            self.skipTest("built PECM30 kernel is required")
        init = self.work / "pre-rootfs-init"
        init.write_text("#!/bin/sh\nexec switch_root /newroot /sbin/init\n")
        output = self.work / "pre-rootfs.img"
        subprocess.run([
            sys.executable, str(ROOT / "scripts/build-pecm30-rootfs-boot.py"), str(output),
            "--root-partlabel", "linux", "--busybox-init", str(init)],
            check=True, capture_output=True, text=True, timeout=30)
        manifest = json.loads(output.with_suffix(".img.json").read_text())
        self.assertEqual(manifest["busybox_init"], str(init))
        self.assertFalse(manifest["early_firmware_only"])
        self.assertIn("rdinit=/init", manifest["cmdline"])
        self.assertIn("root=PARTLABEL=linux", manifest["cmdline"])
        self.assertNotIn("init=/sbin/init", manifest["cmdline"])
        data = output.read_bytes()
        page_size = struct.unpack_from("<I", data, 36)[0]
        kernel_size = struct.unpack_from("<I", data, 8)[0]
        ramdisk_size = struct.unpack_from("<I", data, 16)[0]
        offset = page_size + (kernel_size + page_size - 1) // page_size * page_size
        archive = gzip.decompress(data[offset:offset + ramdisk_size])
        listing = subprocess.run(["cpio", "--list", "--quiet"], input=archive,
                                 check=True, capture_output=True, timeout=10)
        names = set(listing.stdout.decode().splitlines())
        self.assertIn("init", names)
        self.assertIn("bin/busybox", names)
        self.assertIn("bin/sh", names)


class ScpEarlyInitTests(unittest.TestCase):
    def test_pre_rootfs_init_unbinds_early_gadget_before_switch_root(self):
        source = SCP_EARLY_INIT.read_text()
        self.assertIn("early_gadget=/sys/kernel/config/usb_gadget/pecm30_early", source)
        self.assertIn('printf \'\\n\' > "$early_gadget/UDC"', source)
        self.assertNotIn("--install", source)
        self.assertLess(source.index("stop_temporary_acm_shell()"),
                        source.index("exec switch_root"))


class BusyboxGadgetTests(GadgetFixture, unittest.TestCase):
    def run_connection_status(self, repeat=False):
        source = BUSYBOX_INIT.read_text()
        functions = source.split("connection_status()\n", 1)[1].split(
            '\nlog "PID 1 ready;', 1)[0]
        script = ("connection_status()\n" + functions).replace(
            "/sys/", str(self.sysfs) + "/")
        runtime = self.work / "run"
        runtime.mkdir(exist_ok=True)
        interrupts = self.work / "interrupts"
        if not interrupts.exists():
            interrupts.write_text("")
        script = script.replace("/run/", str(runtime) + "/")
        script = script.replace("/proc/interrupts", str(interrupts))
        script = script.replace("/bin/busybox ", "")
        script += '\nlog() { printf "%s\\n" "$*"; }; connection_status\n'
        if repeat:
            trace = self.sysfs / "kernel/debug/usb/tcpm-mt6360-tcpc.6.auto/log"
            script += f': > "{trace}"; connection_status\n'
        return subprocess.run(["sh", "-c", script], capture_output=True,
                              text=True, timeout=5)

    def typec_port(self):
        port = self.sysfs / "class/typec/port0"
        port.mkdir(parents=True)
        (port / "data_role").write_text("device\n")
        return port

    def test_connection_status_distinguishes_missing_port_and_missing_partner(self):
        result = self.run_connection_status()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Type-C port unavailable", result.stdout)
        self.assertIn("TCPC IRQ: unavailable", result.stdout)
        self.assertIn("TCPM debug log unavailable", result.stdout)
        self.typec_port()
        result = self.run_connection_status()
        self.assertIn("port0 partner=absent", result.stdout)
        self.assertNotIn("Type-C port unavailable", result.stdout)

    def test_connection_status_reports_partner_and_preserves_zero_irq_counts(self):
        port = self.typec_port()
        port.with_name("port0-partner").mkdir()
        (self.work / "interrupts").write_text(
            "123: 0 0 0 0 MT65xx 9 Level mt6360-tcpc.6.auto\n")
        result = self.run_connection_status()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("port0 partner=present", result.stdout)
        self.assertIn("TCPC IRQ: 123: 0 0 0 0 MT65xx 9 Level mt6360-tcpc.6.auto",
                      result.stdout)
        self.assertNotIn("TCPC IRQ: unavailable", result.stdout)
        self.assertEqual((port / "data_role").read_text(), "device\n")

    def test_connection_status_caches_consumed_tcpm_log_with_bounded_history(self):
        trace = self.sysfs / "kernel/debug/usb/tcpm-mt6360-tcpc.6.auto/log"
        trace.parent.mkdir(parents=True)
        trace.write_text("".join(f"state change {number}\n" for number in range(300)))
        result = self.run_connection_status(repeat=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("TCPM state change 299"), 2)
        history = self.work / "run/tcpm-mt6360-tcpc.6.auto.log"
        self.assertEqual(len(history.read_text().splitlines()), 256)
        self.assertNotIn("TCPM state change 295", result.stdout)

    def run_gadget(self, action="start"):
        self.gadget = self.sysfs / "kernel/config/usb_gadget/pecm30-busybox"
        self.gadget.mkdir(exist_ok=True)
        if not (self.gadget / "UDC").exists():
            (self.gadget / "UDC").touch()
        source = BUSYBOX_INIT.read_text()
        functions = source.split("usb_phase()\n", 1)[1].split(
            '\nlog "PID 1 ready;', 1)[0]
        script = ("usb_phase()\n" + functions).replace("/sys/", str(self.sysfs) + "/")
        runtime = self.work / "run"
        runtime.mkdir(exist_ok=True)
        script = script.replace("/run/", str(runtime) + "/")
        script = script.replace("/bin/busybox ", "")
        script += '\nlog() { printf "%s\\n" "$*"; }; setup_usb\n'
        result = subprocess.run(["sh", "-c", script],
                                env=os.environ | {"PATH": f"{self.bindir}:{os.environ['PATH']}"},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(self.role.read_text(), "device\n")
        return result

    def test_binding_creates_acm_links_and_preserves_serial(self):
        self.controller()
        result = self.run_gadget()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.gadget / "UDC").read_text(), "11201000.usb\n")
        self.assertEqual((self.gadget / "strings/0x409/serialnumber").read_text(),
                         "PECM30TEST000001\n")
        self.assertTrue((self.gadget / "configs/c.1/acm.usb0").is_symlink())
        self.assertFalse((self.gadget / "functions/ecm.usb0").exists())
        self.assertIn("ACM bound", result.stdout)
        self.assertEqual((self.work / "run/usb-phase").read_text(), "bound\n")

    def test_missing_udc_is_distinct_from_function_creation_failure(self):
        result = self.run_gadget()
        self.assertEqual(result.returncode, 1)
        self.assertIn("UDC unavailable", result.stdout)
        self.assertNotIn("ACM bound", result.stdout)

    def test_busybox_init_has_no_block_mounts_or_role_writes(self):
        source = BUSYBOX_INIT.read_text()
        self.assertNotIn("/dev/watchdog", source)
        self.assertNotRegex(source, r"mount\s+.*\bext4\b")
        self.assertNotRegex(source, r">\s*[^\n]*(?:usb_role|/role)")
        self.assertNotIn("/sbin/init", source)
        self.assertNotIn("--install", source)
        self.assertIn("/bin/busybox sleep 10", source)
        subprocess.run(["sh", "-n", str(BUSYBOX_INIT)], check=True, timeout=10)

    def test_failed_acm_creation_preserves_phase_without_claiming_binding(self):
        gadget = self.sysfs / "kernel/config/usb_gadget/pecm30-busybox"
        (gadget / "functions").mkdir(parents=True)
        (gadget / "functions/acm.usb0").touch()
        self.controller()
        result = self.run_gadget()
        self.assertEqual(result.returncode, 1)
        self.assertEqual((self.work / "run/usb-phase").read_text(), "create-acm\n")
        self.assertNotIn("ACM bound", result.stdout)


if __name__ == "__main__":
    unittest.main()
