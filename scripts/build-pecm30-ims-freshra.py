#!/usr/bin/env python3
"""Build the isolated IMS driver and peer as a matched, non-installed candidate."""

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-freshra-20261214'
LOGS = ROOT / 'artifacts/pecm30-ims-freshra-20261214'
ORIGINAL = ROOT / 'out/pecm30-ims-infinite-20261213/src'
BASE = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-settle.py'))
CHECK = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-incoming.py'))
checked, require, sha, once = (BASE['PIPELINE'][key] for key in ('checked', 'require', 'sha', 'once'))
MODULE = 'a04797e346d40a383aa2866bb66a7313fbdca865915f4f7e3987b54109cfe093'
NOTE = 'b6f33f9c01376b7de4593950b260f5f7e7425252efeaf7e64cb95b2f2f95d654'
LOADER = '53a1fb3be704ca240668933f8b3ddcf619eeca4ebc491851ca767620393a47d4'
PARENT = 'a7585fc832ac4c8ee5a05bdcbc17466229969326599ed3ba2ad0c8a208718811'


def build_source(verify):
    original = checked(LOGS / 'source.sha256', '421474c427274acb8a7ba0ff51df026bd129d7e9e66b7b6940bf11f7a4da4a48')
    modified = checked(LOGS / 'modified.sha256', '08c8efd0381f03d24abc61559a9b2dc181c3461f467766ca0fd2437d4b8b5e85')
    patch = checked(LOGS / 'driver.patch', '138ae88259b01e41b4042b980fc1b3c83cece57e2ff4e563c027cb562daa84fd')
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        source = Path(scratch) / 'src'
        (source / 'dpmaif').mkdir(parents=True)
        for line in original.decode().splitlines():
            digest, name = line.split()
            (source / name).write_bytes(checked(ORIGINAL / name, digest))
        subprocess.run(['patch', '-s', '-p1', '--fuzz=0', '--batch'], cwd=source, input=patch, check=True)
        for line in modified.decode().splitlines():
            digest, name = line.split()
            checked(source / name, digest)
        subprocess.run(['make', '-s', '-C', ROOT / 'linux/out/second', 'M=' + str(source / 'dpmaif'),
                        f'KCFLAGS=-fdebug-prefix-map={scratch}={WORK}', 'ARCH=arm64',
                        'CROSS_COMPILE=aarch64-linux-gnu-', 'modules'], check=True)
        CHECK['checked_dpmaif'](Path(scratch), MODULE, NOTE)
        if not verify and not (WORK / 'src').exists():
            shutil.copytree(source, WORK / 'src')
    for line in modified.decode().splitlines():
        digest, name = line.split()
        checked(WORK / 'src' / name, digest)


def pair():
    files, parent = BASE['inputs']()
    require(parent['delta'] == PARENT and sha(files['delta-v1/delta.json']) == PARENT, 'wrong parent')
    prefix = 'delta-v1/isolated/'
    payload = {key.removeprefix(prefix): value for key, value in files.items() if key.startswith(prefix)}
    require(set(payload) == {'pecm30-dpmaif.ko', 'pecm30-ims-private.py', 'pecm30-ims-netagent.py',
                             'pecm30-netagent-codec.py'}, 'unexpected isolated payload')
    old_module, old_note = CHECK['INFINITE_MODULE']
    require(sha(payload['pecm30-dpmaif.ko']) == old_module, 'driver drift')
    name = 'pecm30-ims-private.py'
    helper = payload[name]
    require(LOADER.encode() in helper and parent['plugin'].encode() in helper and b'ims_stop_enabled' in helper,
            'wrong loader, plugin, or shutdown policy')
    helper = once(once(helper.decode(), old_module, MODULE), old_note, NOTE).encode()
    compile(helper, name, 'exec')
    payload[name] = helper
    payload['pecm30-dpmaif.ko'] = CHECK['checked_dpmaif'](WORK, MODULE, NOTE)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    os.umask(0o077)
    if not options.verify_only:
        WORK.mkdir(mode=0o700, exist_ok=True)
    build_source(options.verify_only)
    payload = pair()
    directory = WORK / 'isolated'
    if not options.verify_only:
        directory.mkdir(mode=0o700)
        for name, content in payload.items():
            with (directory / name).open('xb') as stream:
                stream.write(content)
    require(not directory.is_symlink() and {path.name for path in directory.iterdir()} == set(payload), 'wrong file set')
    inventory = {name: sha(content) for name, content in payload.items()}
    for name, digest in inventory.items():
        checked(directory / name, digest)
    print(json.dumps(dict(parent=PARENT, files=inventory, installed=False), sort_keys=True))


if __name__ == '__main__':
    main()
