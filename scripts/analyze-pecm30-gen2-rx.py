#!/usr/bin/env python3
"""Decode only complete passive CMUX captures using the frozen offline CRC-checked codec."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import tarfile


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_HASH = '4a4555574f9c8fb3f626e8fd5decc588a05f2cc330ff6d60740dcac62ecd807e'
BOOT = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
CODEC_HASH = '4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147'


def codec():
    path = ROOT / 'scripts/pecm30-netagent-codec.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != CODEC_HASH:
        raise ValueError('frozen CMUX codec changed')
    specification = importlib.util.spec_from_file_location('passive_creg_codec', path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


def decode(text, start, end, backend):
    receiver = backend.FrameStream()
    pending = None
    frames, truncated = [], []
    for line in text.splitlines():
        header = re.match(r'\[\s*([0-9.]+)\] pecm30-md-loader: at rx ch=(\d+) seq=(\d+) len=(\d+)$', line)
        if header:
            pending = {'time': float(header[1]), 'channel': int(header[2]),
                       'sequence': int(header[3]), 'bytes': int(header[4])}
            continue
        payload = re.match(r'\[\s*([0-9.]+)\] pecm30-md-loader: at payload((?: [0-9a-f]{2})+) \|', line)
        if not payload or not start <= float(payload[1]) <= end:
            continue
        if pending is None or pending['channel'] != 10 or not start <= pending['time'] <= end:
            raise ValueError('payload has no matching physical AT-channel header')
        raw = bytes.fromhex(payload[2])
        if len(raw) != min(pending['bytes'], 64):
            raise ValueError('captured trace length differs from the bounded driver dump')
        if pending['bytes'] > 64:
            truncated.append(dict(pending))
            receiver = backend.FrameStream()
            pending = None
            continue
        for frame in receiver.feed(raw):
            frames.append({**pending, 'dlci': frame.channel, 'control': frame.control,
                           'payload_hex': frame.payload.hex(), 'text': frame.payload.decode('ascii', errors='backslashreplace')})
        pending = None
    notifications = []
    for frame in frames:
        matched = re.fullmatch(r'\r\n\+CREG:\s*(\d+),"([0-9A-F]+)","([0-9A-F]+)",(\d+),\d+,\d+\r\n', frame['text'])
        if frame['dlci'] == 2 and matched:
            notifications.append({'time': frame['time'], 'physical_bytes': frame['bytes'], 'state': int(matched[1]),
                                  'area': matched[2], 'cell': matched[3], 'access': int(matched[4])})
    return {'frames': frames, 'truncated_packets_not_decoded': truncated, 'CS_location_notifications': notifications,
            'notification_intervals_seconds': [right['time'] - left['time'] for left, right in zip(notifications, notifications[1:])],
            'active_commands_sent': False, 'raw_TTY_opened': False}


def analyze(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE_HASH:
        raise ValueError('sealed passive capture changed')
    prefix = 'passive-rx-generation2-' + BOOT + '/'
    with tarfile.open(path) as archive:
        if archive.extractfile(prefix + 'exit-status').read().strip() != b'0':
            raise ValueError('bounded trace did not finish successfully')
        archive.getmember(prefix + 'restored')
        start = float(archive.extractfile(prefix + 'uptime-before').read().split()[0])
        end = float(archive.extractfile(prefix + 'uptime-after').read().split()[0])
        text = archive.extractfile(prefix + 'dmesg-after.log').read().decode()
    result = decode(text, start, end, codec())
    result.update(boot_id=BOOT, archive_sha256=ARCHIVE_HASH, start_uptime=start, end_uptime=end)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    result = analyze(arguments.archive)
    with arguments.output.open('x') as destination:
        json.dump(result, destination, indent=2, sort_keys=True)
        destination.write('\n')
    print(json.dumps({name: value for name, value in result.items() if name != 'frames'}, indent=2))
