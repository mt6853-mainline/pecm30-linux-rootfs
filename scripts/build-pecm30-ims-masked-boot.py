#!/usr/bin/env python3
"""Derive a file-installation boot from the pinned #303 image without changing its LK release algorithm."""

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
SOURCE_MANIFEST = ROOT / 'out/pecm30-radio-startup-20261210/boot-manifest.json'
SOURCE_MANIFEST_SHA = '29901ec03464120678f7454818667b51702afa0e62c1ef34932ae488f0633d0f'
SOURCE_IMAGE_SHA = 'fa7a855836fe79418e8e01a44b91b4e1feeb668aa47da6cd8f87a9688c6aeb37'
BUILDER = ROOT / 'scripts/build-pecm30-modem-lk-release-boot.py'
BUILDER_SHA = 'ac85300eb6795b8f2c719cde9f6c11964511f128f750384dea6d7df78156287e'
STAGE_SOURCE_SHA = '23cd941a57bddcbfc17119714787466433cb0e5ac19f36342888cf0f2d6c07ac'
UNITS = ('pecm30-radio-start.service', 'pecm30-radio-ready.service', 'pecm30-gsm-mux.service', 'ModemManager.service')
BOOTARGS = ('/chosen', 'bootargs')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fdt_contents(blob):
    require(len(blob) >= 40, 'truncated FDT header')
    magic, size, structure, strings, reserves, version, compatible, cpu, string_size, structure_size = struct.unpack_from('>10I', blob)
    require(magic == 0xd00dfeed and size == len(blob), 'FDT magic or total size mismatch')
    require(version == 17 and compatible == 16, 'unexpected FDT version')
    structure_end = structure + structure_size
    strings_end = strings + string_size
    require(40 <= reserves <= structure <= structure_end <= strings <= strings_end <= size, 'invalid FDT ranges')
    reserve_end = reserves
    while True:
        require(reserve_end + 16 <= structure, 'unterminated FDT reservation map')
        entry = blob[reserve_end:reserve_end + 16]
        reserve_end += 16
        if entry == bytes(16):
            break
    stack, nodes, properties = [], [], {}
    offset = structure
    ended = False
    while offset < structure_end:
        require(offset + 4 <= structure_end, 'truncated FDT token')
        token = struct.unpack_from('>I', blob, offset)[0]
        offset += 4
        if token == 1:
            terminator = blob.find(b'\0', offset, structure_end)
            require(terminator >= 0, 'unterminated FDT node')
            name = blob[offset:terminator].decode('ascii')
            require('/' not in name and (stack or (not nodes and name == '')), 'invalid FDT node name')
            stack.append(name)
            path = '/'.join(stack) or '/'
            require(path not in nodes, 'duplicate FDT node')
            nodes.append(path)
            offset = (terminator + 4) & ~3
        elif token == 2:
            require(bool(stack), 'unbalanced FDT end-node')
            stack.pop()
        elif token == 3:
            require(bool(stack) and offset + 8 <= structure_end, 'truncated FDT property')
            length, name_offset = struct.unpack_from('>II', blob, offset)
            offset += 8
            require(name_offset < string_size and offset + length <= structure_end, 'invalid FDT property range')
            terminator = blob.find(b'\0', strings + name_offset, strings_end)
            require(terminator >= 0, 'unterminated FDT property name')
            key = ('/'.join(stack) or '/', blob[strings + name_offset:terminator].decode('ascii'))
            require(key not in properties, 'duplicate FDT property')
            properties[key] = blob[offset:offset + length]
            offset = (offset + length + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            require(not stack and nodes and offset == structure_end, 'unbalanced or trailing FDT structure')
            ended = True
            break
        else:
            raise ValueError('unknown FDT token')
    require(ended, 'FDT end token missing')
    return {'reservations': blob[reserves:reserve_end], 'version': (version, compatible, cpu),
            'nodes': nodes, 'properties': properties}


def compare_fdt(before, after, bootargs):
    original, candidate = fdt_contents(before), fdt_contents(after)
    require(candidate['properties'].get(BOOTARGS) == bootargs.encode('ascii') + b'\0', 'FDT bootargs mismatch')
    original['properties'].pop(BOOTARGS)
    candidate['properties'].pop(BOOTARGS)
    require(original == candidate, 'FDT changed outside /chosen/bootargs')


def command_line(header):
    return (header[0x40:0x240].split(b'\0', 1)[0] + header[0x260:0x660].split(b'\0', 1)[0]).decode('ascii')


def replace_command_line(header, value):
    encoded = value.encode('ascii')
    require(b'\0' not in encoded and len(encoded) < 1536, 'boot command line exceeds Android v2 capacity')
    header[0x40:0x240] = encoded[:512].ljust(512, b'\0')
    header[0x260:0x660] = encoded[512:].ljust(1024, b'\0')
    require(command_line(header) == value, 'header command-line round trip failed')


def derive(image, source, stage_builder, work):
    require(digest(image) == SOURCE_IMAGE_SHA and source['output_sha256'] == SOURCE_IMAGE_SHA, 'pinned source image mismatch')
    require(source['safe_rootfs'] and source['radio_boot_enabled'] and not source['skip_release'], 'unexpected source policy')
    require(image[:8] == b'ANDROID!' and len(image) == source['output_bytes'], 'source image header/length mismatch')
    require(struct.unpack_from('<II', image, 0x24) == (2048, 2), 'unexpected source boot version')
    require(struct.unpack_from('<II', image, 0x18) == (0, 0), 'unexpected second stage')
    kernel_size, kernel_addr = struct.unpack_from('<II', image, 0x08)
    ramdisk_size, ramdisk_addr = struct.unpack_from('<II', image, 0x10)
    require((kernel_size, kernel_addr, ramdisk_size, ramdisk_addr) ==
            (source['kernel_size'], int(source['kernel_addr'], 16), source['ramdisk_size'], int(source['ramdisk_addr'], 16)),
            'source payload layout mismatch')
    ramdisk_offset = stage_builder.align_up(2048 + kernel_size, 2048)
    trampoline_offset = stage_builder.align_up(ramdisk_offset + ramdisk_size, 2048)
    real_offset = int(source['real_dtb_src'], 16) - int(source['download_base'], 16)
    stage_offset = int(source['stage_offset'], 16)
    require(real_offset == trampoline_offset + 12 and stage_offset + source['stage_size'] <= len(image), 'source append layout mismatch')
    require(struct.unpack_from('<I', image, 0x20)[0] == int(source['trampoline_addr'], 16) and
            struct.unpack_from('<IQ', image, 0x670) == (12, int(source['header_dtb_addr'], 16)), 'source trampoline header mismatch')
    kernel = image[2048:2048 + kernel_size]
    ramdisk = image[ramdisk_offset:ramdisk_offset + ramdisk_size]
    trampoline = image[trampoline_offset:real_offset]
    dtb = image[real_offset:real_offset + source['real_dtb_size']]
    old_stage = image[stage_offset:stage_offset + source['stage_size']]
    for name, data in (('kernel', kernel), ('ramdisk', ramdisk), ('real_dtb', dtb), ('stage', old_stage)):
        require(digest(data) == source[name + '_sha256'], name + ' source digest mismatch')
    require(trampoline.hex() == source['trampoline_hex'], 'source trampoline changed')
    require(image[0x240:0x260] == stage_builder.boot_id(kernel, ramdisk, b'', trampoline).ljust(32, b'\0'), 'source boot ID mismatch')
    original = command_line(image[:2048])
    require(fdt_contents(dtb)['properties'][BOOTARGS] == original.encode('ascii') + b'\0', 'source bootargs disagree')
    require(not any('systemd.mask=' + unit in original.split() for unit in UNITS), 'source is already masked')
    arguments = original + ''.join(' systemd.mask=' + unit for unit in UNITS)
    path = work / 'real.dtb'
    path.write_bytes(dtb)
    subprocess.run(['fdtput', '-t', 's', str(path), '/chosen', 'bootargs', arguments], check=True)
    updated_dtb = path.read_bytes()
    compare_fdt(dtb, updated_dtb, arguments)
    require(stage_builder.align_up(real_offset + len(updated_dtb), 2048) == stage_offset,
            'masked DTB would move the pinned LK stage')
    require(not any(image[real_offset + len(dtb):stage_offset]) and not any(image[stage_offset + len(old_stage):]),
            'nonzero source append padding')
    rebuilt = stage_builder.build_stage(int(source['stage_addr'], 16), int(source['real_dtb_src'], 16),
                                       len(dtb), kernel_addr, work)
    require(rebuilt == old_stage, 'stage toolchain does not reproduce the pinned source stage')
    updated_stage = stage_builder.build_stage(int(source['stage_addr'], 16), int(source['real_dtb_src'], 16),
                                             len(updated_dtb), kernel_addr, work)
    require(len(updated_stage) == len(old_stage), 'stage size changed')
    output = bytearray(image)
    header = bytearray(image[:2048])
    replace_command_line(header, arguments)
    output[:2048] = header
    output[real_offset:stage_offset] = updated_dtb.ljust(stage_offset - real_offset, b'\0')
    output[stage_offset:stage_offset + len(updated_stage)] = updated_stage
    require(output[2048:real_offset] == image[2048:real_offset], 'kernel, ramdisk or trampoline changed')
    require(len(output) == len(image), 'image size changed')
    metadata = copy.deepcopy(source)
    metadata.update(real_dtb_size=len(updated_dtb), real_dtb_sha256=digest(updated_dtb), stage_sha256=digest(updated_stage))
    metadata['diagnostic_derivation'] = {'source': source['output'], 'source_sha256': SOURCE_IMAGE_SHA,
                                         'source_manifest_sha256': SOURCE_MANIFEST_SHA, 'masked_units': list(UNITS),
                                         'bootargs': arguments, 'original_bootargs': original,
                                         'DTB_change': '/chosen/bootargs only', 'stage_change': 'REAL_DTB_SIZE only',
                                         'kernel_unchanged': True, 'ramdisk_unchanged': True, 'trampoline_unchanged': True,
                                         'MD_cold_witness_proven': False, 'hardware_started': False}
    return bytes(output), metadata


def build(output, manifest):
    output, manifest = output.resolve(), manifest.resolve()
    for path in (output, manifest):
        path.relative_to(ROOT / 'out')
        require(not path.exists(), 'output already exists: ' + str(path))
    require(output != manifest, 'image and manifest paths must differ')
    require(digest(SOURCE_MANIFEST.read_bytes()) == SOURCE_MANIFEST_SHA, 'pinned source manifest mismatch')
    require(digest(BUILDER.read_bytes()) == BUILDER_SHA, 'LK builder changed')
    require(digest((ROOT / 'scripts/pecm30-modem-lk-stage/stage.S').read_bytes()) == STAGE_SOURCE_SHA, 'LK stage source changed')
    specification = importlib.util.spec_from_file_location('ims_masked_lk_builder', BUILDER)
    stage_builder = importlib.util.module_from_spec(specification)
    exec(compile(BUILDER.read_bytes(), str(BUILDER), 'exec'), stage_builder.__dict__)
    source = json.loads(SOURCE_MANIFEST.read_text())
    require(digest((ROOT / source['lk_image']).read_bytes()) == source['lk_sha256'], 'pinned LK mismatch')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ims-masked-', dir=output.parent) as directory:
        image, metadata = derive((ROOT / source['output']).read_bytes(), source, stage_builder, Path(directory))
    metadata.update(output=str(output.relative_to(ROOT)), output_sha256=digest(image))
    with output.open('xb') as stream:
        stream.write(image)
    with manifest.open('x') as stream:
        json.dump(metadata, stream, indent=2, sort_keys=True)
        stream.write('\n')
    return metadata


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.manifest), indent=2, sort_keys=True))
