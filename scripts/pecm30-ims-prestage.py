#!/usr/bin/env python3
"""Pre-position the offline IMS candidate without opening any radio interface or authorizing installation."""

import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile


INVENTORY = '3bcef2bedb3ea906bf6e49a5ca4373f557dfaf236f3b94bf47b45a5a3ef21b1f'
CLIENT = 'b2a3438e7fa367ea07e4804966f54b6c8de00c6e4e27c86a5034c4356de51b30'
PARENT = Path('/var/lib')
PACKAGE = PARENT / 'pecm30-ims-speech-1288451d'
TOOL = PARENT / ('pecm30-ims-client-' + CLIENT[:12])
ENTRY = 'pecm30-ims-admission.py'
BOOT = '65074539-a982-47d8-8dd3-911ba68700f0'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate(package, tool):
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in package.items()}
    proof = (json.dumps(hashes, indent=2, sort_keys=True) + '\n').encode()
    require(len(hashes) == 35 and hashlib.sha256(proof).hexdigest() == INVENTORY, 'unrecognized IMS package')
    require(set(tool) == {ENTRY} and hashlib.sha256(tool[ENTRY]).hexdigest() == CLIENT, 'unrecognized client')


def encode(package, tool):
    validate(package, tool)
    return json.dumps([{name: base64.b64encode(data).decode('ascii') for name, data in tree.items()}
                       for tree in (package, tool)], sort_keys=True).encode()


def read_tree(root):
    contents = {}
    directories = set()
    for path in (root, *root.rglob('*')):
        info = path.lstat()
        require(info.st_uid == info.st_gid == 0, 'unexpected staging owner')
        if info.st_mode == stat.S_IFDIR | 0o700:
            directories.add(path)
        else:
            require(info.st_mode == stat.S_IFREG | 0o600 and info.st_nlink == 1 and info.st_size < 4194304,
                    'unsafe staged file')
            contents[path.relative_to(root).as_posix()] = path.read_bytes()
    expected = {root}
    for name in contents:
        expected.update(root / directory for directory in Path(name).parents)
    require(directories == expected, 'extra staging directory')
    return contents


def sync(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish(root, contents):
    if os.path.lexists(root):
        require(read_tree(root) == contents, 'existing stage differs; refusing replacement')
        return False
    with tempfile.TemporaryDirectory(dir=PARENT, prefix='.pecm30-ims-incoming-') as scratch:
        source = Path(scratch) / 'sealed'
        source.mkdir(mode=0o700)
        for name, data in contents.items():
            path = source / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open('xb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        require(read_tree(source) == contents, 'staging readback failed')
        for directory in sorted((child for child in source.rglob('*') if child.is_dir()), reverse=True):
            sync(directory)
        sync(source)
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        if rename(-100, os.fsencode(source), -100, os.fsencode(root), 1):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        sync(scratch)
        sync(PARENT)
    return True


def receive(raw):
    require(len(raw) < 6291456, 'oversized transfer')
    package, tool = [{name: base64.b64decode(value, validate=True) for name, value in tree.items()}
                     for tree in json.loads(raw)]
    require(encode(package, tool) == raw, 'noncanonical transfer')
    for destination, contents in ((PACKAGE, package), (TOOL, tool)):
        if os.path.lexists(destination):
            require(read_tree(destination) == contents, 'occupied staging directory')
    return [publish(TOOL, tool), publish(PACKAGE, package)]


def identity():
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            dict(os.environ) == {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, 'isolated root required')
    serials = [word.partition('=')[2] for word in Path('/proc/cmdline').read_text().split()
               if word.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    require(serials == ['PECM30TEST000001'] and Path('/proc/sys/kernel/random/boot_id').read_text().strip() == BOOT and
            os.uname().version.startswith('#304 '), 'not the verified predecessor')
    for directory in (PARENT, *PARENT.parents):
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_uid and not info.st_mode & 0o022, 'unsafe parent')


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['--pack']:
        base = Path(__file__).resolve().parent
        stage = base.parent / 'out/pecm30-ims-smsqueue-20261213/stage-v1'
        packed = encode({str(path.relative_to(stage)): path.read_bytes() for path in stage.rglob('*') if path.is_file()},
                        {ENTRY: (base / ENTRY).read_bytes()})
        sys.stdout.buffer.write(packed)
    else:
        require(sys.argv[1:] in (['--receive'], ['--verify']), 'choose receive or verify')
        identity()
        changes = receive(sys.stdin.buffer.read(6291456)) if sys.argv[1:] == ['--receive'] else [False, False]
        validate(read_tree(PACKAGE), read_tree(TOOL))
        print(json.dumps(dict(inventory=INVENTORY, client=CLIENT, files=35, added=changes, installed=False), sort_keys=True))
