#!/usr/bin/env python3
"""Build passive session identity and explicit read-only user-bus handoff candidates, without enabling audio."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FILES = ('pecm30-speech-session.c', 'pecm30-speech-session.h', 'pecm30-speech-session-inspect.c',
         'pecm30-speech-bus.c', 'pecm30-speech-bus.h', 'pecm30-speech-bus-protocol.h', 'pecm30-speech-bus-helper.c')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output, compile_library=False):
    specification = importlib.util.spec_from_file_location('speech_session_media', ROOT / 'scripts/build-pecm30-speech-media-guard.py')
    base = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(base)
    output = output.resolve()
    manifest = base.build(output, compile_library)
    for name in FILES:
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    manifest.update(
        schema='pecm30-speech-session-v1',
        source={**manifest['source'], **{name: digest(output / name) for name in FILES}},
        trusted_session_identity_implemented=True, logind_unique_root_owner_verified=True,
        active_seat0_graphical_user_required=True, runtime_directory_uses_opath=True,
        runtime_directory_contents_read=False, private_socket_identity_verified=False,
        cross_uid_connector_implemented=True, user_bus_authenticated=False, identity_is_not_bus_connection=True,
        explicit_bus_handoff_primitive_implemented=True, handoff_uses_dedicated_uid_child=True,
        bus_handoff_automatic=False, bus_handoff_helper_installed=False, bus_handoff_requires_setuid_setgid=True,
        bus_handoff_requires_no_new_privileges=True, bus_handoff_requires_dac_or_kill=False,
        automatic_session_resolution=False, session_capabilities_changed=False,
    )
    if compile_library:
        manifest['media_guard_library_sha256'] = manifest.pop('arm64_library_sha256')
        glib = ROOT / 'out/pecm30-modemmanager/sysroot'
        target = ROOT / 'out/pecm30-rootfs/staging'
        flags = ['-std=gnu11', '-O2', '-fPIC', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                 '--sysroot=' + str(target), '-ffile-prefix-map=' + str(ROOT) + '=.', '-I' + str(output),
                 '-I' + str(glib / 'usr/include/glib-2.0'), '-I' + str(glib / 'usr/lib/glib-2.0/include'),
                 '-I' + str(target / 'usr/include')]
        subprocess.run(['aarch64-linux-gnu-gcc', *flags, '-c', str(output / 'pecm30-speech-session.c'),
                        '-o', str(output / 'pecm30-speech-session.o')], check=True)
        subprocess.run(['aarch64-linux-gnu-gcc', *flags, '-c', str(output / 'pecm30-speech-bus.c'),
                        '-o', str(output / 'pecm30-speech-bus.o')], check=True)
        library = output / 'libpecm30-speech-session.a'
        subprocess.run(['aarch64-linux-gnu-ar', 'rcsD', str(library),
                        *(str(output / (name + '.o')) for name in ('pecm30-speech-pcm', 'pecm30-speech-reservation',
                                                                  'pecm30-speech-media-guard', 'pecm30-speech-session',
                                                                  'pecm30-speech-bus'))], check=True)
        inspector = output / 'session-inspect'
        subprocess.run(['aarch64-linux-gnu-gcc', *flags, str(output / 'pecm30-speech-session.c'),
                        str(output / 'pecm30-speech-session-inspect.c'), '-L' + str(target / 'usr/lib'),
                        str(output / 'pecm30-speech-bus.c'),
                        '-Wl,-rpath-link,' + str(target / 'usr/lib'), '-o', str(inspector),
                        '-lgio-2.0', '-lgobject-2.0', '-lglib-2.0'], check=True)
        manifest['arm64_library_sha256'] = digest(library)
        manifest['read_only_inspector_sha256'] = digest(inspector)
        helper = output / 'session-bus-helper'
        subprocess.run(['aarch64-linux-gnu-gcc', *flags, str(output / 'pecm30-speech-bus-helper.c'),
                        '-L' + str(target / 'usr/lib'), '-o', str(helper)], check=True)
        manifest['one_shot_bus_helper_sha256'] = digest(helper)
    (output / 'session-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    options = parser.parse_args()
    print(json.dumps(build(options.output, options.compile), indent=2, sort_keys=True))
