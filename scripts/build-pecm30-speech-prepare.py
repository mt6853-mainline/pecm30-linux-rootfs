#!/usr/bin/env python3
"""Build the explicit pinned-parameter/Alive preparation library without installing or opening a backend."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-parameter-pool.c', 'pecm30-speech-parameter-pool.h', 'pecm30-speech-prepare.c',
         'pecm30-speech-prepare.h', 'pecm30-speech-info.c', 'pecm30-speech-info.h')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, compile_library=False):
    specification = importlib.util.spec_from_file_location('speech_prepare_transport_build', ROOT / 'scripts/build-pecm30-speech-transport.py')
    base = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(base)
    output = output.resolve()
    manifest = base.build(output)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    manifest.update(schema='pecm30-speech-prepare-v1',
                    source={name: digest(output / name) for name in (*base.FILES, *FILES)},
                    explicit_preparation_implemented=True, external_catalog_pin_required=True,
                    source_scope='vendor-default-xml-only', runtime_calibrated=False,
                    automatic_preparation=False, alive_ack_after_explicit_run=True,
                    transport_terminal_release_supported=manifest['normal_release_supported'],
                    normal_release_supported=False,
                    voice_on_off_backend_implemented=False)
    if compile_library:
        sysroot = ROOT / 'out/pecm30-modemmanager/sysroot'
        sources = ('pecm30-speech-transport', 'pecm30-speech-protocol', 'pecm30-speech-parameter-pool',
                   'pecm30-speech-prepare', 'pecm30-speech-info')
        for name in sources:
            subprocess.run(['aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
                            '-I' + str(sysroot / 'usr/include/glib-2.0'), '-I' + str(sysroot / 'usr/lib/glib-2.0/include'),
                            '-c', str(output / (name + '.c')), '-o', str(output / (name + '.o'))], check=True)
        library = output / 'libpecm30-speech-prepare.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library),
                        *(str(output / (name + '.o')) for name in sources)], check=True)
        manifest['arm64_library_sha256'] = digest(library)
    (output / 'prepare-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
