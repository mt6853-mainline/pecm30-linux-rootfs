# PECM30 firmware evidence

Extracted from `PECM30domestic_11_C.05_2021123013430000.ofp`.

Binary images (`.img`, `.dtb`, `.dtbo`) and other firmware blobs are not included
in this repository; only extracted text/DTS evidence is kept.

- `boot.dtb` / `boot.dts`: vendor DTB embedded after a `d7b7ab1e` trailer.
- `recovery.dtbo` / `recovery.dts`: recovery DTBO embedded after the same
  vendor trailer.
- The boot DT targets `MT6853` and selects `console=ttyS0,921600n1`.
- The stock Android boot image uses AArch64 kernel load address
  `0x40080000`, ramdisk address `0x47c80000`, tags address `0x4bc80000`,
  page size `2048`, and boot-image header v2.
- `super-layout.txt` records the dynamic partition table from the original
  merged `super.img`. The sparse segments, raw expansion, and merged super image
  were removed after extracting their child partitions.
