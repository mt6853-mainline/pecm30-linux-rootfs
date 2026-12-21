#!/usr/bin/env python3
"""Build an uninstalled persistent media latch and a hash-pinned WirePlumber policy candidate."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / 'reference/wireplumber-reserve-0.5.19/alsa.lua'
OFFICIAL_SHA = '732e9093a22abe85bf8c4d4386920f29c5f9bf49c18212295ce1aecf24d39cbf'
FILES = ('pecm30-speech-media-latch.c', 'pecm30-speech-media-latch.h', 'pecm30-speech-media-check.c',
         'pecm30-wireplumber-media-gate.c', 'pecm30-speech-media-policy.lua', 'pecm30-speech-media-protocol.h')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('pinned media gate integration site changed: ' + before)
    return source.replace(before, after)


def policy():
    if digest(OFFICIAL) != OFFICIAL_SHA:
        raise ValueError('official WirePlumber ALSA monitor does not match its provenance')
    source = OFFICIAL.read_text()
    source = replace(source, 'function createNode(parent, id, obj_type, factory, properties)\n',
                     'function createNode(parent, id, obj_type, factory, properties)\n'
                     '  if not speech_gate_device_allowed(parent.properties, parent) then return end\n'
                     '  if speech_gate_target(parent.properties) and properties["api.alsa.split.position"] then return end\n')
    source = replace(source, 'function createDevice(parent, id, factory, properties)\n',
                     'function createDevice(parent, id, factory, properties)\n'
                     '  local allowed, guarded_properties, gate_entry = speech_gate_begin(properties)\n'
                     '  if not allowed then return end\n'
                     '  properties = guarded_properties\n')
    source = replace(source, '  if device then\n    device:connect("create-object", createNode)',
                     '  if device then\n'
                     '    if gate_entry then gate_entry.device = device end\n'
                     '    device:connect("create-object", createNode)')
    source = replace(source, '    device:activate(Features.ALL, function (d, err)\n',
                     '    device:activate(Features.ALL, function (d, err)\n'
                     '      if not speech_gate_device_complete(gate_entry, d, err) then return end\n')
    source = replace(source, '    log:warning ("Failed to create \'" .. factory .. "\' device")',
                     '    if gate_entry then speech_gate_drop(gate_entry) end\n'
                     '    log:warning ("Failed to create \'" .. factory .. "\' device")')
    source = replace(source, '\n  node:activate(Features.ALL, function (n, err)\n',
                     '\n  node:activate(Features.ALL, function (n, err)\n'
                     '      if not speech_gate_node_complete(parent, id, n) then return end\n')
    source = replace(source, '  local ids = {id, SPLIT_PCM_PARENT_OFFSET + id, SPLIT_PCM_OFFSET + id}\n',
                     '  if not id_name_table[parent_id] then return end\n'
                     '  local ids = {id, SPLIT_PCM_PARENT_OFFSET + id, SPLIT_PCM_OFFSET + id}\n')
    source = replace(source, '  -- use device reservation, if available\n',
                     '  local gate_entry = speech_gate_prepare(parent, id, factory, properties)\n\n'
                     '  -- use device reservation, if available\n')
    source = replace(source, 'function prepareDevice(parent, id, obj_type, factory, properties)\n',
                     'function prepareDevice(parent, id, obj_type, factory, properties)\n'
                     '  if parent ~= speech_gate_parent then return end\n')
    source = replace(source, '    properties["api.dbus.ReserveDevice1"] = rd_name\n',
                     '    properties["api.dbus.ReserveDevice1"] = rd_name\n'
                     '    if gate_entry then gate_entry.rd = rd end\n')
    source = replace(source, '    rd:connect("notify::state", function (rd, pspec)\n',
                     '    rd:connect("notify::state", function (rd, pspec)\n'
                     '      if gate_entry and not speech_gate_current(gate_entry) then return end\n')
    source = replace(source, '    rd:connect("release-requested", function (rd)\n',
                     '    rd:connect("release-requested", function (rd)\n'
                     '        if gate_entry then\n'
                     '          if not speech_gate_current(gate_entry) then return end\n'
                     '          speech_gate_drop(gate_entry)\n'
                     '        end\n')
    source = replace(source, '      elseif state == "busy" then\n',
                     '      elseif state == "busy" then\n'
                     '        if gate_entry then speech_gate_drop(gate_entry) end\n')
    source = replace(source, '  m:connect("object-removed", function (parent, id)\n',
                     '  m:connect("object-removed", function (parent, id)\n'
                     '    if parent ~= speech_gate_parent then return end\n'
                     '    if speech_gate_remove(parent, id) then return end\n')
    source = replace(source, '  m:activate(Feature.SpaDevice.ENABLED)\n',
                     '  speech_gate_reset(m)\n'
                     '  m:activate(Feature.SpaDevice.ENABLED)\n')
    source = replace(source, '      monitor = nil\n', '      speech_gate_reset(nil)\n      monitor = nil\n')
    source = replace(source, '      local dev_name = device:get_property ("device.name")\n',
                     '      if not speech_gate_device_allowed(device.properties) then return end\n'
                     '      local dev_name = device:get_property ("device.name")\n')
    source = replace(source, '        local param_curr = Pod.Object {\n',
                     '        if speech_gate_target(device.properties) and d ~= device then return end\n'
                     '        if not speech_gate_device_allowed(d.properties) then return end\n'
                     '        local param_curr = Pod.Object {\n')
    source = replace(source, 'SPLIT_PCM_PARENT_OFFSET = 256\n',
                     (ROOT / 'scripts/pecm30-speech-media-policy.lua').read_text() + '\nSPLIT_PCM_PARENT_OFFSET = 256\n')
    return source


def build(output, compile_binaries=False):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'alsa.lua').write_text(policy())
    helper = (ROOT / 'rootfs/archlinuxarm/usr/local/bin/pecm30-audio-jack').read_text()
    helper = replace(helper, 'media_owner_is_wireplumber() {\n',
                     'media_owner_is_wireplumber() {\n'
                     '\t/usr/local/libexec/pecm30-speech-media-check || return 1\n')
    (output / 'pecm30-audio-jack').write_text(helper)
    (output / 'pecm30-speech-media.conf').write_text(
        'd /var/lib/pecm30-speech-media 2750 root audio -\n'
        'f /var/lib/pecm30-speech-media/owner.lock 0640 root audio -\n')
    manifest = {'schema': 'pecm30-speech-media-gate-v1', 'upstream_alsa_sha256': OFFICIAL_SHA,
                'persistent_per_call_latch_implemented': True, 'cooperating_wireplumber_gate_implemented': True,
                'jack_helper_latch_gate_implemented': True, 'marker_automatically_recovered': False,
                'live_wireplumber_attestation_implemented': True, 'cold_package_integrated': False,
                'default_enabled': False, 'deployed': False, 'hardware_access': False,
                'hardware_validated': False, 'all_raw_alsa_clients_excluded': False}
    manifest['source'] = {path.name: digest(path) for path in output.iterdir()}
    if compile_binaries:
        sysroot = ROOT / 'out/pecm30-rootfs/staging'
        environment = dict(os.environ, PKG_CONFIG_SYSROOT_DIR=str(sysroot),
                           PKG_CONFIG_LIBDIR=str(sysroot / 'usr/lib/pkgconfig'))
        common = ['aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                  '-Wno-unused-parameter', '--sysroot=' + str(sysroot),
                  '-Wl,-rpath-link,' + str(sysroot / 'usr/lib'), '-Wl,-z,defs',
                  '-ffile-prefix-map=' + str(ROOT) + '=.']
        for binary, source, package, extra in (
                ('libwireplumber-module-pecm30-speech-media-gate.so', 'pecm30-wireplumber-media-gate.c',
                 'wireplumber-0.5', ['-fPIC', '-shared']),
                ('pecm30-speech-media-check', 'pecm30-speech-media-check.c', 'gio-2.0', [])):
            flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', package],
                                                       env=environment, text=True))
            subprocess.run([*common, *extra, str(output / source), str(output / 'pecm30-speech-media-latch.c'),
                            '-o', str(output / binary), *flags], check=True)
        manifest['binary'] = {name: digest(output / name) for name in
                              ('libwireplumber-module-pecm30-speech-media-gate.so', 'pecm30-speech-media-check')}
    (output / 'media-gate-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
