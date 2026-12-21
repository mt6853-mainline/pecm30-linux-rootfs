#!/usr/bin/env python3
"""Convert an explicitly pinned vendor-default package into a runtime speech catalog, without hardware access."""

import argparse
import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct


ROOT = Path(__file__).resolve().parents[1]
PROFILES = {'Normal': (0x80000004, 1), 'Handsfree': (0x80000004, 2),
            '4_pole_Headset': (0x80000010, 4), '3_pole_Headset': (0x80000004, 8)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate package key: ' + key)
        result[key] = value
    return result


def read_regular(directory, name, maximum):
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    try:
        before = os.fstat(descriptor)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid not in (0, os.geteuid()) or before.st_nlink != 1 or
                before.st_mode & 0o022 or not 0 < before.st_size <= maximum):
            raise ValueError('unsafe parameter source: ' + name)
        with os.fdopen(os.dup(descriptor), 'rb') as stream:
            data = stream.read(maximum + 1)
        after = os.fstat(descriptor)
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mode', 'st_uid', 'st_gid', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
        if len(data) != before.st_size or any(getattr(before, field) != getattr(after, field) for field in fields):
            raise ValueError('parameter source changed while reading: ' + name)
        return data
    finally:
        os.close(descriptor)


def decode(data):
    def invalid_constant(value):
        raise ValueError('non-JSON package constant: ' + value)
    return json.loads(data, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)


def build(source, expected_package_sha256, output):
    if not re.fullmatch('[0-9a-f]{64}', expected_package_sha256):
        raise ValueError('an explicit lowercase source package SHA256 is required')
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    descriptor = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    blobs = {}
    try:
        package_bytes = read_regular(descriptor, 'package.json', 262144)
        if digest(package_bytes) != expected_package_sha256:
            raise ValueError('source package does not match the external trust anchor')
        package = decode(package_bytes)
        if (any(type(package[key]) is not int for key in ('version', 'modem_version', 'blob_bytes')) or
                package['version'] != 1 or package['modem_version'] != 0x3000 or package['transport'] != 'usip' or
                package['blob_bytes'] != 49152 or package['scope'] != 'vendor-default-xml-only' or
                any(package[key] is not False for key in ('runtime_overrides_collected', 'modem_acceptance_proven',
                                                         'business_validated', 'deployed', 'hardware_access'))):
            raise ValueError('unsupported parameter provenance or state')
        expected_rows = [{'profile': profile, 'volume': volume, 'file': profile.lower() + '-volume' + str(volume) + '.bin'}
                         for profile in PROFILES for volume in range(7)]
        if (package['profiles'] != expected_rows or
                any(type(row.get('volume')) is not int for row in package['profiles']) or set(package['files']) != {
                row['file'].removesuffix('.bin') + suffix for row in expected_rows for suffix in ('.bin', '.json')}):
            raise ValueError('parameter package inventory is incomplete or ambiguous')
        catalog = configparser.ConfigParser(interpolation=None)
        catalog['package'] = {'version': '1', 'serial': 'PECM30TEST000001', 'scope': package['scope'],
                              'transport': 'usip', 'parameter-bytes': '49152', 'profile-count': '28',
                              'runtime-overrides-collected': 'false', 'modem-version': '12288',
                              'source-package-sha256': expected_package_sha256}
        for row in expected_rows:
            filename = row['file']
            metadata_name = filename.removesuffix('.bin') + '.json'
            blob = read_regular(descriptor, filename, 49152)
            metadata_bytes = read_regular(descriptor, metadata_name, 65536)
            if digest(blob) != package['files'][filename] or digest(metadata_bytes) != package['files'][metadata_name]:
                raise ValueError('source parameter hash mismatch: ' + filename)
            metadata = decode(metadata_bytes)
            input_device, output_device = PROFILES[row['profile']]
            expected = {'profile': row['profile'], 'volume': row['volume']}
            expected.update(input_device=input_device, output_device=output_device, feature_mask=0,
                            size=49152, sha256=digest(blob), scope=package['scope'], source=package['source'],
                            modem_version=0x3000, parser_counter=0, scene='Default', nb_quality=False,
                            runtime_overrides_collected=False, modem_acceptance_proven=False, deployed=False,
                            hardware_access=False, network_aliases=['GSM'] * 8)
            if any(metadata.get(key) != value or type(metadata.get(key)) is not type(value) for key, value in expected.items()):
                raise ValueError('source parameter identity mismatch: ' + filename)
            if len(blob) != 49152 or struct.unpack_from('<3H', blob, 3082) != (0, output_device, row['volume']):
                raise ValueError('source blob profile/volume mismatch: ' + filename)
            catalog[f'device{output_device}-volume{row["volume"]}'] = {
                'profile': row['profile'], 'volume': str(row['volume']), 'input-device': str(input_device),
                'output-device': str(output_device), 'feature-mask': '0', 'file': filename, 'sha256': digest(blob)}
            blobs[filename] = blob
        buffer = io.StringIO()
        catalog.write(buffer)
        catalog_bytes = buffer.getvalue().encode()
    finally:
        os.close(descriptor)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for name, data in dict(blobs, **{'catalog.ini': catalog_bytes}).items():
        (output / name).write_bytes(data)
        (output / name).chmod(0o600)
    manifest = {'schema': 'pecm30-speech-runtime-pool-v1', 'catalog_sha256': digest(catalog_bytes),
                'source_package_sha256': expected_package_sha256, 'runtime_calibrated': False,
                'modem_acceptance_proven': False, 'hardware_access': False, 'deployed': False,
                'files': {path.name: digest(path.read_bytes()) for path in sorted(output.iterdir())}}
    (output / 'runtime-pool.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'out/pecm30-ims-speech-pack-20261211/profiles-v1')
    parser.add_argument('--source-package-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    print(json.dumps(build(options.source, options.source_package_sha256, options.output), indent=2, sort_keys=True))
