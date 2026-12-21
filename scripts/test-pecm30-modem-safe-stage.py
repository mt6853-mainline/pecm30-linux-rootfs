#!/usr/bin/env python3
"""Host-only guards for the safe-rootfs LK handover image builder."""

from pathlib import Path
import importlib.util
import json
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "stage_builder", ROOT / "scripts/build-pecm30-modem-lk-release-boot.py")
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)
OUTPUT = ROOT / "out/pecm30-lte-reference-20261209"


def tree_properties(path):
    result = {}
    pending = ["/"]
    while pending:
        node = pending.pop()
        properties = subprocess.check_output(["fdtget", "-p", str(path), node], text=True)
        for name in properties.splitlines():
            result[node, name] = subprocess.check_output([
                "fdtget", "-t", "bx", str(path), node, name], text=True).split()
        children = subprocess.check_output(["fdtget", "-l", str(path), node], text=True)
        pending.extend(node.rstrip("/") + "/" + child for child in children.splitlines())
    return result


class SafeStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUTPUT.mkdir(parents=True, exist_ok=True)

    def test_pinned_payloads_and_missing_first_stage(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        self.assertEqual(BUILDER.sha256(image), BUILDER.SAFE_INPUT_SHA256)
        header = BUILDER.parse_header(image)
        self.assertEqual(header["tags_addr"], BUILDER.REAL_DTB_DST)
        self.assertGreater(header["dtb_size"], BUILDER.BOOTSTRAP_SIZE)
        kernel = image[header["kernel_off"]:header["kernel_off"] + header["kernel_size"]]
        ramdisk = image[header["ramdisk_off"]:header["ramdisk_off"] + header["ramdisk_size"]]
        self.assertEqual(BUILDER.sha256(kernel),
                         "428d0385873ae8cac773e4009975fcdf8ece57697d2328e4de0ff120081782fe")
        self.assertEqual(BUILDER.sha256(ramdisk),
                         "d205bc10f5b80c70568783e21687523527d448a6e6f054a0d4a6162178683070")

    def test_dtb_adds_only_reserved_lk_page(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(image)
        dtb = image[header["dtb_off"]:header["dtb_off"] + header["dtb_size"]]
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            directory = Path(directory)
            original = directory / "before.dtb"
            original.write_bytes(dtb)
            before = tree_properties(original)
            modified = BUILDER.reserve_lk_export(dtb, directory)
            after = tree_properties(directory / "real.dtb")
            self.assertEqual(set(after) - set(before), {
                (BUILDER.LK_EXPORT_NODE, "reg"), (BUILDER.LK_EXPORT_NODE, "no-map")})
            self.assertEqual({key: after[key] for key in before}, before)
            self.assertEqual(after[BUILDER.LK_EXPORT_NODE, "reg"],
                             [f"{value:x}" for value in struct.pack(">QQ", 0x4c5d3000, 0x1000)])
            self.assertEqual(after[BUILDER.LK_EXPORT_NODE, "no-map"], [])
            with self.assertRaises(ValueError):
                BUILDER.reserve_lk_export(modified, directory)

    def test_invalid_reserved_memory_rejected_without_write(self):
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory, \
                patch.object(BUILDER.subprocess, "check_output", return_value="1\n"), \
                patch.object(BUILDER.subprocess, "run") as command:
            with self.assertRaises(ValueError):
                BUILDER.reserve_lk_export(b"fixture", Path(directory))
            command.assert_not_called()

    def test_full_nc_smem_changes_only_its_size(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(image)
        dtb = image[header["dtb_off"]:header["dtb_off"] + header["dtb_size"]]
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            directory = Path(directory)
            original = directory / "original.dtb"
            original.write_bytes(dtb)
            before = tree_properties(original)
            modified = BUILDER.reserve_lk_export(dtb, directory)
            modified = BUILDER.reserve_full_md_smem(modified, directory)
            after = tree_properties(directory / "real.dtb")
            changed = {key for key in before if before[key] != after[key]}
            self.assertEqual(changed, {(BUILDER.MD_NC_NODE, "reg")})
            self.assertEqual(after[BUILDER.MD_NC_NODE, "reg"],
                             [f"{value:x}" for value in struct.pack(">QQ", 0x8e000000, 0xb00000)])
            self.assertEqual(after[BUILDER.MD_NC_NODE, "no-map"], [])
            self.assertEqual(set(after) - set(before), {
                (BUILDER.LK_EXPORT_NODE, "reg"), (BUILDER.LK_EXPORT_NODE, "no-map")})
            with self.assertRaisesRegex(ValueError, "pinned 3 MiB"):
                BUILDER.reserve_full_md_smem(modified, directory)

    def test_unsafe_nc_smem_never_expanded(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(image)
        dtb = image[header["dtb_off"]:header["dtb_off"] + header["dtb_size"]]
        mutations = (
            ["-t", "x", BUILDER.MD_NC_NODE, "reg", "0", "8e100000", "0", "300000"],
            ["-t", "x", BUILDER.MD_NC_NODE, "reg", "0", "8e000000", "0", "200000"],
            ["-t", "s", BUILDER.MD_NC_NODE, "compatible", "other"],
            [BUILDER.MD_NC_NODE, "reusable"],
            ["-t", "s", BUILDER.MD_NC_NODE, "status", "disabled"],
            ["-t", "x", BUILDER.MD_NC_NODE, "no-map", "1"],
        )
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            directory = Path(directory)
            path = directory / "real.dtb"
            for mutation in mutations:
                with self.subTest(mutation=mutation):
                    path.write_bytes(dtb)
                    option_count = 2 if mutation[0] == "-t" else 0
                    subprocess.run(["fdtput", *mutation[:option_count], str(path),
                                    *mutation[option_count:]], check=True)
                    invalid = path.read_bytes()
                    with self.assertRaises(ValueError):
                        BUILDER.reserve_full_md_smem(invalid, directory)
                    self.assertEqual(path.read_bytes(), invalid)

    def test_source_dts_preserves_full_nc_smem(self):
        source = (ROOT / "linux/arch/arm64/boot/dts/mediatek/mt6853-pecm30.dts").read_text()
        node = source.split("ap_md_nc_smem: md-nc-smem@8e000000 {", 1)[1].split("};", 1)[0]
        self.assertIn("reg = <0x0 0x8e000000 0x0 0xb00000>;", node)
        self.assertIn("no-map;", node)

    def test_full_reserve_image_has_all_expected_modem_reservations(self):
        manifest = OUTPUT / "safe-lk-full-md/manifest.json"
        if not manifest.exists():
            self.skipTest("build the full-MD-reservation candidate first")
        metadata = json.loads(manifest.read_text())
        image = (ROOT / metadata["output"]).read_bytes()
        self.assertEqual(BUILDER.sha256(image), metadata["output_sha256"])
        self.assertTrue(metadata["md_nc_reservation_expanded"])
        self.assertEqual(metadata["md_nc_reservation_size"], 0xb00000)
        offset = int(metadata["real_dtb_src"], 16) - BUILDER.DOWNLOAD_BASE
        dtb = image[offset:offset + metadata["real_dtb_size"]]
        spec = importlib.util.spec_from_file_location("bootinfo", ROOT / "scripts/pecm30-modem-bootinfo.py")
        bootinfo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bootinfo)
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            path = Path(directory) / "candidate.dtb"
            path.write_bytes(dtb)
            properties = tree_properties(path)
            for name, (base, size, compatible) in bootinfo.RESERVATIONS.items():
                with self.subTest(name=name):
                    node = "/reserved-memory/" + name
                    self.assertEqual(properties[node, "reg"],
                                     [f"{value:x}" for value in struct.pack(">QQ", base, size)])
                    self.assertEqual(properties[node, "no-map"], [])
                    self.assertNotIn((node, "reusable"), properties)
                    if compatible is not None:
                        self.assertEqual(subprocess.check_output([
                            "fdtget", "-t", "s", str(path), node, "compatible"], text=True).strip(),
                                         compatible)
        original = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(original)
        for name in ("kernel", "ramdisk"):
            start, size = header[name + "_off"], header[name + "_size"]
            self.assertEqual(image[start:start + size], original[start:start + size])

    def test_tampered_input_never_builds(self):
        source = MagicMock()
        source.read_bytes.return_value = b"tampered boot image"
        with patch.object(BUILDER, "SAFE_INPUT", source), \
                patch.object(BUILDER.subprocess, "run") as command, \
                patch("sys.argv", ["builder", "--safe-rootfs"]):
            with self.assertRaisesRegex(ValueError, "input boot image SHA256 mismatch"):
                BUILDER.main()
            command.assert_not_called()

    def test_radio_policy_changes_only_matching_header_and_chosen_bootargs(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(image)
        dtb = image[header['dtb_off']:header['dtb_off'] + header['dtb_size']]
        output_header = bytearray(image[:BUILDER.PAGE_SIZE])
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            directory = Path(directory)
            path = directory / 'before.dtb'
            path.write_bytes(dtb)
            before = tree_properties(path)
            updated = BUILDER.enable_radio_policy(output_header, dtb, directory)
            after = tree_properties(directory / 'real.dtb')
            self.assertEqual({key for key in before if before[key] != after[key]}, {('/chosen', 'bootargs')})
            self.assertEqual(set(before), set(after))
            cmdline = bytes(output_header[0x40:0x240]).split(b'\0')[0].decode()
            self.assertEqual(cmdline.split().count('pecm30.radio=1'), 1)
            self.assertEqual(subprocess.check_output([
                'fdtget', '-t', 's', str(directory / 'real.dtb'), '/chosen', 'bootargs'], text=True).strip(), cmdline)
            self.assertEqual(output_header[:0x40], image[:0x40])
            self.assertEqual(output_header[0x240:], image[0x240:BUILDER.PAGE_SIZE])
            with self.assertRaisesRegex(ValueError, 'already contains'):
                BUILDER.enable_radio_policy(output_header, updated, directory)

    def test_radio_policy_rejects_unsafe_builder_combinations(self):
        for flags in (['--enable-radio'], ['--enable-radio', '--safe-rootfs', '--skip-release']):
            with patch('sys.argv', ['builder', *flags]), patch.object(BUILDER, 'parse_header') as parse:
                with self.assertRaises(ValueError):
                    BUILDER.main()
                parse.assert_not_called()

    def test_radio_policy_rejects_mismatch_and_long_command_line_before_header_write(self):
        image = BUILDER.SAFE_INPUT.read_bytes()
        header = bytearray(image[:BUILDER.PAGE_SIZE])
        for response, limit in (('different bootargs', False), ('', True)):
            changed = bytearray(header)
            if limit:
                changed[0x40:0x240] = b'x' * 511 + b'\0'
            original = bytes(changed)
            with tempfile.TemporaryDirectory(dir=OUTPUT) as directory, \
                    patch.object(BUILDER.subprocess, 'check_output', return_value=response), \
                    patch.object(BUILDER.subprocess, 'run') as write:
                with self.assertRaises(ValueError):
                    BUILDER.enable_radio_policy(changed, b'fixture', Path(directory))
                self.assertEqual(changed, original)
                write.assert_not_called()

    def test_existing_output_never_overwritten(self):
        with tempfile.TemporaryDirectory(dir=OUTPUT) as directory:
            image = Path(directory) / "existing.img"
            manifest = Path(directory) / "existing.json"
            image.write_bytes(b"keep existing image")
            with patch.object(BUILDER.subprocess, "run") as command, \
                    patch("sys.argv", ["builder", "--safe-rootfs", "--output", str(image),
                                       "--manifest", str(manifest)]):
                with self.assertRaises(FileExistsError):
                    BUILDER.main()
                self.assertEqual(image.read_bytes(), b"keep existing image")
                self.assertFalse(manifest.exists())
                command.assert_not_called()

    def test_new_image_keeps_safe_kernel_and_ramdisk(self):
        manifest = OUTPUT / "safe-lk-stage/manifest.json"
        if not manifest.exists():
            self.skipTest("build the safe LK-stage candidate first")
        metadata = json.loads(manifest.read_text())
        self.assertTrue(metadata["safe_rootfs"])
        self.assertTrue(metadata["lk_export_added"])
        original = BUILDER.SAFE_INPUT.read_bytes()
        header = BUILDER.parse_header(original)
        generated = (ROOT / metadata["output"]).read_bytes()
        for name in ("kernel", "ramdisk"):
            start, size = header[name + "_off"], header[name + "_size"]
            self.assertEqual(generated[start:start + size], original[start:start + size])
        self.assertEqual(struct.unpack_from("<I", generated, 0x20)[0], BUILDER.TRAMPOLINE_ADDR)
        self.assertEqual(struct.unpack_from("<I", generated, 0x670)[0], 12)


if __name__ == "__main__":
    unittest.main()
