#!/usr/bin/env python3
"""One-shot, binary-pinned PECM30 ATF CHECK_FLAG/CHECK_DONE diagnostic."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import uuid


SPEC = importlib.util.spec_from_file_location(
    "lk_read", Path(__file__).with_name("pecm30-modem-lk-read.py"))
LK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LK)
BOOT = LK.BOOT
TEE_SIZE = 5242880
TEE_SHA256 = "f6da588790ea343b2cd9bdfe3f757be1f7e33d67576b44e422ab24d53b2c286d"
ATF_CONTAINER_SIZE = 225792
ATF_CONTAINER_SHA256 = "c5f4a432c71bc9000b691817f1b753490b9a299b3e0a07a0cd2442e06d774718"
MODULE = "pecm30_modem_brom_live"
MODULE_SYSFS = Path("/sys/module") / MODULE
ATTEMPTS = Path("/var/lib/pecm30-modem-diagnostics")


def verify_tee():
    raw = BOOT.read_bounded(Path("/dev/disk/by-partlabel/tee1"), TEE_SIZE)
    if len(raw) != TEE_SIZE or hashlib.sha256(raw).hexdigest() != TEE_SHA256:
        raise ValueError("installed TEE differs from the audited binary")
    verify_backup_atf()


def verify_backup_atf():
    with Path("/dev/disk/by-partlabel/tee2").open("rb") as source:
        prefix = source.read(ATF_CONTAINER_SIZE)
    if (len(prefix) != ATF_CONTAINER_SIZE or
            hashlib.sha256(prefix).hexdigest() != ATF_CONTAINER_SHA256):
        raise ValueError("backup ATF differs from the audited binary")


def verify_module(module, expected_hash):
    if not module.is_absolute() or module.is_symlink():
        raise ValueError("module must be an absolute non-symlink path")
    for path in (module, *module.parents):
        metadata = path.lstat()
        if metadata.st_uid != 0 or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError("module and all parent directories must be root-owned and protected")
    if not stat.S_ISREG(module.stat().st_mode) or module.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("unexpected module file")
    if hashlib.sha256(module.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("module SHA256 mismatch")
    name = subprocess.check_output(["modinfo", "-F", "name", str(module)], text=True).strip()
    vermagic = subprocess.check_output(["modinfo", "-F", "vermagic", str(module)], text=True).split()
    if name.replace("-", "_") != MODULE or not vermagic or vermagic[0] != os.uname().release:
        raise ValueError("unexpected module name or kernel release")


def words(path):
    result = [int(value, 0) for value in path.read_text().strip().split(",")]
    if len(result) != 4 or any(not 0 <= value <= 0xffffffff for value in result):
        raise ValueError("invalid BROM result words")
    return result


def probe(module, expected_hash, boot_id):
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError("expected boot ID must be a canonical UUID")
    BOOT.verify_identity(boot_id)
    verify_tee()
    header = BOOT.parse_header(LK.read_header(boot_id))
    if header["error"] or not header["load_flags"] & 1 or header["md_errors"][0]:
        raise ValueError("LK does not report successful MD1 preload")
    verify_module(module, expected_hash)
    if MODULE_SYSFS.exists():
        raise ValueError("BROM diagnostic is already loaded; refusing replay")
    ATTEMPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = ATTEMPTS.lstat()
    if metadata.st_uid != 0 or metadata.st_mode & 0o077 or stat.S_ISLNK(metadata.st_mode):
        raise ValueError("unsafe diagnostic attempt directory")
    marker = ATTEMPTS / f"brom-{boot_id}.attempt.json"
    descriptor = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump({"boot_id": boot_id, "module_sha256": expected_hash,
                   "state": "one-shot load may execute; never automatically replay"}, output)
        output.flush()
        os.fsync(output.fileno())
    BOOT.verify_identity(boot_id)
    subprocess.run(["insmod", str(module), "inspect=1"], check=True, timeout=15)
    try:
        parameters = MODULE_SYSFS / "parameters"
        if (parameters / "snapshot_valid").read_text().strip() != "Y":
            raise ValueError("kernel diagnostic did not produce a valid snapshot")
        flags, done = words(parameters / "flag_words"), words(parameters / "done_words")
        ready = (parameters / "brom_ready").read_text().strip() == "Y"
        if ready != (flags == [1, 1, 1, 1]) or done != [0 if ready else 1, *flags[1:]]:
            raise ValueError("inconsistent BROM snapshot")
        BOOT.verify_identity(boot_id)
        return {"mode": "read-only-ATF-BROM-query", "serial": BOOT.SERIAL,
                "boot_id": boot_id, "kernel": os.uname().release,
                "tee_sha256": TEE_SHA256, "module_sha256": expected_hash,
                "atf_container_sha256": ATF_CONTAINER_SHA256,
                "smc_function": "0xc2000505", "requests": [[6, 2], [6, 3], [6, 2]],
                "flag_words": flags, "done_words": done, "brom_ready": ready,
                "snapshot_valid": True, "modem_start_authorized": False,
                "boot_status_request_sent": False, "md_mmio_access": False,
                "nv_access": False, "power_or_clock_writes": False}
    finally:
        subprocess.run(["rmmod", MODULE], check=True, timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-boot-id", required=True)
    parser.add_argument("--module", type=Path, required=True)
    parser.add_argument("--module-sha256", required=True)
    parser.add_argument("--inspect-atf-brom", action="store_true", required=True)
    arguments = parser.parse_args()
    try:
        print(json.dumps(probe(arguments.module, arguments.module_sha256,
                               arguments.expect_boot_id), indent=2), flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"BROM diagnostic failed; do not automatically repeat: {error}\n")


if __name__ == "__main__":
    main()
