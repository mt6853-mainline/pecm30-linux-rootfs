import ctypes
import errno
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import sys


specification = importlib.util.spec_from_file_location('actual_cold_mux', sys.argv[1])
mux = importlib.util.module_from_spec(specification)
specification.loader.exec_module(mux)


def status():
    return {name: value.strip() for name, value in
            (line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
            if name.startswith('Cap') or name == 'NoNewPrivs'}


def send(descriptor, value):
    wire = json.dumps(value).encode() + b'\n'
    if os.write(descriptor, wire) != len(wire):
        raise RuntimeError('short test pipe write')


def receive(descriptor):
    wire = bytearray()
    while len(wire) < 4096:
        if not select.select([descriptor], [], [], 5)[0]:
            raise TimeoutError('test child did not reply')
        chunk = os.read(descriptor, 1)
        if not chunk:
            raise RuntimeError('test child closed its pipe without a result')
        if chunk == b'\n':
            result = json.loads(wire)
            if 'error' in result:
                raise RuntimeError(result['error'])
            return result
        wire.extend(chunk)
    raise RuntimeError('oversized test reply')


def reader(target, anchor):
    read_end, write_end = os.pipe()
    child = os.fork()
    if child == 0:
        os.close(read_end)
        try:
            mux.limit_mux_capabilities()
            result = {'status': status()}
            try:
                result['target'] = os.readlink(f'/proc/{target}/fd/{anchor}')
            except OSError as error:
                result['errno'] = error.errno
            send(write_end, result)
            os._exit(0)
        except BaseException as error:
            send(write_end, {'error': repr(error)})
            os._exit(1)
    os.close(write_end)
    try:
        return receive(read_end)
    finally:
        os.close(read_end)
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)


commands_read, commands_write = os.pipe()
replies_read, replies_write = os.pipe()
owner = os.fork()
if owner == 0:
    os.close(commands_write)
    os.close(replies_read)
    try:
        anchor = os.open('/dev/null', os.O_RDONLY | os.O_CLOEXEC)
        send(replies_write, {'anchor': anchor, 'initial': status()})
        while os.read(commands_read, 1) == b'L':
            mux.limit_mux_capabilities()
            send(replies_write, {'limited': status()})
        os._exit(0)
    except BaseException as error:
        send(replies_write, {'error': repr(error)})
        os._exit(1)

os.close(commands_read)
os.close(replies_write)
try:
    ready = receive(replies_read)
    denied = reader(owner, ready['anchor'])
    assert denied.get('errno') in (errno.EACCES, errno.EPERM), denied
    os.write(commands_write, b'L')
    limited = receive(replies_read)
    allowed = reader(owner, ready['anchor'])
    assert allowed.get('target') == '/dev/null', allowed
    os.write(commands_write, b'L')
    repeated = receive(replies_read)
    assert limited == repeated
finally:
    os.close(commands_write)
    os.close(replies_read)
    os.kill(owner, signal.SIGKILL)
    os.waitpid(owner, 0)

libc = ctypes.CDLL(None, use_errno=True)
libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
libc.prctl.restype = ctypes.c_int
assert libc.prctl(24, 21, 0, 0, 0) == 0
before = status()
try:
    mux.limit_mux_capabilities()
    raise AssertionError('missing required bounding capability was accepted')
except PermissionError:
    pass
assert before == status()
print(json.dumps({'before': ready['initial'], 'denied': denied, 'limited': limited['limited'],
                  'allowed': allowed, 'repeat_idempotent': True, 'missing_bound_refused_before_changes': True}))
