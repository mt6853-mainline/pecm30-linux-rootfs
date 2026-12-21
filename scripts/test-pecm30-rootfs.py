#!/usr/bin/env python3
"""Exercise rootless ext4 ownership, symlinks, xattrs and sparse conversion."""

import hashlib
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]


def run(*arguments, **kwargs):
    return subprocess.run([str(argument) for argument in arguments], check=True,
                          text=True, capture_output=True, **kwargs)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fixture(destination):
    destination.mkdir()
    (destination / "etc").mkdir()
    (destination / "etc/pecm30-rootfs-build-info").write_text("device=pecm30\nprofile=test-fixture\n")
    (destination / "root-owned").write_text("rootfs ownership fixture\n")
    os.setxattr(destination / "root-owned", "user.pecm30-test", b"preserved")
    (destination / "home/alarm").mkdir(parents=True)
    alarm_file = destination / "home/alarm/user-owned"
    alarm_file.write_text("alarm ownership fixture\n")
    alarm_file.chmod(0o640)
    os.chown(alarm_file, 1000, 1000)
    (destination / "fixture-link").symlink_to("root-owned")


class RootfsImageTest(unittest.TestCase):
    def test_ucm_lookup_uses_alsa_driver_and_long_card_name(self):
        directory = PROJECT / "rootfs/archlinuxarm/usr/share/alsa/ucm2"
        configuration = directory / "conf.d/mt8192_mt6359/mt6853_mt6359.conf"
        self.assertIn('Include.pecm30.File "/MediaTek/mt6853-mt6359/mt6853-mt6359.conf"',
                      configuration.read_text())
        self.assertTrue((directory / "MediaTek/mt6853-mt6359/mt6853-mt6359.conf").is_file())
        self.assertIn("alsa-utils", (PROJECT / "scripts/configs/pecm30-rootfs-base.packages").read_text().splitlines())

    def test_ucm_verb_restores_capture_path_before_pcm_probing(self):
        configuration = (PROJECT / "rootfs/archlinuxarm/usr/share/alsa/ucm2/MediaTek/mt6853-mt6359/HiFi.conf").read_text()
        verb = configuration.split('SectionDevice."Speaker"', 1)[0]
        self.assertLess(verb.index('disdevall ""'), verb.index("ADC_R_Mux"))
        for route in ("ADC_R_Mux", "PGA_R_Mux", "MISO1_MUX", "UL1_CH2 ADDA_UL_CH2"):
            self.assertIn(route, verb)

    def test_overlay_helpers_in_both_binary_directories_are_executable(self):
        builder = (PROJECT / "scripts/build-pecm30-rootfs.sh").read_text()
        permission_command = next(line for line in builder.splitlines()
                                  if line.startswith('find "$target/usr/local/'))
        work_parent = PROJECT / "out/rootfs-validation"
        work_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_parent) as directory:
            work = Path(directory)
            helpers = [work / "usr/local" / binary_directory / "pecm30-fixture"
                       for binary_directory in ("bin", "sbin")]
            for helper in helpers:
                helper.parent.mkdir(parents=True)
                helper.write_text("#!/bin/sh\nexit 0\n")
                helper.chmod(0o644)
            subprocess.run(["bash", "-c", f"target={shlex.quote(str(work))}\n" +
                            permission_command], check=True)
            for helper in helpers:
                self.assertEqual(helper.stat().st_mode & 0o777, 0o755)

    def test_builtin_panfrost_requires_metadata_not_a_loadable_module(self):
        builder = (PROJECT / "scripts/build-pecm30-rootfs.sh").read_text()
        prefix = "if grep -qx 'CONFIG_DRM_PANFROST=y'"
        check = prefix + builder.split(prefix, 1)[1].split("for option in ", 1)[0]
        work_parent = PROJECT / "out/rootfs-validation"
        work_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_parent) as directory:
            work = Path(directory)
            (work / ".config").write_text("CONFIG_DRM_PANFROST=y\n")
            metadata = work / "modules.builtin"
            for contents, expected in (("kernel/drivers/gpu/drm/panfrost/panfrost.ko\n", 0),
                                       ("kernel/drivers/other.ko\n", 1)):
                with self.subTest(contents=contents):
                    metadata.write_text(contents)
                    result = subprocess.run([
                        "bash", "-c", "set -euo pipefail\n" +
                        f"kernel_out={shlex.quote(str(work))}\n" +
                        f"modules={shlex.quote(str(work))}\n" + check],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected, result.stderr)

    def cached_replay(self, *, signature=True, installed_version="1-1", missing_required=False):
        builder = (PROJECT / "scripts/build-pecm30-rootfs.sh").read_text()
        prefix = "if [[ -n $package_snapshot ]]; then\n"
        replay = prefix + builder.split(prefix, 1)[1].split(
            '\nrm -rf "$target/usr/lib/modules"', 1)[0]
        work_parent = PROJECT / "out/rootfs-validation"
        work_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_parent) as directory:
            work = Path(directory)
            cache = work / "var/cache/pacman/pkg"
            cache.mkdir(parents=True)
            (work / "etc").mkdir()
            (work / "run").mkdir()
            package = cache / "demo-1-1-any.pkg.tar.xz"
            package.touch()
            if signature:
                package.with_suffix(package.suffix + ".sig").write_text("fixture signature")
            snapshot = work / "snapshot"
            snapshot.write_text("demo 1-1\n")
            calls = work / "calls"
            harness = ("set -euo pipefail\n" +
                       f"target={shlex.quote(str(work))}\n" +
                       f"package_snapshot={shlex.quote(str(snapshot))}\n" +
                       "packages=(demo)\n" +
                       "in_root() {\n" +
                       f"  printf '%s\\n' \"$*\" >>{shlex.quote(str(calls))}\n" +
                       f"  if [[ $* == 'pacman -Q' ]]; then echo 'demo {installed_version}'; fi\n" +
                       ("  if [[ $* == 'pacman -Q demo' ]]; then return 1; fi\n"
                        if missing_required else "") +
                       "}\n" + replay)
            result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True)
            commands = calls.read_text() if calls.exists() else ""
            self.assertNotIn("-Syu", commands)
            return result, commands

    def test_offline_replay_refuses_missing_detached_signature(self):
        result, commands = self.cached_replay(signature=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing package signature", result.stderr)
        self.assertEqual(commands, "")

    def test_offline_replay_requires_exact_installed_snapshot(self):
        result, commands = self.cached_replay(installed_version="2-1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("demo 2-1", result.stdout)

    def test_offline_replay_refuses_missing_required_packages(self):
        result, commands = self.cached_replay(missing_required=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("required rootfs package missing", result.stderr)
        self.assertIn("pacman -Q demo", commands)

    def test_offline_replay_uses_local_config_and_accepts_matching_snapshot(self):
        result, commands = self.cached_replay()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--config /run/pecm30-offline-pacman.conf -U", commands)

    def test_early_firmware_ramdisk_is_reproducible(self):
        specification = importlib.util.spec_from_file_location(
            "pecm30_rootfs_boot", PROJECT / "scripts/build-pecm30-rootfs-boot.py")
        boot_builder = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(boot_builder)
        work_parent = PROJECT / "out/rootfs-validation"
        work_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_parent) as directory:
            work = Path(directory)
            firmware = work / "firmware"
            firmware.mkdir()
            (firmware / "example.bin").write_bytes(b"firmware archive fixture")
            (work / "first").mkdir()
            (work / "second").mkdir()
            first = boot_builder.package_firmware(firmware, work / "first")
            os.utime(firmware, (1234567890, 1234567890))
            second = boot_builder.package_firmware(firmware, work / "second")
            self.assertEqual(checksum(first), checksum(second))

    def test_rootless_image_preserves_filesystem_and_rejects_overwrite(self):
        work_parent = PROJECT / "out/rootfs-validation"
        work_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_parent) as directory:
            work = Path(directory)
            rootfs = work / "fixture"
            release = work / "release"
            wrapper = PROJECT / "scripts/pecm30-rootfs-rootless.sh"
            run("bash", wrapper, sys.executable, Path(__file__).resolve(), "--make-fixture", rootfs)
            environment = os.environ | {"IMAGE_MIN_FREE_MIB": "16", "ZSTD_LEVEL": "1", "ZSTD_THREADS": "1"}
            run("bash", wrapper, "bash", PROJECT / "scripts/package-pecm30-rootfs-image.sh",
                rootfs, release, env=environment)
            raw = release / "pecm30-rootfs.ext4.img"
            sparse = release / "pecm30-rootfs.ext4.sparse.img"
            root_stat = run("debugfs", "-R", "stat /root-owned", raw).stdout
            alarm_stat = run("debugfs", "-R", "stat /home/alarm/user-owned", raw).stdout
            link_stat = run("debugfs", "-R", "stat /fixture-link", raw).stdout
            attributes = run("debugfs", "-R", "ea_list /root-owned", raw).stdout
            self.assertRegex(root_stat, r"User:\s+0\s+Group:\s+0")
            self.assertRegex(alarm_stat, r"User:\s+1000\s+Group:\s+1000")
            self.assertIn("0640", alarm_stat)
            self.assertIn('"root-owned"', link_stat)
            self.assertIn("user.pecm30-test", attributes)
            restored = work / "restored.img"
            run("simg2img", sparse, restored)
            self.assertEqual(checksum(raw), checksum(restored))
            unpacked_sparse = work / "unpacked.sparse.img"
            run("zstd", "-d", release / "pecm30-rootfs.ext4.sparse.img.zst", "-o", unpacked_sparse)
            self.assertEqual(checksum(sparse), checksum(unpacked_sparse))
            run("sha256sum", "--check", "SHA256SUMS", cwd=release)
            retry = subprocess.run(
                ["bash", str(wrapper), "bash", str(PROJECT / "scripts/package-pecm30-rootfs-image.sh"),
                 str(rootfs), str(release)], env=environment, capture_output=True, text=True)
            self.assertNotEqual(retry.returncode, 0)
            self.assertIn("release directory must be new", retry.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--make-fixture":
        fixture(Path(sys.argv[2]))
    else:
        unittest.main()
