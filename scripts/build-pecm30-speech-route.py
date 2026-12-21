#!/usr/bin/env python3
"""Build an uninstalled native voice-route library without opening controls or changing media UCM."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-route.c', 'pecm30-speech-route.h', 'pecm30-speech-lifecycle.h',
         'pecm30-speech-call-uapi.h', 'pecm30-speech-shm-uapi.h')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, compile_library=False):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    manifest = {
        'schema': 'pecm30-speech-route-v1', 'source': {name: digest(output / name) for name in FILES},
        'native_alsa_voice_route_implemented': True, 'same_fd_control_locks': True,
        'mute_before_route_mutation': True, 'enum_labels_resolved_by_name': True,
        'explicit_unmute_requires_authorizer': True, 'restore_requires_authorizer': True,
        'real_control_readback_implemented': True, 'private_alsa_configuration': True,
        'profiles': [1, 2, 4, 8], 'initial_analog_playback_gain': 0, 'initial_analog_capture_gain': 0,
        'media_ucm_modified': False, 'alsa_ucm_manager_used': False,
        'media_ownership_barrier_implemented': False, 'native_mm_backend_registered': False,
        'automatic_control_open': False, 'automatic_unmute': False, 'automatic_full_restore_on_free': False,
        'modem_acceptance_proven': False, 'hardware_access_during_build': False,
        'hardware_validated': False, 'deployed': False, 'default_enabled': False,
    }
    if compile_library:
        glib = ROOT / 'out/pecm30-modemmanager/sysroot'
        alsa = ROOT / 'out/pecm30-rootfs/staging'
        subprocess.run([
            'aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror',
            '--sysroot=' + str(alsa), '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
            '-I' + str(glib / 'usr/include/glib-2.0'), '-I' + str(glib / 'usr/lib/glib-2.0/include'),
            '-I' + str(alsa / 'usr/include'), '-c', str(output / 'pecm30-speech-route.c'),
            '-o', str(output / 'pecm30-speech-route.o'),
        ], check=True)
        library = output / 'libpecm30-speech-route.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library), str(output / 'pecm30-speech-route.o')], check=True)
        manifest['arm64_library_sha256'] = digest(library)
    (output / 'route-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.compile), indent=2, sort_keys=True))
