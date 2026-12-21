#!/usr/bin/env python3
"""
Patch OPPO PECM30 (MT6853 / Dimensity 720) Little Kernel (LK) to enable
tethered `fastboot boot` directly into Mainline Linux at EL2 (KVM capable).

Root Cause in Stock LK:
  1. In cmd_boot (0x4c4309ac), at line 0x4c4309d4, LK unconditionally calls
     decapsulate_boot_image("boot") (0x4c455e10). Because fastboot boot does
     not load the "boot" partition from storage into g_boot_info, this call
     panics immediately with:
         boot image is NULL
         panic (caller 0x4c4309d9): boot image decapsulate fail!
  2. LK's MMU initially only maps its own runtime region (0x4c400000+) and
     the USB download buffer (0x4e000000+). DRAM below 0x4c400000 (such as
     kernel load address 0x40080000) is unmapped, triggering Translation Fault (L2)
     if accessed without prior arch_mmu_map.

Solution:
  Direct Fastboot Boot Architecture:
  1. Patch 1 (0x4C4309D0, 8 bytes): In cmd_boot, immediately after the boot
     header is copied from USB download buffer (0x4e000000) into DRAM (r4),
     replace the crashing decapsulate call with:
         mov r0, r4          ; r0 = boot_img_hdr
         mov r1, r6          ; r1 = download_base (0x4e000000)
         b.w 0x4c4abc10      ; branch directly to fastboot_boot_now helper!
  2. Patch 2 (0x4C4ABC10, 256 bytes): Inject fastboot_boot_now helper at
     0x4c4abc10. The 2026-12-04 audit identifies this as MPU permission-table
     rows 0 and 1, not unreferenced padding; do not treat this placement as safe:
     - Invokes arch_mmu_map(0x40000000, 0x40000000, 0x1c, 0x0c000000) via bl 0x4c428448,
       mapping all 192MB of DRAM from 0x40000000 to 0x4c000000 as RW cached memory.
     - Copies kernel from download_base + 2048 to 0x40080000 via blx memmove (0x4c444fb4).
     - Copies ramdisk from download_base + 2048 + k_pages to 0x47c80000 via blx memmove.
     - Copies DTB from download_base + 2048 + k_pages + r_pages to 0x4bc80000 via blx memmove.
     - Disables GIC interrupts via bl 0x4c465b70.
     - Restarts/kicks watchdog via bl 0x4c4662cc.
     - Prepares EL2 native handover registers:
         r0 = kernel_addr (0x40080000)
         r1 = tags_addr   (0x4bc80000)
         r2 = 0
         r3 = 1           (64-bit kernel -> EL2)
     - Calls bl 0x4c43e0fc, invoking ATF BL31 SMC 0x82000115 with x4 = 1.
     - ATF BL31 switches CPU to EL2 (MODE_EL2h), sets PC = 0x40080000, x0 = 0x4bc80000,
       and enters Mainline Linux head.S directly at EL2 with KVM capability enabled.

Safety:
  - Android and Recovery do not use cmd_boot, but the modified MPU table is
    shared data; absence of effects on those paths has not been established.
  - This historical helper also skips the stock modem iothread handover.
    See docs/pecm30-modem-memory-20261204.md. This script does not repair it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

EXPECTED_INPUT_SHA256 = (
    "86516aa34719a3532b207cef8a8ec9dde2c0dd7b49aae143fa60eec07cd8b283"
)
EXPECTED_SIZE = 5242880  # 5 MiB

LK_BASE_VA = 0x4C3FFE00  # File offset = VA - LK_BASE_VA


def va2off(va: int) -> int:
    return va - LK_BASE_VA


# --- Patch Definitions ---

PATCH_DEFINITIONS = [
    {
        "name": "Patch 1: Hook cmd_boot to branch directly to fastboot_boot_now",
        "va": 0x4C4309D0,
        "size": 8,
        # Stock:
        #   0x4c4309d0: mov r0, r6
        #   0x4c4309d2: ldr r5, [pc, #0x334]
        #   0x4c4309d4: bl  #0x4c455e10   ; decapsulate_boot_image (CRASHES on fastboot boot)
        "orig": bytes.fromhex("3046cd4d25f01cfa"),
        # Patched:
        #   0x4c4309d0: mov r0, r4        ; r0 = boot_img_hdr
        #   0x4c4309d2: mov r1, r6        ; r1 = download_base (0x4e000000)
        #   0x4c4309d4: b.w #0x4c4abc10   ; fastboot_boot_now!
        "patch": bytes.fromhex("204631467bf01cb9"),
    },
    {
        "name": "Patch 2: Inject fastboot_boot_now helper with on-screen text and cache maintenance",
        "va": 0x4C4ABC10,
        "size": 256,
        "orig": bytes(256),  # 256 zero bytes
        # Prints '>>> BOOTING MAINLINE LINUX (EL2) <<<' on LCD screen via video_puts (0x4c443964)
        # Copies kernel, ramdisk, DTB, invalidates I-cache, and calls smc_jump (0x82000115) to ATF EL2
        "patch": bytes.fromhex(
            "2de9f04104460d462da097f7a3fe002083f7fafab1f7f8f8b9f7a2ffbaf74efb"
            "03207cf754e87cf7c3fde8686e6a05eb0601aa6899f7b6e9baf740fbaa68771e"
            "3a4422ea07022b6943b1686905eb060111441a4699f7a6e9baf730fb771eaa68"
            "3a4422ea07022b693b4423ea070305eb060111441944286a40f27063ea58002a"
            "09d10b681bba4ff6ed67cdf20d07bb4203d14a6812ba99f786e9002007ee150f"
            "bff34f8fbff36f8fbaf708fbe868296a0022012392f71afafee700bf00bf00bf"
            "0a3e3e3e20424f4f54494e47204d41494e4c494e45204c494e55582028454c32"
            "29203c3c3c0a00"
        ).ljust(256, b"\x00"),
    },
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def patch_lk(input_path: Path, output_path: Path) -> dict:
    raw = input_path.read_bytes()
    in_sha = sha256_bytes(raw)
    print(f"[+] Loaded input LK: {input_path}")
    print(f"    Size  : {len(raw):,} bytes")
    print(f"    SHA256: {in_sha}")

    if len(raw) != EXPECTED_SIZE:
        print(f"[-] Warning: unexpected size {len(raw)}, expected {EXPECTED_SIZE}")
    if in_sha != EXPECTED_INPUT_SHA256:
        print(f"[-] Warning: input SHA256 does not match official PECM30 stock LK!")

    patched = bytearray(raw)
    patch_records = []

    for p in PATCH_DEFINITIONS:
        name = p["name"]
        va = p["va"]
        off = va2off(va)
        size = p["size"]
        orig = p["orig"]
        patch = p["patch"]

        assert len(orig) == size, f"{name}: orig len mismatch"
        assert len(patch) == size, f"{name}: patch len mismatch"

        actual_orig = raw[off : off + size]
        if actual_orig != orig:
            raise ValueError(
                f"{name} mismatch at offset 0x{off:x} (VA 0x{va:x})!\n"
                f"  Expected: {orig.hex()}\n"
                f"  Actual  : {actual_orig.hex()}"
            )

        patched[off : off + size] = patch
        print(f"[+] Applied {name} at offset 0x{off:x} (VA 0x{va:x}, {size} bytes)")
        patch_records.append(
            {
                "name": name,
                "va": f"0x{va:x}",
                "offset": f"0x{off:x}",
                "size": size,
                "orig_hex": orig.hex(),
                "patch_hex": patch.hex(),
            }
        )

    out_sha = sha256_bytes(patched)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(patched)
    output_path.with_suffix(output_path.suffix + ".sha256").write_text(
        f"{out_sha}  {output_path.name}\n"
    )
    print(f"[+] Wrote patched LK: {output_path}")
    print(f"    Size  : {len(patched):,} bytes")
    print(f"    SHA256: {out_sha}")

    manifest = {
        "target": "OPPO PECM30 (MT6853 / Dimensity 720)",
        "input": str(input_path),
        "input_sha256": in_sha,
        "output": str(output_path),
        "output_sha256": out_sha,
        "patches": patch_records,
        "description": "Direct fastboot boot architecture: maps DRAM, copies kernel/ramdisk/DTB, and jumps to ATF SMC at EL2",
    }
    manifest_path = output_path.with_suffix(".json")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    print(f"[+] Wrote manifest  : {manifest_path}")

    # Disassembly verification
    try:
        import capstone

        cs_thumb = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
        print("\n[+] Disassembly Verification:")
        for p in PATCH_DEFINITIONS:
            va = p["va"]
            off = va2off(va)
            size = p["size"]
            print(f"  --- {p['name']} (VA 0x{va:x}) ---")
            for i in cs_thumb.disasm(patched[off : off + size], va):
                print(f"      0x{i.address:08x}: {i.mnemonic:10s} {i.op_str}")
    except ImportError:
        pass

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Patch PECM30 LK for fastboot boot")
    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        default=Path("docs/firmware/PECM30/lk/lk.img"),
        help="Path to stock lk.img",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("artifacts/lk-fastboot-boot.img"),
        help="Path to output patched lk.img",
    )
    args = parser.parse_args()
    patch_lk(args.input, args.output)


if __name__ == "__main__":
    main()
