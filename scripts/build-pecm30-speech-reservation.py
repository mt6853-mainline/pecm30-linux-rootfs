#!/usr/bin/env python3
"""Build explicit ReserveDevice1 coordination and read-only PCM discovery, without requesting a real reservation."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-reservation.c', 'pecm30-speech-reservation.h', 'pecm30-speech-session.c',
         'pecm30-speech-session.h', 'pecm30-speech-bus.c', 'pecm30-speech-bus.h', 'pecm30-speech-bus-protocol.h',
         'pecm30-speech-media-protocol.h')


def build(output, compile_library=False):
    specification = importlib.util.spec_from_file_location('speech_reservation_pcm', ROOT / 'scripts/build-pecm30-speech-pcm.py')
    base = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(base)
    output = output.resolve()
    manifest = base.build(output)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    manifest.update(
        schema='pecm30-speech-reservation-v1', source={name: base.digest(output / name) for name in (*base.FILES, *FILES)},
        standard_reservedevice_coordination_implemented=True, dedicated_unix_bus_connection=True,
        no_forced_name_replacement=True, peer_acceptance_is_not_ownership=True,
        ownership_verified_with_bus_daemon=True, reservation_release_is_not_modem_release=True,
        automatic_reservation_acquisition=False, session_bus_resolver_implemented=False,
        jack_helper_cooperation_implemented=False, raw_alsa_clients_excluded=False,
        trusted_session_reservation_adapter_implemented=True, worker_does_not_construct_gdbus_connection=True,
        session_fault_retains_delivered_reservation=True,
        live_wireplumber_media_gate_attestation_implemented=True,
    )
    if compile_library:
        glib = ROOT / 'out/pecm30-modemmanager/sysroot'
        alsa = ROOT / 'out/pecm30-rootfs/staging'
        for name in ('pecm30-speech-pcm', 'pecm30-speech-reservation', 'pecm30-speech-session', 'pecm30-speech-bus'):
            subprocess.run([
                'aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror',
                '-Wno-unused-parameter', '--sysroot=' + str(alsa), '-ffile-prefix-map=' + str(ROOT) + '=.',
                '-I' + str(output), '-I' + str(glib / 'usr/include/glib-2.0'),
                '-I' + str(glib / 'usr/lib/glib-2.0/include'), '-I' + str(alsa / 'usr/include'),
                '-c', str(output / (name + '.c')), '-o', str(output / (name + '.o')),
            ], check=True)
        library = output / 'libpecm30-speech-reservation.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library),
                        *(str(output / (name + '.o')) for name in ('pecm30-speech-pcm', 'pecm30-speech-reservation',
                                                                  'pecm30-speech-session', 'pecm30-speech-bus'))], check=True)
        manifest['arm64_library_sha256'] = base.digest(library)
    (output / 'reservation-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
