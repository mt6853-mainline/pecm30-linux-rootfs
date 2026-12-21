#!/usr/bin/env python3
"""Host-only checks of original NV protection before modem startup."""

from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("nv_stage_start", ROOT / "scripts/pecm30-md-stage-start.py")
START = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(START)
BOOT_ID = "574cfba2-d429-4db9-aa0c-1486da6f3f68"


@contextmanager
def nv_fixture():
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
        directory = Path(directory)
        device_root = directory / "devices"
        sysfs_root = directory / "sysfs"
        device_root.mkdir()
        sysfs_root.mkdir()
        inventory = directory / "mountinfo"
        mounted = []
        records = {}
        for index, (name, size) in enumerate(START.NV_PARTITIONS.items()):
            (device_root / name).touch()
            major_minor = f"8:{100 + index}"
            sysfs = sysfs_root / major_minor
            sysfs.mkdir()
            (sysfs / "uevent").write_text(f"DEVTYPE=partition\nPARTNAME={name}\n")
            records[name] = {"size": size, "readonly": 0,
                             "metadata": SimpleNamespace(st_mode=stat.S_IFBLK | 0o600,
                                                         st_uid=0, st_rdev=os.makedev(8, 100 + index))}
            if name != "nvram":
                mounted.append(f"{index + 10} 1 {major_minor} / /mnt/{name} ro,relatime - ext4 /dev/{name} ro,norecovery")
        inventory.write_text("\n".join(mounted) + "\n")
        mutations = []

        def descriptor_name(descriptor):
            return Path(os.readlink(f"/proc/self/fd/{descriptor}")).name

        def metadata(descriptor):
            return records[descriptor_name(descriptor)]["metadata"]

        def ioctl(descriptor, operation, buffer, mutate):
            name = descriptor_name(descriptor)
            record = records[name]
            if operation == START.BLKGETSIZE64:
                buffer[0] = record["size"]
            elif operation == START.BLKROGET:
                buffer[0] = record["readonly"]
            elif operation == START.BLKROSET:
                mutations.append((name, buffer[0]))
                if record.get("fail_set"):
                    raise OSError("synthetic BLKROSET failure")
                if not record.get("ignore_set"):
                    record["readonly"] = buffer[0]
            else:
                raise AssertionError("unexpected ioctl")
            return 0

        with patch.object(START, "NV_DEVICE_ROOT", device_root), \
                patch.object(START, "NV_SYSFS_ROOT", sysfs_root), \
                patch.object(START, "NV_MOUNTINFO", inventory), \
                patch.object(START.os, "geteuid", return_value=0), \
                patch.object(START.os, "fstat", side_effect=metadata), \
                patch.object(START.fcntl, "ioctl", side_effect=ioctl), \
                patch.object(START.STAGE.BOOT, "verify_identity") as identity, \
                patch.object(START, "no_existing_owner") as owner:
            yield SimpleNamespace(records=records, mutations=mutations, device_root=device_root,
                                  sysfs_root=sysfs_root, inventory=inventory,
                                  identity=identity, owner=owner)


class NvReadonlyTests(unittest.TestCase):
    def test_all_five_original_partitions_are_protected(self):
        with nv_fixture() as fixture:
            protected = START.protect_nv_partitions(BOOT_ID)
            self.assertEqual(set(protected), {"nvram", "nvdata", "nvcfg", "protect1", "protect2"})
            self.assertEqual(fixture.mutations, [(name, 1) for name in START.NV_PARTITIONS])
            self.assertEqual(sum(record["size"] for record in protected.values()), 176 * 1024 * 1024)
            self.assertTrue(all(record["block_readonly"] for record in protected.values()))
            self.assertTrue(all("descriptor" not in record for record in protected.values()))
            self.assertEqual(fixture.identity.call_count, 3)
            self.assertEqual(fixture.owner.call_count, 2)
            self.assertTrue(all(call.args == (BOOT_ID,) for call in fixture.identity.call_args_list))

    def test_already_readonly_nv_is_not_temporarily_unprotected(self):
        with nv_fixture() as fixture:
            for record in fixture.records.values():
                record["readonly"] = 1
            self.assertEqual(len(START.protect_nv_partitions(BOOT_ID)), 5)
            self.assertEqual(fixture.mutations, [])

    def test_readonly_pinned_descriptors_are_closed(self):
        real_open = os.open
        real_close = os.close
        with nv_fixture(), patch.object(START.os, "open", wraps=real_open) as opened, \
                patch.object(START.os, "close", wraps=real_close) as closed:
            START.protect_nv_partitions(BOOT_ID)
            self.assertEqual(opened.call_count, 5)
            self.assertEqual(closed.call_count, 5)
            for call in opened.call_args_list:
                self.assertEqual(call.args[1], os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)

    def test_identity_and_existing_owner_fail_before_flags(self):
        for boundary in ("identity", "owner"):
            with nv_fixture() as fixture, patch.object(START.os, "open") as opened:
                getattr(fixture, boundary).side_effect = ValueError("unsafe startup identity")
                with self.assertRaises(ValueError):
                    START.protect_nv_partitions(BOOT_ID)
                opened.assert_not_called()
                self.assertEqual(fixture.mutations, [])
        with nv_fixture() as fixture, patch.object(START.os, "geteuid", return_value=1000):
            with self.assertRaisesRegex(ValueError, "root required"):
                START.protect_nv_partitions(BOOT_ID)
            fixture.identity.assert_not_called()

    def test_changed_identity_after_inventory_never_changes_flags(self):
        with nv_fixture() as fixture:
            fixture.identity.side_effect = [None, ValueError("target changed")]
            with self.assertRaises(ValueError):
                START.protect_nv_partitions(BOOT_ID)
            self.assertEqual(fixture.mutations, [])

    def test_size_and_label_fail_before_any_block_is_changed(self):
        for failure in ("size", "label", "duplicate-label", "missing"):
            with nv_fixture() as fixture:
                if failure == "size":
                    fixture.records["protect2"]["size"] -= 512
                elif failure == "missing":
                    (fixture.device_root / "protect2").unlink()
                else:
                    contents = "PARTNAME=protect1\n" if failure == "label" else "PARTNAME=protect2\nPARTNAME=protect2\n"
                    (fixture.sysfs_root / "8:104/uevent").write_text(contents)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    START.protect_nv_partitions(BOOT_ID)
                self.assertEqual(fixture.mutations, [])

    def test_invalid_block_identity_is_rejected(self):
        for change in ("regular", "owner", "writable", "alias"):
            with nv_fixture() as fixture:
                metadata = fixture.records["protect2"]["metadata"]
                if change == "regular":
                    metadata.st_mode = stat.S_IFREG | 0o600
                elif change == "owner":
                    metadata.st_uid = 1000
                elif change == "writable":
                    metadata.st_mode |= 0o002
                else:
                    metadata.st_rdev = fixture.records["nvram"]["metadata"].st_rdev
                with self.assertRaises(ValueError):
                    START.protect_nv_partitions(BOOT_ID)
                self.assertEqual(fixture.mutations, [])

    def test_rw_replay_or_unknown_mounts_are_rejected(self):
        for row in ("20 1 8:101 / /mnt/nvdata rw - ext4 /dev/nvdata rw,norecovery",
                    "20 1 8:101 / /mnt/nvdata ro - ext4 /dev/nvdata ro",
                    "20 1 8:101 / /mnt/nvdata ro - ext4 /dev/nvdata rw,norecovery",
                    "20 1 8:101 / /mnt/nvdata ro - ext4 /dev/nvdata ro,rw,norecovery",
                    "20 1 8:101 / /mnt/nvdata ro - xfs /dev/nvdata ro,norecovery",
                    "20 1 8:100 / /mnt/nvram ro - ext4 /dev/nvram ro,norecovery",
                    "20 1 8:101 / /mnt/nvdata ro - ext4 /dev/nvdata",
                    "invalid"):
            with nv_fixture() as fixture:
                fixture.inventory.write_text(row + "\n")
                with self.assertRaises(ValueError):
                    START.protect_nv_partitions(BOOT_ID)
                self.assertEqual(fixture.mutations, [])

    def test_failure_never_rolls_back_readonly_blocks(self):
        for failure in ("fail_set", "ignore_set"):
            with nv_fixture() as fixture:
                fixture.records["nvdata"][failure] = True
                with self.assertRaises((OSError, ValueError)):
                    START.protect_nv_partitions(BOOT_ID)
                self.assertEqual(fixture.records["nvram"]["readonly"], 1)
                self.assertEqual(fixture.mutations, [("nvram", 1), ("nvdata", 1)])

    def test_invalid_readonly_state_is_not_treated_as_writable(self):
        with nv_fixture() as fixture:
            fixture.records["nvram"]["readonly"] = 2
            with self.assertRaisesRegex(ValueError, "invalid.*read-only state"):
                START.protect_nv_partitions(BOOT_ID)
            self.assertEqual(fixture.mutations, [])


if __name__ == "__main__":
    unittest.main()
