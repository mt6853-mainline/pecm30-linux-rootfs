#!/usr/bin/env python3
"""Check the low-traffic profile and MT6297 descriptor helpers without a modem."""

import configparser
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "rootfs/archlinuxarm/etc/NetworkManager/system-connections/pecm30-cmnet-manual.nmconnection"
HEADER = ROOT / "out/pecm30-dpmaif/pecm30-dpmaif-format.h"
VENDOR = ROOT / "reference/oppo-kernel-mt6853/drivers/misc/mediatek/eccci/hif/ccci_hif_dpmaif.h"
OUTPUT = ROOT / "out/pecm30-dpmaif/tests"


def vendor_struct(source, name):
    matches = re.findall(rf"struct {name}\s*\{{.*?\n\}};", source, re.S)
    if not matches:
        raise ValueError(f"missing official descriptor: {name}")
    return re.sub(r"/\*.*?\*/", "", matches[-1], flags=re.S).replace(name, f"vendor_{name}")


class CellularPreparationTests(unittest.TestCase):
    def test_manual_metered_profile(self):
        profile = configparser.ConfigParser(interpolation=None)
        profile.read(PROFILE)
        self.assertEqual(profile["connection"]["type"], "gsm")
        self.assertFalse(profile.getboolean("connection", "autoconnect"))
        self.assertEqual(profile.getint("connection", "metered"), 1)
        self.assertEqual(profile["gsm"]["apn"], "cmnet")
        self.assertTrue(profile.getboolean("gsm", "home-only"))
        self.assertFalse(profile.getboolean("gsm", "auto-config"))
        self.assertEqual(profile["gsm"]["network-id"], "46000")
        for property_name in ("never-default", "ignore-auto-routes", "ignore-auto-dns"):
            self.assertTrue(profile.getboolean("ipv4", property_name))
        self.assertEqual(profile["ipv6"]["method"], "disabled")
        builder = (ROOT / "scripts/build-pecm30-rootfs.sh").read_text()
        self.assertIn(f'chmod 0600 "$target/etc/NetworkManager/system-connections/{PROFILE.name}"', builder)

    def test_no_data_activation(self):
        source = (ROOT / "out/pecm30-modemmanager/mm-plugin-pecm30.c").read_text()
        start = source.index("create_bearer (MMIfaceModem")
        end = source.index("static MMBaseBearer *", start)
        self.assertIn("mm_bearer_pecm30_new", source[start:end])
        self.assertNotIn("mm_base_modem_at_command", source[start:end])

    def run_descriptor_checks(self, compiler, flags, runner=()):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        vendor = VENDOR.read_text()
        names = ("dpmaif_drb_msg", "dpmaif_drb_pd", "dpmaif_bat_t",
                 "dpmaifq_normal_pit", "dpmaifq_msg_pit")
        header = re.sub(r"^#include <.*>\n", "", HEADER.read_text(), flags=re.M)
        with tempfile.TemporaryDirectory(prefix="native-", dir=OUTPUT) as directory:
            directory = Path(directory)
            (directory / "format.inc").write_text(header)
            (directory / "vendor.inc").write_text("\n".join(vendor_struct(vendor, name) for name in names))
            binary = directory / "test-format"
            subprocess.run([compiler, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", *flags,
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-dpmaif-format.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([*runner, str(binary)], check=True)

    def test_actual_mt6297_descriptors(self):
        self.run_descriptor_checks("cc", ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"])

    @unittest.skipUnless(shutil.which("aarch64-linux-gnu-gcc") and shutil.which("qemu-aarch64-static"),
                         "AArch64 compiler and QEMU required")
    def test_aarch64_mt6297_descriptors(self):
        self.run_descriptor_checks("aarch64-linux-gnu-gcc", ["-static"], ["qemu-aarch64-static"])


if __name__ == "__main__":
    unittest.main()
