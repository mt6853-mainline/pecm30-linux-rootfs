#!/usr/bin/env python3
"""Build cooperating route-write exclusion and media-PCM availability candidates, without deployment or audio access."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-media-guard.c', 'pecm30-speech-media-guard.h')
ROOTFS_FILES = {
    'pecm30-audio-jack': 'usr/local/bin/pecm30-audio-jack',
    'pecm30-audio.conf': 'usr/lib/tmpfiles.d/pecm30-audio.conf',
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, compile_library=False):
    specification = importlib.util.spec_from_file_location('speech_media_reservation', ROOT / 'scripts/build-pecm30-speech-reservation.py')
    base = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(base)
    output = output.resolve()
    manifest = base.build(output, compile_library)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    for name, path in ROOTFS_FILES.items():
        shutil.copyfile(ROOT / 'rootfs/archlinuxarm' / path, output / name)
    manifest.update(
        schema='pecm30-speech-media-guard-v1',
        source={path.name: digest(path) for path in output.iterdir() if path.suffix in ('.c', '.h') or path.name in ROOTFS_FILES},
        cooperating_route_mutex_implemented=True, jack_helper_cooperation_implemented=True,
        media_pcm_availability_implemented=True, automatic_guard_acquisition=False,
        media_ownership_barrier_implemented=False, rootfs_files_deployed=False,
        guard_directory='/run/pecm30-audio', guard_directory_mode='0750',
        guard_file='/run/pecm30-audio/route.lock', guard_file_mode='0640', guard_owner='root:audio',
        rootfs_files={name: {'target': '/' + path, 'sha256': digest(output / name),
                            'mode': '0755' if name == 'pecm30-audio-jack' else '0644'} for name, path in ROOTFS_FILES.items()},
    )
    if compile_library:
        manifest['reservation_library_sha256'] = manifest.pop('arm64_library_sha256')
        glib = ROOT / 'out/pecm30-modemmanager/sysroot'
        alsa = ROOT / 'out/pecm30-rootfs/staging'
        subprocess.run([
            'aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror',
            '--sysroot=' + str(alsa), '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
            '-I' + str(glib / 'usr/include/glib-2.0'), '-I' + str(glib / 'usr/lib/glib-2.0/include'),
            '-I' + str(alsa / 'usr/include'), '-c', str(output / 'pecm30-speech-media-guard.c'),
            '-o', str(output / 'pecm30-speech-media-guard.o'),
        ], check=True)
        library = output / 'libpecm30-speech-media-guard.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library),
                        *(str(output / (name + '.o')) for name in ('pecm30-speech-pcm', 'pecm30-speech-reservation',
                                                                  'pecm30-speech-media-guard', 'pecm30-speech-session',
                                                                  'pecm30-speech-bus'))], check=True)
        manifest['arm64_library_sha256'] = digest(library)
    (output / 'media-guard-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
