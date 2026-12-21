import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct


BOOT = 'f28fd3ef-a2e8-4bce-9f8d-015d362c09a0'
SERIAL = 'PECM30TEST000001'
CONTROL = 0x8e0ad000 + 164 * 1024 + 6 * 40 + 576 * 1024
START = CONTROL & ~4095
LENGTH = CONTROL - START + 32 + 96


def identity():
    serials = [token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if os.geteuid() or serials != [SERIAL] or Path('/proc/sys/kernel/random/boot_id').read_text().strip() != BOOT or \
            os.uname().release != '7.3.0-00055-g3eb8974ab7f6-dirty':
        raise ValueError('fixed target, current boot and root required')
    if hashlib.sha256(Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so').read_bytes()).hexdigest() != \
            '7fe2a63b8b73da8db0c4bfc0092a7ebf752168b072bb59d78d42f2b527ce64a6':
        raise ValueError('v24 plugin changed')
    module = Path('/sys/module/pecm30_md_loader')
    parameters = module / 'parameters'
    expected = {'ims_rx_unowned_frames': '2', 'ims_rx_unowned_bytes': '16', 'ims_rx_last_channel': '59',
                'md_exceptions': '0', 'md_src_error': '0', 'svc_irq_fault': '0', 'svc_pm_fault': '0'}
    if any((parameters / name).read_text().strip() != value for name, value in expected.items()):
        raise ValueError('boot-only residue or modem health changed')
    region = Path('/sys/firmware/devicetree/base/reserved-memory/md-nc-smem@8e000000')
    if struct.unpack('>QQ', (region / 'reg').read_bytes()) != (0x8e000000, 0xb00000) or \
            not (region / 'no-map').exists() or (region / 'reusable').exists():
        raise ValueError('NC shared RAM reservation changed')
    entries = [line.strip().split(' : ', 1) for line in Path('/proc/iomem').read_text().splitlines()]
    if ['8e000000-8eafffff', 'reserved'] not in entries:
        raise ValueError('NC shared RAM is not the exact reserved iomem window')
    if not 0x8e000000 <= START <= CONTROL or CONTROL + 128 > 0x8eb00000:
        raise ValueError('bounded capture leaves reserved shared RAM')
    providers = {'loader_inode': module.stat().st_ino,
                 'owner_inode': Path('/sys/module/pecm30_md_resource_owner').stat().st_ino,
                 'generation': Path('/sys/module/pecm30_md_resource_owner/parameters/generation').read_text().strip()}
    if providers != {'loader_inode': 44372, 'owner_inode': 43663, 'generation': '1'}:
        raise ValueError('accepted v24 physical providers changed')
    return providers


def parse_residue(raw):
    if len(raw) != 128:
        raise ValueError('exact bounded snapshot required')
    words = struct.unpack_from('<8I', raw)
    if words[:2] != (0xee0000ee, 0xee0000ee) or words[2] != words[3] or \
            not 64 <= words[2] <= 96 or words[2] % 8 or words[4:] != (65536, 0, 0, 65536):
        raise ValueError('queue is not the expected idle consumed boot residue')
    frames = []
    cursor = 32
    payload_bytes = 0
    for index in range(2):
        header = struct.unpack_from('<6I', raw, cursor)
        total = header[1]
        stride = 16 + ((total + 7) & ~7)
        if header[0] != 0xaabbaabb or not 16 <= total <= 32 or header[3] != total or \
                cursor + stride > 32 + words[2] or header[4] & 0xffff not in (53, 55, 57, 59, 102):
            raise ValueError('residue lacks bounded IMS packet header')
        if struct.unpack_from('<2I', raw, cursor + stride - 8) != (0xccddeeff, 0xccddeeff):
            raise ValueError('residue lacks both exact ring guards')
        payload = raw[cursor + 24:cursor + 8 + total]
        frames.append({'channel': header[4] & 0xffff, 'sequence_and_assert': header[4] >> 16,
                       'ccci_header': raw[cursor + 8:cursor + 24].hex(), 'payload': payload.hex()})
        payload_bytes += len(payload)
        cursor += stride
    if cursor != 32 + words[2] or payload_bytes != 16 or frames[-1]['channel'] != 59:
        raise ValueError('residue does not match the exact current loader counters')
    return {'control_words': list(words), 'frames': frames}


def capture():
    before = identity()
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with mmap.mmap(descriptor.fileno(), LENGTH, access=mmap.ACCESS_READ, offset=START) as mapping:
            raw = bytes(mapping[CONTROL - START:LENGTH])
            repeated = bytes(mapping[CONTROL - START:LENGTH])
    if raw != repeated or before != identity():
        raise ValueError('queue or physical owner changed during read-only capture')
    return {'serial': SERIAL, 'boot': BOOT, 'providers': before, 'queue': 6,
            'control_address': hex(CONTROL), 'bytes_read_per_sample': len(raw), 'samples': 2,
            **parse_residue(raw), 'raw_snapshot': raw.hex(), 'current_traffic': False,
            'read_pointer_updated': False, 'MMIO_registers_accessed': False, 'AT_sent': False}


def main():
    parser = argparse.ArgumentParser(description='Read only consumed IMS boot metadata in one fixed v24 boot')
    parser.add_argument('--inspect', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.inspect:
        print(json.dumps({'hardware_access': False, 'AT_sent': False}))
        return
    if arguments.expect_boot_id != BOOT:
        parser.error('explicit fixed current boot required')
    print(json.dumps(capture(), indent=2))


if __name__ == '__main__':
    main()
