#!/usr/bin/env python3
"""Passively record native radio notifications while ModemManager is stopped."""

import argparse
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'passive_only': True}))
        return
    serials = {token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))}
    if (os.geteuid() or serials != {'PECM30TEST000001'} or
            Path('/proc/sys/kernel/random/boot_id').read_text().strip() != arguments.expect_boot_id):
        raise ValueError('observer requires root and the expected target boot')
    manager = subprocess.check_output(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'], text=True)
    if manager.strip() != '0':
        raise ValueError('ModemManager must not own observed ports')
    selector = selectors.DefaultSelector()
    descriptors = []
    deadline = time.monotonic() + 600
    total_bytes = 0
    try:
        for channel in (1, 2, 5, 44, 45):
            device = f'/dev/gsmtty{channel}'
            descriptor = os.open(device, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
            descriptors.append(descriptor)
            selector.register(descriptor, selectors.EVENT_READ, device)
        print(json.dumps({'event': 'ready', 'ports': [key.data for key in selector.get_map().values()]}), flush=True)
        while time.monotonic() < deadline and total_bytes < 4 * 1024 * 1024:
            for key, _events in selector.select(timeout=1):
                try:
                    payload = os.read(key.fd, min(16384, 4 * 1024 * 1024 - total_bytes))
                except BlockingIOError:
                    continue
                if not payload:
                    raise ValueError('observed modem port closed')
                total_bytes += len(payload)
                print(json.dumps({'port': key.data, 'time_ns': time.time_ns(),
                                  'monotonic_ns': time.monotonic_ns(),
                                  'response': payload.decode('ascii', errors='replace')}), flush=True)
    finally:
        selector.close()
        for descriptor in descriptors:
            os.close(descriptor)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_arguments: exit(0))
    os.umask(0o077)
    main()
