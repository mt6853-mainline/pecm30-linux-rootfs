#!/usr/bin/env python3
"""Build an uninstalled explicit Hostless ALSA PCM library, without accessing audio hardware."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-pcm.c', 'pecm30-speech-pcm.h', 'pecm30-speech-lifecycle.h',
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
        'schema': 'pecm30-speech-pcm-v1', 'source': {name: digest(output / name) for name in FILES},
        'explicit_hostless_duplex_pcm_implemented': True, 'pcm_device_discovered_by_identity': True,
        'read_only_identity_probe_implemented': True,
        'media_pcm_availability_implemented': True,
        'private_alsa_configuration': True, 'real_alsa_state_readback': True,
        'alsa_ucm_route_backend_implemented': False, 'media_ownership_barrier_implemented': False,
        'native_mm_backend_registered': False, 'normal_modem_channel_release_supported': False,
        'automatic_pcm_open': False, 'automatic_pcm_start': False, 'automatic_xrun_recovery': False,
        'cpu_audio_samples_written': False, 'modem_acceptance_proven': False,
        'hardware_access_during_build': False, 'hardware_validated': False, 'deployed': False,
        'default_enabled': False,
    }
    if compile_library:
        glib = ROOT / 'out/pecm30-modemmanager/sysroot'
        alsa = ROOT / 'out/pecm30-rootfs/staging'
        subprocess.run([
            'aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror',
            '--sysroot=' + str(alsa),
            '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
            '-I' + str(glib / 'usr/include/glib-2.0'), '-I' + str(glib / 'usr/lib/glib-2.0/include'),
            '-I' + str(alsa / 'usr/include'), '-c', str(output / 'pecm30-speech-pcm.c'),
            '-o', str(output / 'pecm30-speech-pcm.o'),
        ], check=True)
        library = output / 'libpecm30-speech-pcm.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library), str(output / 'pecm30-speech-pcm.o')], check=True)
        manifest['arm64_library_sha256'] = digest(library)
    (output / 'pcm-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
