# PECM30 LK fastboot boot support

## Answer

The PECM30 stock LK does not implement the standard `fastboot boot` command.
It cannot reliably use `fastboot boot` to temporarily start an Android boot
image.  The earlier test was therefore not evidence against the mainline
kernel, DTB, or initramfs.

## Authoritative image

The full 5 MiB `lk.img` extracted from the OFP is the authoritative analysis
input.  Its SHA-256 matches both device partitions:

```text
image: docs/firmware/PECM30/lk/lk.img
SHA-256: 86516aa34719a3532b207cef8a8ec9dde2c0dd7b49aae143fa60eec07cd8b283
device lk:  /dev/block/by-name/lk  -> same SHA-256
device lk2: /dev/block/by-name/lk2 -> same SHA-256
```

The MediaTek image contains an `lk` partition.  Its header reports
`memory_address = 0xffffffff`, but the image contains the MediaTek
`LOADADDR` sequence and literal:

```text
header data size: 0x001341b8
header alignment: 0x10
LK LOADADDR file offset: 0x26c
LK load address: 0x4c400000
architecture: 32-bit ARM / Thumb LK
```

The image also contains an embedded `lk_main_dtb` and the DT identifies
MT6853.  These facts are consistent with the stock boot path.

## Fastboot evidence

The fastboot command registration region contains these command strings:

```text
getvar:
flash:
erase:
continue
reboot-bootloader
reboot-recovery
reboot-fastboot
download:
max-download-size
flashing unlock
flashing lock
flashing get_unlock_ability
oem ...
ultraflash:
```

There is no standalone `boot` command string in the registered command table.
LK does contain the implementation diagnostic:

```text
cmd_boot,boot_hdr = NULL
```

That message belongs to an existing boot-image processing function; it is not
proof that a `boot` fastboot command was registered.  Host-initiated
`fastboot boot` therefore has no matching stock handler.

## Observed failure

The previous host log was:

```text
Sending 'boot.img' (15264 KB)  OKAY
Booting
FAILED (Status read failed (No such device))
```

After the device returned to Android, bootreason was:

```text
ro.boot.bootreason=lk_crash
```

This matches an unsupported fastboot operation causing LK/USB teardown rather
than a diagnosed mainline kernel fault.  Stock pstore still contains the
Android kernel's shutdown trace from before rebooting to bootloader; it does
not contain the subsequent LK execution.

## Temporary-boot options

1. Patch stock LK to register a real `boot` command that processes a
   downloaded Android boot image through the existing boot path.
2. Temporarily replace the active `boot` partition, then restore the known
   current image if the test fails.
3. Continue the intended BL33/U-Boot path, where standard `fastboot boot`
   belongs in our own bootloader rather than stock LK.

Stock LK remains only a diagnostic launcher, not the long-term mainline boot
loader.
