#!/usr/bin/env python3
"""Decode complete data-only n_gsm hex dumps with strict offsets and the frozen CMUX FCS codec."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
CODEC_HASH = '4bb299b5a518f55a31adf24dcac70819da7f5c5199bead39f84530c5ff5e4147'
ROW = re.compile(r'^\[\s*([0-9.]+)\] (gsmld_receive_buf|gsmld_output): ([0-9a-f]{8,}): (.{47})(?:\s|$)')


def codec():
    path = ROOT / 'scripts/pecm30-netagent-codec.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != CODEC_HASH:
        raise ValueError('frozen full MUX FCS codec changed')
    specification = importlib.util.spec_from_file_location('full_mux_frozen_codec', path)
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


def commands(frames, backend):
    pending = {}
    complete, incomplete = [], []
    for frame in frames:
        if frame['direction'] != 'TX' or frame['dlci'] == 0 or frame['control'] & ~0x10 != backend.UIH:
            continue
        channel = frame['dlci']
        buffer = pending.setdefault(channel, bytearray())
        for value in bytes.fromhex(frame['payload_hex']):
            buffer.append(value)
            if len(buffer) > backend.MAX_PAYLOAD:
                raise ValueError('native MUX command stream exceeds its reviewed bound')
            if value == 13:
                text = bytes(buffer).decode('ascii', errors='backslashreplace')
                target = complete if text.startswith('AT') and text.isascii() else incomplete
                target.append({'dlci': channel, 'text': text})
                buffer.clear()
    incomplete.extend({'dlci': channel, 'payload_hex': bytes(buffer).hex()} for channel, buffer in pending.items() if buffer)
    return complete, incomplete


def decode(text, start, end, backend=None):
    backend = codec() if backend is None else backend
    streams = {direction: backend.FrameStream() for direction in ('RX', 'TX')}
    offsets = dict.fromkeys(streams, 0)
    frames, chunks = [], []
    for line in text.splitlines():
        row = ROW.match(line)
        if not row or not start <= float(row[1]) <= end:
            continue
        timestamp, direction, offset = float(row[1]), 'RX' if row[2] == 'gsmld_receive_buf' else 'TX', int(row[3], 16)
        octets = row[4].split()
        if not 1 <= len(octets) <= 16 or any(not re.fullmatch(r'[0-9a-f]{2}', octet) for octet in octets):
            raise ValueError('native MUX trace contains malformed hex octets')
        payload = bytes.fromhex(row[4])
        if offset == 0:
            offsets[direction] = 0
            chunks.append({'direction': direction, 'time': timestamp, 'bytes': 0})
        if offset != offsets[direction] or not chunks:
            raise ValueError('native MUX trace has a missing or reordered hex row')
        offsets[direction] += len(payload)
        next(chunk for chunk in reversed(chunks) if chunk['direction'] == direction)['bytes'] += len(payload)
        for frame in streams[direction].feed(payload):
            frames.append({'direction': direction, 'time': timestamp, 'dlci': frame.channel,
                           'control': frame.control, 'payload_hex': frame.payload.hex(),
                           'text': frame.payload.decode('ascii', errors='backslashreplace')})
    for direction, stream in streams.items():
        if stream.buffer and bytes(stream.buffer) != bytes([backend.FLAG]):
            raise ValueError('native MUX trace ends with an incomplete ' + direction + ' frame')
    complete, incomplete = commands(frames, backend)
    return {'frames': frames, 'chunks': chunks, 'full_RX_bytes': sum(chunk['bytes'] for chunk in chunks if chunk['direction'] == 'RX'),
            'full_TX_bytes': sum(chunk['bytes'] for chunk in chunks if chunk['direction'] == 'TX'),
            'largest_RX_chunk': max((chunk['bytes'] for chunk in chunks if chunk['direction'] == 'RX'), default=0),
            'TX_AT_commands': complete, 'incomplete_TX_commands': incomplete,
            'RX_URC_frames': [frame for frame in frames if frame['direction'] == 'RX' and frame['dlci'] == 2],
            'previous_uncaptured_wake_payload_identified': False,
            'new_sleep_requested': False, 'raw_TTY_opened': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    before = json.loads((arguments.directory / 'start.json').read_text())
    after = json.loads((arguments.directory / 'end.json').read_text())
    result = json.loads((arguments.directory / 'result.json').read_text())
    restored = json.loads((arguments.directory / 'restored.json').read_text())
    if result['state'] != 'full-MUX-passive-window-and-restoration-verified' or restored['debug'] != '0':
        raise ValueError('full MUX passive capture did not complete and restore')
    report = decode((arguments.directory / 'dmesg.log').read_text(),
                    before['clock']['monotonic_ns'] / 1e9, after['clock']['monotonic_ns'] / 1e9)
    report['physical_delta'] = {name: value - before['physical'][name] for name, value in after['physical'].items()}
    with arguments.output.open('x') as destination:
        json.dump(report, destination, indent=2, sort_keys=True)
        destination.write('\n')
    print(json.dumps({name: value for name, value in report.items() if name not in ('frames', 'chunks', 'RX_URC_frames')}, indent=2))


if __name__ == '__main__':
    main()
