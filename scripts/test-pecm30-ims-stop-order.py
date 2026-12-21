#!/usr/bin/env python3
"""Verify the admission drop-in against three disposable systemd services on PECM30."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid


def command(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def require(condition):
    if not condition:
        raise ValueError('unexpected service ordering')


def test(text):
    require(text == '[Unit]\nAfter=pecm30-gsm-mux.service\nBefore=ModemManager.service\n')
    marker = 'pecm30-orderprobe-' + uuid.uuid4().hex
    names = dict(mux=marker + '-mux.service', helper=marker + '-helper-1234.service',
                 manager=marker + '-manager.service')
    dropin = Path('/run/systemd/system', marker + '-helper-.service.d')
    order = dropin / '40-order.conf'
    created = []
    with tempfile.TemporaryDirectory(prefix=marker, dir='/run') as directory:
        record = Path(directory, 'record.py')
        output = Path(directory, 'stop-order')
        record.write_text('import sys\nfrom pathlib import Path\n'
                          'with Path(__file__).with_name("stop-order").open("a") as log:\n'
                          '    print(sys.argv[1], file=log)\n')
        dropin.mkdir(mode=0o755)
        try:
            for role in ('mux', 'helper', 'manager'):
                command('systemd-run', '--quiet', '--unit=' + names[role], '-p', 'Type=oneshot', '-p',
                        'RemainAfterExit=yes', '-p', 'ExecStop=/usr/bin/python3 -IB ' + str(record) + ' ' + role,
                        '/usr/bin/true')
                created.append(names[role])
            require(names['manager'] not in command('systemctl', 'show', names['helper'], '-p', 'Before', '--value').split())
            order.write_text(text.replace('ModemManager.service', names['manager']).replace('pecm30-gsm-mux.service', names['mux']))
            command('systemctl', 'daemon-reload')
            for role, prop, target in [('helper', 'After', 'mux'), ('helper', 'Before', 'manager'),
                                       ('manager', 'After', 'helper'), ('mux', 'Before', 'helper')]:
                require(names[target] in command('systemctl', 'show', names[role], '-p', prop, '--value').split())
            command('systemctl', 'stop', *created)
            created.clear()
            stopped = output.read_text().splitlines()
            require(stopped == ['manager', 'helper', 'mux'])
            print(json.dumps(dict(stop=stopped, ordering_checked=True)))
        finally:
            if created:
                command('systemctl', 'stop', *created)
            order.unlink(missing_ok=True)
            dropin.rmdir()


if __name__ == '__main__':
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid())
    require(Path('/proc/device-tree/compatible').read_bytes() == b'oppo,pecm30\0mediatek,mt6853\0')
    require(not command('systemctl', 'list-jobs', '--no-legend', '--no-pager'))
    test(sys.argv[1])
