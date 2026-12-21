#!/usr/bin/env python3
"""Build a PECM30 LK-release boot image from a pinned base with a new kernel and/or DTB.

The pinned base is the radio-startup manifest produced from
out/pecm30-radio-startup-20261210/boot-manifest.json.  The base payload layout
(kernel/ramdisk/LK trampoline/stage, Android header) is preserved; the kernel
and the real DTB are replaced, all appended offsets are recomputed, and the
DTB gets the same /chosen and reserved-memory patches the pinned base carries
(bootargs, initrd range, lk-modem-info reservation).

This script never touches a device.
"""

import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'out/pecm30-radio-startup-20261210/boot-manifest.json'
SOURCE_SHA = '29901ec03464120678f7454818667b51702afa0e62c1ef34932ae488f0633d0f'
LK_BUILDER = ROOT / 'scripts/build-pecm30-modem-lk-release-boot.py'
LK_BUILDER_SHA = 'ac85300eb6795b8f2c719cde9f6c11964511f128f750384dea6d7df78156287e'
MASK_UTIL = ROOT / 'scripts/build-pecm30-ims-masked-boot.py'
MASK_UTIL_SHA = 'a046406f1c42a9d724b1f18a8433889307b1f57702a2e48618c72c63606ccc7b'
STAGE_SHA = '23cd941a57bddcbfc17119714787466433cb0e5ac19f36342888cf0f2d6c07ac'

LK_EXPORT_NODE = '/reserved-memory/lk-modem-info@4c5d3000'


def digest(content):
    return hashlib.sha256(content).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned_module(path, expected, name):
    require(digest(path.read_bytes()) == expected, 'pinned dependency changed: ' + path.name)
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def inputs():
    require(digest(SOURCE.read_bytes()) == SOURCE_SHA, 'pinned original boot manifest changed')
    source = json.loads(SOURCE.read_text())
    require(source['safe_rootfs'] and source['radio_boot_enabled'] and not source['skip_release'],
            'unexpected original LK policy')
    image = (ROOT / source['output']).read_bytes()
    require(digest(image) == source['output_sha256'], 'pinned original boot image changed')
    require(digest((ROOT / source['lk_image']).read_bytes()) == source['lk_sha256'], 'pinned LK image changed')
    require(digest((ROOT / 'scripts/pecm30-modem-lk-stage/stage.S').read_bytes()) == STAGE_SHA,
            'LK release algorithm changed')
    builder = pinned_module(LK_BUILDER, LK_BUILDER_SHA, 'dtb_boot_lk')
    utility = pinned_module(MASK_UTIL, MASK_UTIL_SHA, 'dtb_boot_fdt')
    return source, image, builder, utility


def source_payloads(source, image, builder):
    kernel_offset = builder.PAGE_SIZE
    ramdisk_offset = builder.align_up(kernel_offset + source['kernel_size'], builder.PAGE_SIZE)
    trampoline_offset = builder.align_up(ramdisk_offset + source['ramdisk_size'], builder.PAGE_SIZE)
    real_offset = int(source['real_dtb_src'], 16) - builder.DOWNLOAD_BASE
    stage_offset = int(source['stage_offset'], 16)
    require(real_offset == trampoline_offset + builder.BOOTSTRAP_SIZE,
            'original payload append layout changed')
    payloads = {
        'kernel': image[kernel_offset:kernel_offset + source['kernel_size']],
        'ramdisk': image[ramdisk_offset:ramdisk_offset + source['ramdisk_size']],
        'real_dtb': image[real_offset:real_offset + source['real_dtb_size']],
        'stage': image[stage_offset:stage_offset + source['stage_size']],
    }
    for name, value in payloads.items():
        require(digest(value) == source[name + '_sha256'], 'original ' + name + ' bytes changed')
    require(image[trampoline_offset:real_offset].hex() == source['trampoline_hex'], 'original trampoline changed')
    require(not any(image[real_offset + source['real_dtb_size']:stage_offset]) and
            not any(image[stage_offset + source['stage_size']:]), 'nonzero original padding')
    return payloads


def arm64_layout(kernel, original, ramdisk_address):
    require(len(kernel) >= 64 and kernel[56:60] == b'ARM\x64', 'new kernel is not a raw ARM64 Image')
    offset, size, flags = struct.unpack_from('<QQQ', kernel, 8)
    old_offset, _, old_flags = struct.unpack_from('<QQQ', original, 8)
    require(offset == old_offset and flags == old_flags, 'ARM64 load offset/flags differ from the validated layout')
    require(len(kernel) <= size and size > 0 and 0x40000000 + offset + size < ramdisk_address,
            'new ARM64 image/BSS overlaps the fixed ramdisk')


def patch_dtb(raw_dtb, source_dtb, bootargs, ramdisk_size, work):
    """Apply the same /chosen + reserved-memory patches the pinned base DTB has."""
    path = work / 'new.dtb'
    path.write_bytes(raw_dtb)
    # Give libfdt room to grow the blob.
    padded = work / 'new-padded.dtb'
    subprocess.run(['dtc', '-I', 'dtb', '-O', 'dtb', '-p', '0x4000', '-o', str(padded), str(path)],
                   check=True, stderr=subprocess.DEVNULL)
    path = padded

    source_props = {k[1]: v for k, v in
                    pinned_module(MASK_UTIL, MASK_UTIL_SHA, 'dtb_boot_fdt_check').fdt_contents(source_dtb)['properties'].items()
                    if k[0] == '/chosen'}
    require(source_props.get('bootargs') == bootargs.encode() + b'\0', 'pinned base bootargs disagree')
    subprocess.run(['fdtput', '-t', 's', str(path), '/chosen', 'bootargs', bootargs], check=True)
    subprocess.run(['fdtput', '-t', 'x', str(path), '/chosen', 'linux,initrd-start', '0', '47c80000'],
                   check=True)
    subprocess.run(['fdtput', '-t', 'x', str(path), '/chosen', 'linux,initrd-end', '0',
                    f'{0x47c80000 + ramdisk_size:x}'], check=True)

    # lk-modem-info reservation is added by the LK release builder in the base.
    try:
        subprocess.run(['fdtget', str(path), LK_EXPORT_NODE, 'reg'], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        subprocess.run(['fdtput', '-p', '-c', str(path), LK_EXPORT_NODE], check=True)
        subprocess.run(['fdtput', '-t', 'x', str(path), LK_EXPORT_NODE,
                        'reg', '0', '4c5d3000', '0', '1000'], check=True)
        subprocess.run(['fdtput', str(path), LK_EXPORT_NODE, 'no-map'], check=True)
    return path.read_bytes()


def derive(source, original, kernel, raw_dtb, builder, utility, work):
    payloads = source_payloads(source, original, builder)
    arm64_layout(kernel, payloads['kernel'], int(source['ramdisk_addr'], 16))

    old_stage = builder.build_stage(int(source['stage_addr'], 16), int(source['real_dtb_src'], 16),
                                    source['real_dtb_size'], int(source['kernel_addr'], 16), work)
    require(old_stage == payloads['stage'], 'toolchain does not reproduce the pinned LK release stage')

    header = bytearray(original[:builder.PAGE_SIZE])
    command_line = utility.command_line(header)
    require(utility.fdt_contents(payloads['real_dtb'])['properties'][('/chosen', 'bootargs')] ==
            command_line.encode() + b'\0', 'original header/FDT bootargs differ')

    dtb = patch_dtb(raw_dtb, payloads['real_dtb'], command_line, source['ramdisk_size'], work)

    # Validate: the patched DT must contain the base's /chosen values and the
    # rest of the base properties, with only intentional DT content changes.
    new_fdt = utility.fdt_contents(dtb)
    require(new_fdt['properties'].get(('/chosen', 'bootargs')) == command_line.encode() + b'\0',
            'patched bootargs mismatch')
    require(new_fdt['properties'].get(('/chosen', 'linux,initrd-start')) ==
            struct.pack('>II', 0, 0x47c80000), 'patched initrd-start mismatch')
    require(new_fdt['properties'].get(('/chosen', 'linux,initrd-end')) ==
            struct.pack('>II', 0, 0x47c80000 + source['ramdisk_size']), 'patched initrd-end mismatch')
    require(new_fdt['properties'][(LK_EXPORT_NODE, 'reg')] == struct.pack('>IIII', 0, 0x4c5d3000, 0, 0x1000),
            'patched lk-modem-info reg mismatch')
    require(LK_EXPORT_NODE in new_fdt['nodes'] and
            new_fdt['properties'].get((LK_EXPORT_NODE, 'no-map')) == b'', 'patched lk-modem-info incomplete')

    ramdisk_offset = builder.align_up(builder.PAGE_SIZE + len(kernel), builder.PAGE_SIZE)
    trampoline_offset = builder.align_up(ramdisk_offset + len(payloads['ramdisk']), builder.PAGE_SIZE)
    real_offset = trampoline_offset + builder.BOOTSTRAP_SIZE
    stage_offset = builder.align_up(real_offset + len(dtb), builder.PAGE_SIZE)
    stage_address = builder.DOWNLOAD_BASE + stage_offset
    require(stage_address + 0x10000 <= 0x52000000, 'rebased stage exceeds the verified LK download window')
    stage = builder.build_stage(stage_address, builder.DOWNLOAD_BASE + real_offset, len(dtb),
                                int(source['kernel_addr'], 16), work)
    require(len(stage) == len(old_stage), 'rebasing changed LK stage instruction size')
    trampoline = builder.TRAMPOLINE + struct.pack('<I', stage_address | 1)
    struct.pack_into('<I', header, 8, len(kernel))
    struct.pack_into('<IQ', header, 0x670, len(trampoline), builder.REAL_DTB_DST)
    header[0x240:0x260] = builder.boot_id(kernel, payloads['ramdisk'], b'', trampoline).ljust(32, b'\0')
    result = bytearray(header)
    result += kernel
    result += bytes(ramdisk_offset - len(result))
    result += payloads['ramdisk']
    result += bytes(trampoline_offset - len(result))
    result += trampoline + dtb
    result += bytes(stage_offset - len(result))
    result += stage
    result += bytes(builder.align_up(len(result), builder.PAGE_SIZE) - len(result))

    metadata = copy.deepcopy(source)
    metadata.update(kernel_size=len(kernel), kernel_sha256=digest(kernel),
                    real_dtb_size=len(dtb), real_dtb_sha256=digest(dtb),
                    source_dtb_sha256=digest(raw_dtb),
                    real_dtb_src=hex(builder.DOWNLOAD_BASE + real_offset), stage_offset=hex(stage_offset),
                    stage_addr=hex(stage_address), stage_sha256=digest(stage), trampoline_hex=trampoline.hex(),
                    output_bytes=len(result), kernel_replaced=True, dtb_replaced=True,
                    rootfs_ramdisk_changed=False, header_and_fdt_bootargs=command_line,
                    LK_release_algorithm_changed=False, deployment=False, hardware_validated=False)
    verify(bytes(result), metadata, source, original, kernel, dtb, builder, utility, work)
    return bytes(result), metadata


def verify(image, metadata, source, original, kernel, dtb, builder, utility, work):
    payloads = source_payloads(source, original, builder)
    arm64_layout(kernel, payloads['kernel'], int(source['ramdisk_addr'], 16))
    require(image[:8] == b'ANDROID!' and len(image) == metadata['output_bytes'] and len(image) % 2048 == 0,
            'new boot size/magic mismatch')
    require(struct.unpack_from('<III', image, 0x20) == (builder.TRAMPOLINE_ADDR, 2048, 2),
            'new boot handover fields changed')
    require(struct.unpack_from('<II', image, 0x18) == (0, 0), 'unexpected second-stage payload')
    require(struct.unpack_from('<II', image, 8) == (len(kernel), int(source['kernel_addr'], 16)),
            'new kernel layout mismatch')
    require(struct.unpack_from('<II', image, 0x10) == (len(payloads['ramdisk']), int(source['ramdisk_addr'], 16)),
            'ramdisk layout changed')
    ramdisk_offset = builder.align_up(2048 + len(kernel), 2048)
    trampoline_offset = builder.align_up(ramdisk_offset + len(payloads['ramdisk']), 2048)
    real_offset = trampoline_offset + 12
    stage_offset = int(metadata['stage_offset'], 16)
    require(builder.DOWNLOAD_BASE + stage_offset + 0x10000 <= 0x52000000,
            'stage exceeds LK download window')
    new_dtb = image[real_offset:real_offset + len(dtb)]
    trampoline = image[trampoline_offset:real_offset]
    require(image[2048:2048 + len(kernel)] == kernel and digest(kernel) == metadata['kernel_sha256'],
            'new kernel bytes changed')
    require(image[ramdisk_offset:ramdisk_offset + len(payloads['ramdisk'])] == payloads['ramdisk'],
            'safe ramdisk changed')
    require(trampoline == builder.TRAMPOLINE + struct.pack('<I', (builder.DOWNLOAD_BASE + stage_offset) | 1),
            'rebased trampoline mismatch')
    require(struct.unpack_from('<IQ', image, 0x670) == (12, builder.REAL_DTB_DST),
            'trampoline header mismatch')
    require(stage_offset == builder.align_up(real_offset + len(new_dtb), 2048) and
            int(metadata['real_dtb_src'], 16) == builder.DOWNLOAD_BASE + real_offset,
            'new append offsets mismatch')
    require(new_dtb == dtb and digest(new_dtb) == metadata['real_dtb_sha256'], 'new DTB bytes changed')
    require(utility.command_line(image[:2048]) == metadata['header_and_fdt_bootargs'],
            'new header bootargs differ')
    stage = builder.build_stage(builder.DOWNLOAD_BASE + stage_offset, builder.DOWNLOAD_BASE + real_offset,
                                len(dtb), int(source['kernel_addr'], 16), work)
    require(digest(stage) == metadata['stage_sha256'] and image[stage_offset:stage_offset + len(stage)] == stage,
            'rebased LK stage mismatch')
    require(metadata['stage_size'] == len(stage) and
            int(metadata['stage_addr'], 16) == builder.DOWNLOAD_BASE + stage_offset and
            len(image) == builder.align_up(stage_offset + len(stage), builder.PAGE_SIZE),
            'stage size/address or image extent mismatch')
    require(not any(image[2048 + len(kernel):ramdisk_offset]) and
            not any(image[ramdisk_offset + len(payloads['ramdisk']):trampoline_offset]) and
            not any(image[real_offset + len(dtb):stage_offset]) and
            not any(image[stage_offset + len(stage):]), 'nonzero new boot padding')
    expected_header = bytearray(original[:builder.PAGE_SIZE])
    struct.pack_into('<I', expected_header, 8, len(kernel))
    expected_header[0x240:0x260] = image[0x240:0x260]
    require(image[:builder.PAGE_SIZE] == expected_header, 'unapproved boot header change')


def build(kernel_path, expected_kernel, dtb_path, expected_dtb, output):
    source, original, builder, utility = inputs()
    kernel = Path(kernel_path).read_bytes()
    raw_dtb = Path(dtb_path).read_bytes()
    require(digest(kernel) == expected_kernel, 'explicit new kernel pin mismatch')
    require(digest(raw_dtb) == expected_dtb, 'explicit new DTB pin mismatch')
    require(expected_kernel != source['kernel_sha256'] or expected_dtb != source['real_dtb_sha256'],
            'nothing changed relative to the pinned base')
    output = Path(output).resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix='dtb-boot-', dir=output) as directory:
        image, metadata = derive(source, original, kernel, raw_dtb, builder, utility, Path(directory))
    metadata.update(output=str((output / 'normal.img').relative_to(ROOT)), output_sha256=digest(image))
    (output / 'normal.img').write_bytes(image)
    (output / 'normal.json').write_text(json.dumps(metadata, indent=2, sort_keys=True) + '\n')
    return metadata


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, required=True)
    parser.add_argument('--expect-kernel-sha256', required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--expect-dtb-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.kernel, args.expect_kernel_sha256, args.dtb,
                           args.expect_dtb_sha256, args.output), indent=2, sort_keys=True))
