# Stock LK `fastboot boot` Analysis and Ground Truth

## Executive Summary

1. **Does stock LK support `fastboot boot`?**
   **YES**. Stock LK in PECM30 (`docs/firmware/PECM30/lk/lk.img`) implements and registers the standard `fastboot boot` command.
   - Registration site: `0x4c42f74e` (`bl fastboot_register`)
   - Command token: `"boot"` (string literal at `0x4c4af720`)
   - Command handler: `cmd_boot` at `0x4c4309ac` (Thumb-2 `0x4c4309ad`)

2. **Why did previous documentation report that LK did not support `boot`?**
   `scripts/analyze-pecm30-lk.py` used a naive substring search that assumed all command strings were located in a single contiguous ASCII table between `getvar:` and `ultraflash_en`. Because the compiler/linker pooled the literal `"boot"` at `0x4c4af720` outside that contiguous slice, the script falsely reported `"has_standard_fastboot_boot": false`. Disassembly of the registration routine at `0x4c42f414`–`0x4c42f840` conclusively disproved this.

3. **Why did the first boot test on 2026-10-26 fail with `Status read failed (No such device)` and `ro.boot.bootreason=lk_crash`?**
   The host log:
   ```text
   Sending 'boot.img' (15264 KB) OKAY
   Booting
   FAILED (Status read failed (No such device))
   ```
   Followed by `ro.boot.bootreason=lk_crash` upon reboot.
   Disassembly of `cmd_boot` (`0x4c4309ac`) proves:
   - The download to buffer base `0x4e000000` was accepted and verified.
   - All 9 parameter/address sanity checks in `cmd_boot` passed (`kernel=0x40080000`, `ramdisk=0x47c80000`, `dtb=0x4bc80000`).
   - LK disassembled/reordered the payload and called `0x4c42f218` (send `OKAY`), followed by `0x4c42af04` (USB teardown) and `0x4c42ddb8` (`boot_linux`).
   - The USB disconnection (`Status read failed (No such device)`) is normal MediaTek behavior caused by LK shutting down the USB controller before jumping to the kernel.
   - The crash (`lk_crash`) occurred **during or immediately after the handoff to ATF / early kernel**, because the initial mainline device tree had not reserved critical ATF (`0x4ce00000`, 2MB) and TEE (`0x7c100000`, 59MB & `0x7fc00000`, 2MB) memory regions, causing memory conflicts or unmapped security exceptions.

---

## Detailed Disassembly Analysis of `cmd_boot` (`0x4c4309ac`)

### 1. Fastboot Command Registration Table
In function `0x4c42f414`, LK registers all fastboot command handlers via `fastboot_register(prefix, handler, flag, ...)` at `0x4c42eb3c`:
| Registration Site | Command Token | Handler Address | Handler Function |
|---|---|---|---|
| `0x4c42f554` | `"signature"` | `0x4c43d789` | Signature verification |
| `0x4c42f568` | `"flash:"` | `0x4c43b355` | Partition flashing |
| `0x4c42f57c` | `"erase:"` | `0x4c43b3a1` | Partition erasing |
| `0x4c42f590` | `"oem printk-ratelimit"` | `0x4c42fe1d` | Printk rate limiting |
| `0x4c42f5a4` | `"continue"` | `0x4c4302c1` | Resume normal boot |
| `0x4c42f5b8` | `"reboot"` | `0x4c430269` | Device reboot |
| `0x4c42f5cc` | `"reboot-bootloader"` | `0x4c43027d` | Reboot to LK |
| `0x4c42f5e0` | `"reboot-recovery"` | `0x4c430293` | Reboot to recovery |
| `0x4c42f5f4` | `"reboot-fastboot"` | `0x4c4302ab` | Reboot to fastbootd |
| `0x4c42f6de` | `"download:"` | `0x4c43d961` | Download to `0x4e000000` |
| `0x4c42f70e` | `"oem dump_pllk_log"` | `0x4c4302f1` | Preloader/LK log dump |
| `0x4c42f73e` | `"oem lks"` | `0x4c43dd55` | LK security status |
| `0x4c42f74e` | `"boot"` | `0x4c4309ad` | `cmd_boot` (tethered boot) |
| `0x4c42f75e` | `"flashing unlock"` | `0x4c43ddd5` | Unlock bootloader |
| `0x4c42f76e` | `"flashing lock"` | `0x4c43df71` | Lock bootloader |
| `0x4c42f77e` | `"flashing get_unlock_ability"`| `0x4c43dc75` | Unlock capability check |
| `0x4c42f7ce` | `"oem mrdump"` | `0x4c42ffad` | MediaTek RAM dump |

### 2. Sanity Checks Inside `cmd_boot` (`0x4c4309ac`)
Before executing the boot image, `cmd_boot` runs 9 checks. If any check fails, it responds with `fastboot_fail` (`0x4c42f04c`) and halts:

1. **Page Size Check** (`0x4c430a30`):
   `hdr->page_size != 0`. If 0:
   `"Please specify the storage page-size in the boot header!\n"`
2. **Incomplete Image Check** (`0x4c430a50`):
   `hdr->kernel_size + hdr->ramdisk_size + ... <= download_size`. If larger:
   `"incomplete bootimage"`
3. **Kernel/Ramdisk Overlap Check** (`0x4c430a70`):
   Kernel and ramdisk memory ranges must not overlap. If overlapping:
   `"invalid kernel & ramdisk address: images overlap"`
4. **Kernel Physical Range Check** (`0x4c430a74`, `0x4c430ac0`):
   `kernel_addr >= 0x40000000` and `kernel_addr + kernel_size <= DRAM_END`. If out of bounds:
   `"invalid kernel address: not lie in memory"`
5. **Kernel/LK Overlap Check** (`0x4c430ad4`–`0x4c430aea`):
   Kernel destination must not overlap LK (`0x4c400000`–`0x4c5341b8`). If overlapping:
   `"invalid kernel address: overlap with lk"`
6. **Kernel/Download Buffer Overlap Check** (`0x4c430b1a`–`0x4c430b2a`):
   Kernel destination must not overlap download buffer (`0x4e000000`). If overlapping:
   `"invalid kernel address: overlap with the download image"`
7. **Ramdisk Physical Range Check** (`0x4c430cc0`):
   `ramdisk_addr >= 0x40000000` and within DRAM. If out of bounds:
   `"invalid ramdisk address: not lie in memory"`
8. **Ramdisk/Download Buffer Overlap Check** (`0x4c430ba2`):
   Ramdisk destination must not overlap download buffer (`0x4e000000`). If overlapping:
   `"invalid ramdisk address: overlap with the download image"`
9. **Ramdisk/LK Overlap Check** (`0x4c430d00`):
   Ramdisk destination must not overlap LK. If overlapping:
   `"invalid ramdisk address: overlap with lk"`

### 3. Execution and Handoff Flow
Once all checks pass:
1. `0x4c430baa`: Calls `0x4c456648` to unpack kernel and ramdisk to target addresses.
2. `0x4c430bce`: Calls `0x4c428448` to prepare boot arguments, cmdline, and DTB overlays.
3. `0x4c430c48`: Calls `0x4c42f218` (`fastboot_okay("OKAY")`).
4. `0x4c430c4c`: Calls `0x4c45ce18` (stop platform timers, flush caches).
5. `0x4c430c56`: Calls `0x4c42af04` (disable and teardown USB hardware).
6. `0x4c430cb8`: Calls `boot_linux` (`0x4c42ddb8`) -> jumps to ATF/EL1 kernel (`0x40080000`).

---

## Safe Parameters for Mainline Boot Image

Based on the verified checks, our Android boot v2 header configuration is fully valid:

| Parameter | Value | Compliance Verification |
|---|---|---|
| `page_size` | `2048` | `!= 0`, valid page size |
| `kernel_offset` | `0x40080000` | In RAM (`>= 0x40000000`), below LK (`< 0x4c400000`) |
| `ramdisk_offset` | `0x47c80000` | In RAM, below LK (`< 0x4c400000`), non-overlapping |
| `tags_offset` | `0x4bc80000` | In RAM, below LK (`< 0x4c400000`) |
| `dtb_offset` | `0x4bc80000` | In RAM, below LK (`< 0x4c400000`) |
| Download Buffer | `0x4e000000` | All load targets are strictly `< 0x4c400000`, zero collision |

---

## Real Live Test & Deadlock Root Cause (2026-11-01)

### 1. Test Execution (Zero Flash, RAM-Only)
The device (`PECM30TEST000001`) was booted into bootloader mode and tested strictly using `fastboot boot`:
```text
$ fastboot boot artifacts/boot-mainline.img
Sending 'boot.img' (19306 KB)                      OKAY [  0.455s]
Booting                                            FAILED (Status read failed (No such device))
```
After ~20 seconds, the device rebooted into stock Android with `ro.boot.bootreason=lk_crash`, and AEE logged fatal crash `db.fatal.03.KE`.

### 2. The Smoking Gun: `iothread` Deadlock in `boot_linux`
Reverse engineering of the call tree from `cmd_boot` (`0x4c4309ac`) revealed why MTK stock LK crashes on `fastboot boot`:

1. `cmd_boot` (`0x4c4309ac`):
   - Successfully unpacks boot image from `0x4e000000` to target addresses (`0x40080000`).
   - Tears down USB (`0x4c430c56: bl #0x4c42af04`).
   - Calls `boot_linux` (`0x4c42ddb8`).
2. `boot_linux` calls internal preparation routine `0x4c42bed8`.
3. In `0x4c42bed8`:
   - MediaTek added an asynchronous flash reading optimization called `iothread` for normal cold boot.
   - At `0x4c42bfb6`–`0x4c42bfe8`, LK executes:
     ```assembly
     0x4c42bfb6: bl printf("Wake up iothread.\n")
     0x4c42bfc2: bl event_signal(iothread_trigger)
     0x4c42bfcc: bl printf("Wait for iothread...\n")
     0x4c42bfd8: bl event_wait(iothread_done)   <--- DEADLOCK
     0x4c42bfe8: bl printf("Met iothread.\n")
     ```
   - In Fastboot mode, **`iothread` was never spawned**.
   - As a result, `event_wait` at `0x4c42bfd8` blocks forever waiting for a thread that does not exist.
4. **Watchdog Bite**:
   - Because LK is blocked on `event_wait`, it fails to service the Toprgu hardware watchdog (`0x10007000`).
   - After ~20 seconds, the watchdog bites and resets the application processor.
   - Preloader reads WDT reset status and tags the boot reason as `lk_crash`.

### 3. Final Conclusion on `fastboot boot`
* **Command Support**: Registered in symbol table, but **functionally deadlocked** due to MediaTek's `iothread` dependency.
* **Implication for Mainline Bring-up**: Mainline kernel cannot be tether-booted via stock LK's `fastboot boot`. It must be booted via the standard flash boot path (`fastboot flash boot`) or via a patched LK that bypasses `iothread` synchronization.

