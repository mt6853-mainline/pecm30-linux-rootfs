#!/usr/bin/env python3
"""Build an explicit, uninstalled ARM64 GIO speech transport library; never opens devices or starts audio."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-transport.c', 'pecm30-speech-transport.h', 'pecm30-speech-protocol.c',
         'pecm30-speech-protocol.h', 'pecm30-speech-lifecycle.h', 'pecm30-speech-call-uapi.h',
         'pecm30-speech-shm-uapi.h', 'pecm30-speech-usip-core.h', 'pecm30-speech-shm-core.h')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, compile_library=False):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    manifest = {'schema': 'pecm30-speech-transport-v1', 'source': {name: digest(output / name) for name in FILES},
                'explicit_kernel_io_implemented': True, 'automatic_alive_ack': False, 'automatic_voice_enable': False,
                'native_mm_backend_registered': False, 'alsa_ucm_backend_implemented': False,
                'modem_acceptance_proven': False, 'normal_release_supported': True,
                'release_terminal_for_resource_generation': True, 'release_proves_audio_hardware_quiet': False,
                'hardware_access_during_build': False, 'hardware_validated': False, 'deployed': False,
                'required_kernel_capability': 'CAP_SYS_RAWIO', 'default_enabled': False}
    if compile_library:
        sysroot = ROOT / 'out/pecm30-modemmanager/sysroot'
        flags = ['-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                 '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
                 '-I' + str(sysroot / 'usr/include/glib-2.0'), '-I' + str(sysroot / 'usr/lib/glib-2.0/include')]
        for name in ('pecm30-speech-transport', 'pecm30-speech-protocol'):
            subprocess.run(['aarch64-linux-gnu-gcc', *flags, '-c', str(output / (name + '.c')),
                            '-o', str(output / (name + '.o'))], check=True)
        library = output / 'libpecm30-speech-transport.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library),
                        str(output / 'pecm30-speech-transport.o'), str(output / 'pecm30-speech-protocol.o')], check=True)
        manifest['arm64_library_sha256'] = digest(library)
    (output / 'transport-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
