#!/usr/bin/env python3
"""Build the accepted stock-profile radio startup without replaying legacy CCISM initialization."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'artifacts/pecm30-radio-stock-profile-20261210/verified-stock-services-pack'
PACK_PINS_HASH = '6db48e8387a407923dd26661b46df26ccb04d2ac05a8e95cd6d5fea8e4211418'
DEFAULT_PLUGIN = ROOT / 'artifacts/pecm30-radio-stock-profile-20261210/verified-plugin.so'
DEFAULT_PLUGIN_HASH = 'cb975b042ac7969737e208dafde54b34f142eaddf8e198e39b0e1a3cafe45949'
NATIVE = ROOT / 'out/pecm30-radio-controls-20261209/staging'
RELEASE = '7.3.0-00055-g3eb8974ab7f6-dirty'
PINNED = {
    'usr/local/lib/pecm30-cellular-mm/pecm30-gsm-mux.py': '87dd90d621b2d42573a395c5a1f669cfaccf290fba8fbc9863fe19db89bb50ef',
    'usr/local/lib/pecm30-cellular-mm/n_gsm.ko': '6d45a1d46d341e4adec3d47169cce236e3981a45eaa35070320cfe916b78e94c'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, plugin=None, plugin_sha256=None, capture_ccism=False):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('use a new startup package output')
    if (plugin is None) != (plugin_sha256 is None):
        raise ValueError('a replacement plugin requires its explicit SHA256')
    if capture_ccism:
        raise ValueError('stock SCP-CCISM is not negotiated; legacy phase capture is incompatible')
    if plugin is None:
        plugin, plugin_sha256 = DEFAULT_PLUGIN, DEFAULT_PLUGIN_HASH
    if digest(plugin) != plugin_sha256:
        raise ValueError('replacement plugin SHA256 mismatch')
    specification = importlib.util.spec_from_file_location('radio', ROOT / 'scripts/pecm30-radio-boot.py')
    radio = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(radio)
    if digest(PACK / 'pins.json') != PACK_PINS_HASH:
        raise ValueError('accepted stock-profile pins changed')
    pins = json.loads((PACK / 'pins.json').read_text())
    if set(pins) != set(radio.ASSET_NAMES) - {'pins.json'}:
        raise ValueError('accepted SCP pack inventory changed')
    for name, expected in pins.items():
        if digest(PACK / name) != expected:
            raise ValueError(f'accepted SCP pack changed: {name}')
    for name, expected in PINNED.items():
        if digest(NATIVE / name) != expected:
            raise ValueError(f'accepted native transport or plugin changed: {name}')
    assets = output / 'bundle/assets'
    assets.mkdir(parents=True)
    for name in pins:
        maintained = {'pecm30-md-stage-start.py'}
        source = ROOT / 'scripts' / name if name in maintained else PACK / name
        shutil.copyfile(source, assets / name)
    new_pins = {name: digest(assets / name) for name in pins}
    (assets / 'pins.json').write_text(json.dumps(new_pins, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(ROOT / 'scripts/pecm30-radio-boot.py', output / 'bundle/pecm30-radio-boot.py')
    shutil.copyfile(NATIVE / 'usr/local/lib/pecm30-cellular-mm/n_gsm.ko', output / 'bundle/n_gsm.ko')
    installed = {}
    for name in radio.INSTALLED_NAMES:
        relative = name.lstrip('/')
        overlay = ROOT / 'rootfs/archlinuxarm' / relative
        source = overlay if overlay.is_file() else NATIVE / relative
        if name == '/usr/lib/ModemManager/libmm-plugin-pecm30.so' and plugin is not None:
            source = plugin
        destination = output / 'install' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        installed[name] = digest(destination)
    manifest = {'version': 1, 'serial': radio.SERIAL, 'kernel_release': RELEASE,
                'ccism_boundary_snapshots': False, 'scp_ccism_profile': 'stock-not-negotiated',
                'files': {str(path.relative_to(output / 'bundle')): digest(path)
                          for path in sorted((output / 'bundle').rglob('*')) if path.is_file()},
                'installed_files': installed}
    (output / 'bundle/bundle.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    shutil.copyfile(ROOT / 'scripts/install-pecm30-radio-startup.py', output / 'install-pecm30-radio-startup.py')
    shutil.copyfile(ROOT / 'scripts/upgrade-pecm30-radio-plugin.py', output / 'upgrade-pecm30-radio-plugin.py')
    shutil.copyfile(ROOT / 'scripts/upgrade-pecm30-radio-boundaries.py', output / 'upgrade-pecm30-radio-boundaries.py')
    shutil.copyfile(ROOT / 'scripts/upgrade-pecm30-radio-service-links.py', output / 'upgrade-pecm30-radio-service-links.py')
    shutil.copyfile(ROOT / 'scripts/upgrade-pecm30-radio-stock-profile.py', output / 'upgrade-pecm30-radio-stock-profile.py')
    sums = ''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                   for path in sorted(output.rglob('*')) if path.is_file())
    (output / 'SHA256SUMS').write_text(sums)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'out/pecm30-radio-stock-profile-20261210/release')
    parser.add_argument('--plugin', type=Path)
    parser.add_argument('--plugin-sha256')
    parser.add_argument('--capture-ccism', action='store_true')
    arguments = parser.parse_args()
    print(build(arguments.output, arguments.plugin, arguments.plugin_sha256, arguments.capture_ccism))


if __name__ == '__main__':
    main()
