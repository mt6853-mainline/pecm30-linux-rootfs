#!/usr/bin/env python3
"""Test the actual cold platform factory/MM adapter with real capabilities, files and pool; only physical binding/NV ioctls are fixtures."""

import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('pecm30-speech-backend', 'pecm30-speech-lifecycle', 'pecm30-speech-prepare',
           'pecm30-speech-protocol', 'pecm30-speech-parameter-pool', 'pecm30-speech-info', 'pecm30-speech-pcm',
           'pecm30-speech-route', 'pecm30-speech-media-latch', 'pecm30-speech-media-guard',
           'pecm30-speech-reservation', 'pecm30-speech-session', 'pecm30-speech-bus')


class PlatformTests(unittest.TestCase):
    def test_real_factory_and_mm_binding_in_private_capability_namespace_without_devices(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0', 'alsa'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-platform-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            for output, source in (('mm-speech-actual.inc', 'mm-speech-pecm30.c'),
                                   ('mm-speech-platform-actual.inc', 'mm-speech-platform-pecm30.c')):
                (directory / output).write_text(re.sub(r'^#include[^\n]*\n', '', (ROOT / 'scripts' / source).read_text(), flags=re.M))
            pool = directory / 'pool'
            shutil.copytree(ROOT / 'out/pecm30-speech-prepare-20261211/runtime-pool-v2', pool)
            catalog_sha = hashlib.sha256((pool / 'catalog.ini').read_bytes()).hexdigest()
            for path in pool.iterdir():
                path.chmod(0o600)
            pool.chmod(0o700)
            etc = directory / 'etc'
            etc.mkdir()
            (etc / 'group').write_text('root:x:0:\naudio:x:0:\n')
            (etc / 'passwd').write_text('root:x:0:0:root:/root:/bin/sh\n')
            (etc / 'nsswitch.conf').write_text('passwd: files\ngroup: files\n')
            helper = directory / 'helper'
            shutil.copyfile('/usr/bin/true', helper)
            helper.chmod(0o755)
            binary = directory / 'platform-runtime'
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'scripts'), '-I', temporary, str(ROOT / 'scripts/tests/pecm30-speech-platform-runtime.c'),
                            str(ROOT / 'scripts/tests/pecm30-speech-platform-transport.c'),
                            *(str(ROOT / 'scripts' / (name + '.c')) for name in SOURCES), '-o', str(binary), *flags], check=True)
            libraries = {}
            for executable in (binary, '/usr/bin/dbus-daemon', '/usr/bin/sh', '/usr/bin/mkdir', '/usr/bin/chmod'):
                dependencies = subprocess.check_output(['ldd', str(executable)], text=True)
                for path in re.findall(r'(/[^\s()]+)', dependencies):
                    libraries['/usr/lib/' + Path(path).name] = str(Path(path).resolve())
            command = ['unshare', '-Ur', 'bwrap', '--cap-add', 'ALL', '--perms', '0755', '--tmpfs', '/',
                       '--dir', '/usr', '--ro-bind', '/usr/bin', '/usr/bin', '--dir', '/usr/lib',
                       '--ro-bind', '/usr/share', '/usr/share', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                       '--symlink', 'usr/lib', '/lib64', '--ro-bind', '/home', '/home', '--bind', temporary, temporary,
                       '--bind', str(etc), '/etc', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                       '--dir', '/sys', '--dir', '/sys/module', '--dir', '/sys/module/pecm30_md_loader/parameters',
                       '--dir', '/sys/module/pecm30_md_resource_owner/parameters', '--dir', '/run',
                       '--dir', '/var', '--dir', '/var/lib', '--perms', '0700', '--dir', '/var/lib/pecm30-speech-owner',
                       '--perms', '2750', '--dir', '/var/lib/pecm30-speech-media',
                       '--dir', '/usr/local', '--dir', '/usr/local/libexec',
                       '--ro-bind', str(helper), '/usr/local/libexec/pecm30-speech-bus-helper',
                       '--dir', '/usr/lib/pecm30-speech', '--ro-bind', str(pool), '/usr/lib/pecm30-speech/parameters']
            for target, source in sorted(libraries.items()):
                command.extend(['--ro-bind', source, target])
            command.extend(['--unshare-net', '--die-with-parent', '--', 'sh', '-c',
                       'set -eu; mkdir -p /dev/disk/by-partlabel; for name in nvram nvdata nvcfg protect1 protect2; do '
                       ': > /dev/disk/by-partlabel/$name; chmod 640 /dev/disk/by-partlabel/$name; done; '
                       'chmod 2750 /var/lib/pecm30-speech-media; '
                       ': > /var/lib/pecm30-speech-media/owner.lock; chmod 640 /var/lib/pecm30-speech-media/owner.lock; exec "$1"',
                       'platform-fixture', str(binary)])
            subprocess.run(command, check=True, timeout=30, env=dict(os.environ, TMPDIR=temporary, LC_ALL='C',
                                                                   PECM30_TEST_CATALOG_SHA256=catalog_sha))


if __name__ == '__main__':
    unittest.main()
