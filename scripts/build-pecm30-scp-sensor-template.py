#!/usr/bin/env python3
"""Generate the exact board-data template from this target's pinned original RAM capture."""

import argparse
import hashlib
from pathlib import Path
import struct


ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / 'artifacts/pecm30-scp-latency-20261209/sensor-config.bin'
CAPTURE_HASH = '87cfd6437f26449d114bdc9d3eb69b4f984ac9e971b8e20f6b9dc2a20d1526d3'
OUTPUT = ROOT / 'out/pecm30-scp-template-20261210/module/pecm30-scp-sensor-config.h'
LENGTH = 0x2334


def template(capture=CAPTURE):
    raw = capture.read_bytes()
    if len(raw) != 0x100000 or hashlib.sha256(raw).hexdigest() != CAPTURE_HASH:
        raise ValueError('the original own-device sensor capture changed')
    data = raw[:LENGTH]
    expected = {0: 0x37847857, 4: 1, 8: 6, 180: 4, 352: 2}
    if any(struct.unpack_from('<I', data, offset)[0] != value for offset, value in expected.items()):
        raise ValueError('the fixed original sensor schema changed')
    if any(struct.unpack_from('<I', data, 4 + group * 0x40c)[0] == 1 for group in range(1, 8)):
        raise ValueError('duplicate IMU group in the captured board data')
    return data


def generate(output=OUTPUT):
    data = template()
    output.resolve().relative_to(ROOT / 'out')
    digest = hashlib.sha256(data).hexdigest()
    lines = [f'#define SCP_SENSOR_TEMPLATE_SHA256 "{digest}"',
             'static const u8 scp_sensor_template_data[SCP_SENSOR_CONFIG_SIZE] = {']
    lines.extend('\t' + ', '.join(f'0x{value:02x}' for value in data[start:start + 16]) + ','
                 for start in range(0, len(data), 16))
    lines.append('};')
    output.write_text('\n'.join(lines) + '\n')
    return digest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    print(generate(parser.parse_args().output))
